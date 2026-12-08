"""Chunking: split documents, plain-text notes and Python source into units.

Chunking rules are versioned (``kb.CHUNKER_VERSION``).  Change them only by
bumping that constant: an existing index would otherwise keep stale chunks.

Document chunks are section-aware:

* Markdown files are split on ATX headings (``#``..``######``) with the heading
  breadcrumb kept as the chunk title;
* ``.txt`` notes and Markdown files without any ``#`` heading fall back to a
  plain-text section heuristic that understands the project's Chinese headings
  (``一、...``, ``第十四节``) and short standalone lines used as section titles;
* Python files are split on top-level functions/classes with ``ast`` so that
  ``solve_shots`` can be retrieved as its own chunk; oversized functions are
  split by lines.

Every chunk records 1-based inclusive line numbers so results can be cited as
``path:start-end`` and opened in an editor.
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass

from .config import ChunkConfig

_MD_HEADING_RE = re.compile(r"^(#{1,6})\s+(.+?)\s*$")
_CN_NUMERAL = "零一二三四五六七八九十百"
_CN_SECTION_RE = re.compile(r"^([" + _CN_NUMERAL + r"]+)、\s*(.+)$")
_FENCE_PREFIXES = ("```", "~~~")

# A line ending with these characters is almost never a heading.
_NOT_HEADING_ENDINGS = (
    "。", "，", "、", "；", "：", "！", "？", "…", ".", ",", ";", ":", "!", "?",
)
_BULLET_PREFIXES = ("- ", "* ", "+ ", "> ", "|", "#", "```", "~~~")


@dataclass(frozen=True)
class Chunk:
    """One retrievable unit of text."""

    path: str
    ordinal: int
    start_line: int
    end_line: int
    heading: str
    text: str
    kind: str
    source_id: str


@dataclass(frozen=True)
class _Section:
    chain: tuple[str, ...]
    start_line: int  # first content line (heading excluded)
    end_line: int
    lines: tuple[tuple[int, str], ...]


# ---------------------------------------------------------------------------
# Public entry point
# ---------------------------------------------------------------------------


def chunk_file(
    rel_path: str,
    text: str,
    *,
    kind: str,
    source_id: str,
    chunk_cfg: ChunkConfig,
) -> list[Chunk]:
    """Split one file into chunks, ordered by start line."""
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    if not text.strip():
        return []

    lower = rel_path.lower()
    if kind in ("code", "test") and lower.endswith(".py"):
        spans = _python_spans(text, rel_path, chunk_cfg.code_max_chars)
    elif lower.endswith(".md"):
        spans = _markdown_spans(text, rel_path, chunk_cfg)
    else:
        spans = _plain_spans(text, rel_path, chunk_cfg)

    chunks: list[Chunk] = []
    ordinal = 0
    for start_line, end_line, heading, body in spans:
        if not body.strip():
            continue
        ordinal += 1
        chunks.append(
            Chunk(
                path=rel_path,
                ordinal=ordinal,
                start_line=max(1, start_line),
                end_line=max(start_line, end_line),
                heading=heading.strip(),
                text=body.rstrip(),
                kind=kind,
                source_id=source_id,
            )
        )
    return chunks


# ---------------------------------------------------------------------------
# Markdown / plain text
# ---------------------------------------------------------------------------


def _markdown_spans(text: str, rel_path: str, cfg: ChunkConfig) -> list[tuple[int, int, str, str]]:
    lines = text.split("\n")
    headings: list[tuple[int, int, str]] = []  # (zero-based line, level, title)
    in_fence = False
    for index, line in enumerate(lines):
        stripped = line.strip()
        if stripped.startswith(_FENCE_PREFIXES):
            in_fence = not in_fence
            continue
        if in_fence:
            continue
        match = _MD_HEADING_RE.match(line)
        if match:
            headings.append((index, len(match.group(1)), match.group(2).strip()))

    if not headings:
        return _plain_spans(text, rel_path, cfg)

    title = headings[0][2]
    sections: list[_Section] = []
    stack: list[tuple[int, str]] = []

    def add_section(start_index: int, end_index: int, chain: tuple[str, ...]) -> None:
        if end_index <= start_index:
            return
        raw = [(line_no + 1, lines[line_no]) for line_no in range(start_index, end_index)]
        if not any(body.strip() for _, body in raw):
            return
        sections.append(_Section(chain, start_index + 1, end_index, tuple(raw)))

    if headings[0][0] > 0:
        add_section(0, headings[0][0], (title,))

    for position, (index, level, heading_title) in enumerate(headings):
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, heading_title))
        next_index = headings[position + 1][0] if position + 1 < len(headings) else len(lines)
        add_section(index + 1, next_index, tuple(item[1] for item in stack))

    return _sections_to_spans(
        sections,
        max_chars=cfg.md_max_chars,
        overlap_chars=cfg.md_overlap_chars,
        max_chars_for_split=cfg.md_max_chars,
    )


def _plain_spans(text: str, rel_path: str, cfg: ChunkConfig) -> list[tuple[int, int, str, str]]:
    """Plain-text fallback: heuristic Chinese/English section detection."""
    lines = text.split("\n")
    headings = _plain_headings(lines)
    if not headings:
        whole = _paragraphs(((i + 1, line) for i, line in enumerate(lines)), cfg.txt_max_chars)
        return _pack_paragraphs(whole, cfg.txt_max_chars, cfg.txt_overlap_chars, "")

    title = _document_title(lines)
    sections: list[_Section] = []
    stack: list[tuple[int, str]] = []

    first_index = headings[0][0]
    if first_index > 0:
        preamble = tuple((i + 1, lines[i]) for i in range(first_index))
        if any(body.strip() for _, body in preamble):
            sections.append(_Section((title,), 1, first_index, preamble))

    for position, (index, level, heading_title) in enumerate(headings):
        while stack and stack[-1][0] >= level:
            stack.pop()
        stack.append((level, heading_title))
        next_index = headings[position + 1][0] if position + 1 < len(headings) else len(lines)
        raw = tuple((i + 1, lines[i]) for i in range(index + 1, next_index))
        if not any(body.strip() for _, body in raw):
            continue
        chain = tuple(item[1] for item in stack)
        sections.append(_Section(chain, index + 2, next_index, raw))

    return _sections_to_spans(
        sections,
        max_chars=cfg.txt_max_chars,
        overlap_chars=cfg.txt_overlap_chars,
        max_chars_for_split=cfg.txt_max_chars,
    )


def _document_title(lines: list[str]) -> str:
    for line in lines:
        stripped = line.strip()
        if stripped:
            return stripped[:80]
    return ""


def _plain_headings(lines: list[str]) -> list[tuple[int, int, str]]:
    """Return ``(zero-based line, level, title)`` candidates for plain notes."""
    candidates: list[tuple[int, int, str]] = []
    last_top_numeral = 0
    for index, line in enumerate(lines):
        stripped = line.strip()
        if not stripped or line[:1].isspace():
            continue
        if len(stripped) < 2 or len(stripped) > 48:
            continue
        if stripped.startswith(_BULLET_PREFIXES):
            continue
        if stripped.endswith(_NOT_HEADING_ENDINGS):
            continue
        previous_blank = index == 0 or not lines[index - 1].strip()
        next_blank = index + 1 >= len(lines) or not lines[index + 1].strip()
        if not (previous_blank and next_blank):
            continue
        if "：" in stripped or ":" in stripped:
            # A key/value line such as "日期：2026-10-27"; only the very first
            # line of a file is allowed to be a colon title (module READMEs).
            if index != 0:
                continue

        numeral_match = _CN_SECTION_RE.match(stripped)
        if numeral_match:
            value = _cn_to_int(numeral_match.group(1))
            title = stripped
            if value == 1 and last_top_numeral > 1:
                level = 2
            else:
                level = 1
                if value > last_top_numeral:
                    last_top_numeral = value
        else:
            level = 1
            title = stripped
        candidates.append((index, level, title))
    return candidates


def _cn_to_int(text: str) -> int:
    """Convert a simple Chinese numeral (up to 999) to int; 0 if unknown."""
    digits = {ch: i for i, ch in enumerate("零一二三四五六七八九")}
    if "百" in text:
        head, _, tail = text.partition("百")
        hundreds = digits.get(head, 1) if head else 1
        rest = _cn_to_int(tail) if tail else 0
        return hundreds * 100 + rest
    if "十" in text:
        head, _, tail = text.partition("十")
        tens = digits.get(head, 1) if head else 1
        ones = digits.get(tail, 0) if tail else 0
        return tens * 10 + ones
    return digits.get(text, 0)


def _sections_to_spans(
    sections: list[_Section],
    *,
    max_chars: int,
    overlap_chars: int,
    max_chars_for_split: int,
) -> list[tuple[int, int, str, str]]:
    spans: list[tuple[int, int, str, str]] = []
    for section in sections:
        heading = " > ".join(part for part in section.chain if part)
        paragraphs = _paragraphs(section.lines, max_chars_for_split)
        spans.extend(
            _pack_paragraphs(paragraphs, max_chars, overlap_chars, heading)
        )
    return spans


def _paragraphs(
    lines: tuple[tuple[int, str], ...] | object,
    max_chars: int,
) -> list[tuple[int, int, str]]:
    """Group lines into paragraphs, splitting paragraphs longer than max_chars."""
    paragraphs: list[tuple[int, int, str]] = []
    current: list[tuple[int, str]] = []
    in_fence = False

    def flush() -> None:
        nonlocal current
        if not current:
            return
        text = "\n".join(line.rstrip() for _, line in current).strip("\n")
        start = current[0][0]
        end = current[-1][0]
        current = []
        if not text.strip():
            return
        for piece in _split_long_text(text, max_chars):
            paragraphs.append((start, end, piece))

    for line_no, line in lines:  # type: ignore[union-attr]
        stripped = line.strip()
        if stripped.startswith(_FENCE_PREFIXES):
            current.append((line_no, line))
            in_fence = not in_fence
            continue
        if not stripped and not in_fence:
            flush()
            continue
        current.append((line_no, line))
    flush()
    return paragraphs


def _split_long_text(text: str, max_chars: int) -> list[str]:
    """Split an over-long paragraph at sentence-ish boundaries."""
    if len(text) <= max_chars:
        return [text]
    pieces: list[str] = []
    remaining = text
    while len(remaining) > max_chars:
        window = remaining[:max_chars]
        cut = max(
            window.rfind("。"),
            window.rfind("；"),
            window.rfind("！"),
            window.rfind("？"),
            window.rfind(". "),
            window.rfind("\n"),
        )
        if cut < max_chars // 3:
            cut = max_chars - 1
        pieces.append(remaining[: cut + 1].rstrip())
        remaining = remaining[cut + 1 :].lstrip()
    if remaining:
        pieces.append(remaining)
    return [piece for piece in pieces if piece.strip()]


def _pack_paragraphs(
    paragraphs: list[tuple[int, int, str]],
    max_chars: int,
    overlap_chars: int,
    heading: str,
) -> list[tuple[int, int, str, str]]:
    spans: list[tuple[int, int, str, str]] = []
    buffer: list[tuple[int, int, str]] = []
    size = 0

    def flush() -> None:
        nonlocal buffer, size
        if not buffer:
            return
        text = "\n\n".join(item[2] for item in buffer).strip()
        if text:
            spans.append((buffer[0][0], buffer[-1][1], heading, text))
        buffer = []
        size = 0

    for paragraph in paragraphs:
        paragraph_size = len(paragraph[2]) + 2
        if buffer and size + paragraph_size > max_chars:
            previous = list(buffer)
            flush()
            # Keep a small tail from the previous chunk for retrieval overlap.
            tail: list[tuple[int, int, str]] = []
            tail_size = 0
            for item in reversed(previous):
                if len(item[2]) + 2 + tail_size > overlap_chars or len(tail) >= len(previous) - 1:
                    break
                tail.insert(0, item)
                tail_size += len(item[2]) + 2
            buffer = tail
            size = tail_size
        buffer.append(paragraph)
        size += paragraph_size
    flush()
    return spans


# ---------------------------------------------------------------------------
# Python source
# ---------------------------------------------------------------------------


def _python_spans(text: str, rel_path: str, max_chars: int) -> list[tuple[int, int, str, str]]:
    lines = text.split("\n")
    name = rel_path.rsplit("/", 1)[-1]
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return _window_spans(lines, name, max_chars)

    spans: list[tuple[int, int, str]] = []
    pending_start: int | None = None
    pending_end: int | None = None

    def flush_pending() -> None:
        nonlocal pending_start, pending_end
        if pending_start is not None and pending_end is not None:
            spans.append((pending_start, pending_end, f"{name} > module-level"))
        pending_start = None
        pending_end = None

    def add_function(node: ast.AST, heading: str) -> None:
        start = _node_start(node)
        end = int(getattr(node, "end_lineno", node.lineno))
        add_span_with_split(spans, lines, start, end, heading, max_chars)

    def add_class(node: ast.ClassDef) -> None:
        start = _node_start(node)
        end = int(getattr(node, "end_lineno", node.lineno))
        methods = [
            child
            for child in node.body
            if isinstance(child, (ast.FunctionDef, ast.AsyncFunctionDef))
        ]
        if not methods:
            add_span_with_split(spans, lines, start, end, f"{name} > {node.name}", max_chars)
            return
        header_end = _node_start(methods[0]) - 1
        if header_end >= start:
            add_span_with_split(
                spans, lines, start, header_end, f"{name} > class {node.name}", max_chars
            )
        for method in methods:
            add_function(method, f"{name} > {node.name}.{method.name}")

    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            flush_pending()
            add_function(node, f"{name} > {node.name}")
        elif isinstance(node, ast.ClassDef):
            flush_pending()
            add_class(node)
        else:
            start = _node_start(node)
            end = int(getattr(node, "end_lineno", node.lineno))
            if pending_start is None:
                pending_start = start
            pending_end = end if pending_end is None else max(pending_end, end)
    flush_pending()

    spans.sort(key=lambda item: (item[0], item[1]))
    result: list[tuple[int, int, str, str]] = []
    for start, end, heading in spans:
        start = max(1, min(start, len(lines)))
        end = min(max(start, end), len(lines))
        body = "\n".join(lines[start - 1 : end]).rstrip()
        if body.strip():
            result.append((start, end, heading, body))
    return result


def _node_start(node: ast.AST) -> int:
    candidates = [int(getattr(node, "lineno", 1))]
    for decorator in getattr(node, "decorator_list", []) or []:
        candidates.append(int(getattr(decorator, "lineno", candidates[0])))
    return min(candidates)


def add_span_with_split(
    spans: list[tuple[int, int, str]],
    lines: list[str],
    start: int,
    end: int,
    heading: str,
    max_chars: int,
) -> None:
    start = max(1, start)
    end = min(max(start, end), len(lines))
    size = sum(len(lines[index]) + 1 for index in range(start - 1, end))
    if size <= max_chars:
        spans.append((start, end, heading))
        return
    part_start = start
    part_size = 0
    part_number = 1
    for line_no in range(start, end + 1):
        line_size = len(lines[line_no - 1]) + 1
        if part_size and part_size + line_size > max_chars:
            spans.append((part_start, line_no - 1, f"{heading} (part {part_number})"))
            part_number += 1
            part_start = line_no
            part_size = 0
        part_size += line_size
    if part_size:
        spans.append((part_start, end, f"{heading} (part {part_number})"))


def _window_spans(lines: list[str], name: str, max_chars: int) -> list[tuple[int, int, str, str]]:
    if not lines or not any(line.strip() for line in lines):
        return []
    spans: list[tuple[int, int, str, str]] = []
    start = 1
    size = 0
    part = 1
    for index, line in enumerate(lines, start=1):
        line_size = len(line) + 1
        if size and size + line_size > max_chars:
            spans.append((start, index - 1, f"{name} (part {part})", "\n".join(lines[start - 1 : index - 1])))
            part += 1
            start = index
            size = 0
        size += line_size
    spans.append((start, len(lines), f"{name} (part {part})", "\n".join(lines[start - 1 :])))
    return [span for span in spans if span[3].strip()]
