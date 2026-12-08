"""Retrieval: BM25 ranking, filtering, snippets and LLM-ready context packs."""

from __future__ import annotations

import math
import re
import sqlite3
from dataclasses import dataclass, field
from pathlib import Path

from . import KbError
from .config import Config
from .store import connect
from .tokenizer import is_cjk, query_terms, strip_query_filler
from .util import matches_any, read_text_file

_WHITESPACE_RE = re.compile(r"\s+")
_CANDIDATE_LIMIT = 4000
_MAX_PER_FILE_LIMIT = 50


@dataclass
class Hit:
    id: int
    path: str
    ordinal: int
    start_line: int
    end_line: int
    heading: str
    kind: str
    source_id: str
    weight: float
    score: float
    text: str
    snippet: str
    matched_terms: list[str] = field(default_factory=list)

    @property
    def citation(self) -> str:
        return f"{self.path}:{self.start_line}-{self.end_line}"


@dataclass
class SearchResult:
    hits: list[Hit]
    terms: list[str]
    fallback: str | None
    total_candidates: int
    debug: dict = field(default_factory=dict)


@dataclass
class _TermStats:
    tf_by_chunk: dict[int, float]
    df: int
    idf: float


def _make_snippet(text: str, probes: list[str], limit: int = 180) -> str:
    """Return a whitespace-collapsed window that covers as many query terms as possible."""
    lowered = text.lower()
    candidates = [probe for probe in probes if len(probe) >= 2]
    if not candidates:
        candidates = [probe for probe in probes if probe]
    unique = sorted(set(candidates), key=len, reverse=True)[:8]
    occurrences: list[tuple[int, str]] = []
    for probe in unique:
        start = 0
        found = 0
        needle = probe.lower()
        while found < 6:
            position = lowered.find(needle, start)
            if position < 0:
                break
            occurrences.append((position, probe))
            start = position + 1
            found += 1
    if not occurrences:
        return _WHITESPACE_RE.sub(" ", text).strip()[: limit * 2].strip() + "…"

    best_score = -1.0
    best_start = 0
    best_end = min(len(text), limit * 2)
    for position, _probe in occurrences[:40]:
        start = max(0, position - limit)
        end = min(len(text), position + limit)
        window = lowered[start:end]
        present = {probe for probe in unique if probe.lower() in window}
        score = sum(len(probe) for probe in present) * 10.0 - start * 0.001
        if score > best_score:
            best_score, best_start, best_end = score, start, end
    window_text = _WHITESPACE_RE.sub(" ", text[best_start:best_end]).strip()
    if best_start > 0:
        window_text = "…" + window_text
    if best_end < len(text):
        window_text = window_text + "…"
    return window_text


def search(
    cfg: Config,
    query: str,
    *,
    top_k: int | None = None,
    kinds: tuple[str, ...] | list[str] | None = None,
    path_glob: str | tuple[str, ...] | list[str] | None = None,
    max_per_file: int | None = None,
    debug: bool = False,
) -> SearchResult:
    """Rank chunks for *query* with BM25, then apply filters and file caps."""
    if top_k is None:
        top_k = cfg.search.default_top_k
    if top_k < 1:
        raise KbError("top_k 必须 >= 1")
    if max_per_file is None:
        max_per_file = cfg.search.max_per_file
    if max_per_file < 1:
        raise KbError("max_per_file 必须 >= 1")
    max_per_file = min(max_per_file, _MAX_PER_FILE_LIMIT)
    kind_filter = set(kinds) if kinds else None
    path_patterns = _normalize_path_patterns(path_glob)

    connection = connect(cfg)
    try:
        meta = {row["key"]: row["value"] for row in connection.execute("SELECT key, value FROM meta")}
        total_chunks = int(meta.get("chunk_count", "0"))
        avgdl = float(meta.get("avgdl", "0") or 0.0)
        if total_chunks <= 0 or avgdl <= 0:
            return SearchResult([], [], "empty-index", 0)

        terms, cjk_chars = query_terms(strip_query_filler(query))
        single_char_terms = [term for term in terms if len(term) == 1 and is_cjk(term)]
        if not terms:
            return SearchResult([], [], "empty-query", 0)
        if single_char_terms and len(single_char_terms) == len(terms):
            return _fallback_like(
                connection,
                cfg,
                cjk_chars,
                top_k,
                kind_filter,
                path_patterns,
                max_per_file,
            )

        term_stats: dict[str, _TermStats] = {}
        for term in terms:
            rows = connection.execute(
                "SELECT chunk_id, tf FROM postings WHERE term = ?", (term,)
            ).fetchall()
            if not rows:
                continue
            df = len(rows)
            idf = math.log(1.0 + (total_chunks - df + 0.5) / (df + 0.5))
            if idf <= 0:
                idf = 0.0
            term_stats[term] = _TermStats(
                tf_by_chunk={int(row["chunk_id"]): float(row["tf"]) for row in rows},
                df=df,
                idf=idf,
            )

        if not term_stats:
            return SearchResult([], terms, "no-term-match", 0)

        # Approximate pre-score to cap the candidate set before fetching rows.
        pre_scores: dict[int, float] = {}
        matched_count: dict[int, int] = {}
        for stats in term_stats.values():
            for chunk_id, tf in stats.tf_by_chunk.items():
                pre_scores[chunk_id] = pre_scores.get(chunk_id, 0.0) + stats.idf * tf
                matched_count[chunk_id] = matched_count.get(chunk_id, 0) + 1

        candidate_ids = sorted(pre_scores, key=pre_scores.__getitem__, reverse=True)[
            :_CANDIDATE_LIMIT
        ]
        rows = _load_chunks(connection, candidate_ids)
        if not rows:
            return SearchResult([], terms, "no-term-match", 0)

        k1 = cfg.search.k1
        b = cfg.search.b
        query_coverage = float(len(term_stats))
        scored: list[tuple[float, sqlite3.Row]] = []
        for row in rows:
            if kind_filter is not None and row["kind"] not in kind_filter:
                continue
            path = row["path"]
            if path_patterns and not matches_any(path, path_patterns):
                continue
            dl = float(row["token_count"])
            score = 0.0
            matched: list[str] = []
            for term, stats in term_stats.items():
                tf = stats.tf_by_chunk.get(int(row["id"]))
                if tf is None:
                    continue
                matched.append(term)
                denominator = tf + k1 * (1.0 - b + b * dl / avgdl)
                score += stats.idf * tf * (k1 + 1.0) / max(denominator, 1e-9)
            if score <= 0:
                continue
            coverage = len(matched) / query_coverage
            score *= float(row["weight"]) * (1.0 + cfg.search.coverage_boost * coverage)
            scored.append((score, row))

        scored.sort(key=lambda item: (-item[0], item[1]["path"], item[1]["start_line"]))
        hits: list[Hit] = []
        per_file: dict[str, int] = {}
        for score, row in scored:
            path = row["path"]
            if per_file.get(path, 0) >= max_per_file:
                continue
            probes = [term for term in terms if term in row["text"] or term in row["heading"]]
            hits.append(
                Hit(
                    id=int(row["id"]),
                    path=path,
                    ordinal=int(row["ordinal"]),
                    start_line=int(row["start_line"]),
                    end_line=int(row["end_line"]),
                    heading=row["heading"],
                    kind=row["kind"],
                    source_id=row["source_id"],
                    weight=float(row["weight"]),
                    score=score,
                    text=row["text"],
                    snippet=_make_snippet(row["text"], probes or terms),
                    matched_terms=probes,
                )
            )
            per_file[path] = per_file.get(path, 0) + 1
            if len(hits) >= top_k:
                break

        fallback: str | None = None
        if single_char_terms and len(hits) < top_k:
            # Mixed queries (e.g. "solve 坑") cannot match a lone CJK character
            # against bigrams; supplement the BM25 hits with character scans.
            supplement = _fallback_like(
                connection,
                cfg,
                cjk_chars,
                top_k,
                kind_filter,
                path_patterns,
                max_per_file,
            )
            existing_ids = {hit.id for hit in hits}
            added = 0
            for item in supplement.hits:
                if item.id in existing_ids:
                    continue
                hits.append(item)
                existing_ids.add(item.id)
                added += 1
                if len(hits) >= top_k:
                    break
            if added:
                fallback = "mixed-cjk-supplement"

        debug_info = {}
        if debug:
            debug_info = {
                "terms": terms,
                "term_df": {term: stats.df for term, stats in term_stats.items()},
                "candidates": len(rows),
                "scored": len(scored),
                "avgdl": avgdl,
                "total_chunks": total_chunks,
            }
        return SearchResult(hits, terms, fallback, len(rows), debug_info)
    finally:
        connection.close()


def _normalize_path_patterns(
    path_glob: str | tuple[str, ...] | list[str] | None,
) -> tuple[str, ...] | None:
    if not path_glob:
        return None
    if isinstance(path_glob, str):
        patterns = tuple(part.strip() for part in path_glob.split(",") if part.strip())
    else:
        patterns = tuple(path_glob)
    return patterns or None


def _load_chunks(connection: sqlite3.Connection, ids: list[int]) -> list[sqlite3.Row]:
    rows: list[sqlite3.Row] = []
    for start in range(0, len(ids), 400):
        batch = ids[start : start + 400]
        placeholders = ",".join("?" for _ in batch)
        rows.extend(
            connection.execute(
                f"""
                SELECT id, path, ordinal, start_line, end_line, heading, kind,
                       source_id, weight, text, token_count
                FROM chunks WHERE id IN ({placeholders})
                """,
                batch,
            ).fetchall()
        )
    return rows


def _fallback_like(
    connection: sqlite3.Connection,
    cfg: Config,
    cjk_chars: list[str],
    top_k: int,
    kind_filter: set[str] | None,
    path_patterns: tuple[str, ...] | None,
    max_per_file: int,
) -> SearchResult:
    """Single-CJK-character queries cannot match bigrams; scan with ``instr``."""
    chars = sorted({char for char in cjk_chars if char}, key=lambda value: (-len(value), value))
    if not chars:
        return SearchResult([], [], "single-cjk-char", 0)
    where = " OR ".join("instr(text, ?) > 0" for _ in chars)
    rows = connection.execute(
        f"""
        SELECT id, path, ordinal, start_line, end_line, heading, kind, source_id,
               weight, text, token_count
        FROM chunks WHERE {where} LIMIT 800
        """,
        tuple(chars),
    ).fetchall()

    ranked: list[tuple[float, sqlite3.Row]] = []
    for row in rows:
        matched = [char for char in chars if char in row["text"]]
        if not matched:
            continue
        score = float(sum(row["text"].count(char) for char in matched))
        ranked.append((score, row))
    ranked.sort(key=lambda item: (-item[0], item[1]["path"], item[1]["start_line"]))

    hits: list[Hit] = []
    per_file: dict[str, int] = {}
    for score, row in ranked:
        if kind_filter is not None and row["kind"] not in kind_filter:
            continue
        if path_patterns and not matches_any(row["path"], path_patterns):
            continue
        if per_file.get(row["path"], 0) >= max_per_file:
            continue
        matched = [char for char in chars if char in row["text"]]
        hits.append(
            Hit(
                id=int(row["id"]),
                path=row["path"],
                ordinal=int(row["ordinal"]),
                start_line=int(row["start_line"]),
                end_line=int(row["end_line"]),
                heading=row["heading"],
                kind=row["kind"],
                source_id=row["source_id"],
                weight=float(row["weight"]),
                score=score,
                text=row["text"],
                snippet=_make_snippet(row["text"], matched),
                matched_terms=matched,
            )
        )
        per_file[row["path"]] = per_file.get(row["path"], 0) + 1
        if len(hits) >= top_k:
            break
    return SearchResult(hits, chars, "single-cjk-char", len(rows))


# ---------------------------------------------------------------------------
# Context rendering
# ---------------------------------------------------------------------------


def format_hit_table(hits: list[Hit]) -> str:
    if not hits:
        return "没有命中。试试更短的关键词，或运行 py -3 -m kb update 更新索引。"
    lines = []
    for rank, hit in enumerate(hits, start=1):
        heading = f" · {hit.heading}" if hit.heading else ""
        lines.append(
            f"[{rank}] {hit.citation}{heading}  (score {hit.score:.2f}, {hit.kind})"
        )
        lines.append(f"    {hit.snippet}")
        lines.append("")
    return "\n".join(lines).rstrip()


def format_context(
    hits: list[Hit],
    *,
    max_chars: int | None = None,
    max_tokens: int | None = None,
) -> str:
    """Render hits as a citable context pack for an LLM prompt.

    ``max_tokens`` uses the conservative estimator in :mod:`kb.tokens`; when
    neither limit is given a character limit is used for historical callers.
    """
    from .tokens import estimate_tokens, truncate_to_tokens

    if max_tokens is None and max_chars is None:
        max_chars = 6000
    parts: list[str] = []
    used_chars = 0
    used_tokens = 0
    for rank, hit in enumerate(hits, start=1):
        header = f"[{rank}] {hit.path}:{hit.start_line}-{hit.end_line}"
        if hit.heading:
            header += f"（{hit.heading}）"
        body = hit.text.strip()
        if max_tokens is not None:
            remaining = max_tokens - used_tokens - estimate_tokens(header) - 2
            if remaining <= 0:
                break
            if estimate_tokens(body) > remaining:
                body = truncate_to_tokens(body, remaining)
            block = f"{header}\n{body}\n"
            used_tokens += estimate_tokens(block)
        else:
            remaining = (max_chars or 6000) - used_chars - len(header) - 2
            if remaining <= 0:
                break
            if len(body) > remaining:
                body = body[: max(0, remaining - 1)].rstrip() + "\n…（已截断）"
            block = f"{header}\n{body}\n"
            used_chars += len(block)
        parts.append(block)
    return "\n".join(parts).strip() or "（没有可用的上下文）"


# ---------------------------------------------------------------------------
# File access for the MCP ``kb_open`` tool
# ---------------------------------------------------------------------------


def open_path(
    cfg: Config,
    rel_path: str,
    *,
    start_line: int | None = None,
    end_line: int | None = None,
    max_chars: int = 8000,
) -> str:
    """Read a slice of an indexed repository file, with line numbers."""
    rel_path = rel_path.replace("\\", "/").lstrip("/")
    connection = connect(cfg)
    try:
        row = connection.execute("SELECT path FROM files WHERE path = ?", (rel_path,)).fetchone()
    finally:
        connection.close()
    if row is None:
        raise KbError(f"{rel_path} 不在知识库索引里；先运行 py -3 -m kb update")
    path = cfg.root / rel_path
    text = read_text_file(path, cfg.max_file_bytes)
    lines = text.split("\n")
    first = max(1, start_line or 1)
    last = min(len(lines), end_line or len(lines))
    if first > last:
        raise KbError(f"行号范围无效: {first}-{last}")
    excerpt: list[str] = []
    used = 0
    for number in range(first, last + 1):
        rendered = f"{number:>5}  {lines[number - 1]}"
        if used + len(rendered) + 1 > max_chars:
            excerpt.append("…（已按 max_chars 截断）")
            break
        excerpt.append(rendered)
        used += len(rendered) + 1
    header = f"{rel_path}:{first}-{last}"
    return header + "\n" + "\n".join(excerpt)


def read_query_file(cfg: Config) -> tuple[Path, list[dict]]:
    import json

    path = cfg.root / cfg.eval.queries_path
    if not path.is_file():
        raise KbError(f"找不到检索评测集: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise KbError(f"检索评测集不是合法 JSON: {path}: {exc}") from exc
    queries = data.get("queries") if isinstance(data, dict) else data
    if not isinstance(queries, list) or not queries:
        raise KbError("检索评测集必须包含非空 queries 数组")
    return path, queries


def evaluate_retrieval(cfg: Config) -> dict:
    """Run the golden-query set and return hit@1 / hit@3 / MRR."""
    path, queries = read_query_file(cfg)
    rows: list[dict] = []
    hit1 = hit3 = 0
    reciprocal_rank = 0.0
    for item in queries:
        if not isinstance(item, dict):
            raise KbError("queries 的每一项必须是对象")
        query = str(item.get("query", "")).strip()
        expected = item.get("expect") or []
        if not query or not isinstance(expected, list) or not expected:
            raise KbError(f"查询项缺少 query 或 expect: {item!r}")
        result = search(cfg, query, top_k=5, max_per_file=2)
        paths = [hit.path for hit in result.hits]
        rank = 0
        for position, hit_path in enumerate(paths, start=1):
            if any(hit_path == expected_path for expected_path in expected):
                rank = position
                break
        rows.append(
            {
                "query": query,
                "expect": expected,
                "rank": rank,
                "top": paths[:3],
            }
        )
        if rank == 1:
            hit1 += 1
        if 0 < rank <= 3:
            hit3 += 1
        if rank:
            reciprocal_rank += 1.0 / rank
    total = len(rows)
    return {
        "queries_path": str(path),
        "total": total,
        "hit_at_1": hit1 / total,
        "hit_at_3": hit3 / total,
        "mrr": reciprocal_rank / total,
        "min_hit_at_1": cfg.eval.min_hit_at_1,
        "min_hit_at_3": cfg.eval.min_hit_at_3,
        "passed": (hit1 / total) >= cfg.eval.min_hit_at_1
        and (hit3 / total) >= cfg.eval.min_hit_at_3,
        "rows": rows,
    }


__all__ = [
    "Hit",
    "SearchResult",
    "search",
    "format_hit_table",
    "format_context",
    "open_path",
    "evaluate_retrieval",
]
