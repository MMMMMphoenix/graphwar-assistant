"""SQLite storage: build, incrementally update and inspect the BM25 index."""

from __future__ import annotations

import sqlite3
import time
from pathlib import Path

from . import CHUNKER_VERSION, KbError, SCHEMA_VERSION, TOKENIZER_VERSION
from .chunker import chunk_file
from .config import Config
from .corpus import ScanResult, corpus_signature, scan_corpus
from .tokenizer import tokenize
from .util import local_now

_SCHEMA = """
CREATE TABLE IF NOT EXISTS meta (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS files (
    path        TEXT PRIMARY KEY,
    source_id   TEXT NOT NULL,
    kind        TEXT NOT NULL,
    weight      REAL NOT NULL,
    size        INTEGER NOT NULL,
    mtime       REAL NOT NULL,
    sha256      TEXT NOT NULL,
    indexed_at  TEXT NOT NULL,
    chunk_count INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS chunks (
    id          INTEGER PRIMARY KEY,
    path        TEXT NOT NULL,
    ordinal     INTEGER NOT NULL,
    start_line  INTEGER NOT NULL,
    end_line    INTEGER NOT NULL,
    heading     TEXT NOT NULL,
    kind        TEXT NOT NULL,
    source_id   TEXT NOT NULL,
    weight      REAL NOT NULL,
    text        TEXT NOT NULL,
    token_count REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_chunks_path ON chunks(path);
CREATE INDEX IF NOT EXISTS idx_chunks_kind ON chunks(kind);
CREATE TABLE IF NOT EXISTS postings (
    term     TEXT NOT NULL,
    chunk_id INTEGER NOT NULL,
    tf       REAL NOT NULL,
    PRIMARY KEY (term, chunk_id)
) WITHOUT ROWID;
"""

_META_KEYS = (
    "schema_version",
    "chunker_version",
    "settings_sig",
    "corpus_sig",
    "built_at",
    "chunk_count",
    "file_count",
    "avgdl",
)


def connect(cfg: Config, *, create: bool = False) -> sqlite3.Connection:
    """Open the index database, with a clear error when it is missing or corrupt."""
    path = cfg.index_path
    if not create and not path.is_file():
        raise KbError(f"索引不存在: {path}\n先运行: py -3 -m kb update")
    if create:
        path.parent.mkdir(parents=True, exist_ok=True)
    try:
        connection = sqlite3.connect(str(path), timeout=30.0)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("PRAGMA synchronous=NORMAL")
    except sqlite3.DatabaseError as exc:
        raise KbError(
            f"索引损坏或不是知识库索引: {path}\n"
            "运行 py -3 -m kb update --force 重新构建"
        ) from exc
    return connection


def _ensure_schema(connection: sqlite3.Connection) -> None:
    connection.executescript(_SCHEMA)


def read_meta(connection: sqlite3.Connection) -> dict[str, str]:
    return {row["key"]: row["value"] for row in connection.execute("SELECT key, value FROM meta")}


def _write_meta(connection: sqlite3.Connection, values: dict[str, str]) -> None:
    connection.executemany(
        "INSERT OR REPLACE INTO meta(key, value) VALUES (?, ?)", sorted(values.items())
    )


def index_exists(cfg: Config) -> bool:
    return cfg.index_path.is_file()


def _delete_file(connection: sqlite3.Connection, rel_path: str) -> None:
    connection.execute(
        "DELETE FROM postings WHERE chunk_id IN (SELECT id FROM chunks WHERE path = ?)",
        (rel_path,),
    )
    connection.execute("DELETE FROM chunks WHERE path = ?", (rel_path,))
    connection.execute("DELETE FROM files WHERE path = ?", (rel_path,))


def _fields_sig(config: Config) -> str:
    return config.settings_sig()


def _index_meta_is_compatible(
    connection: sqlite3.Connection, cfg: Config
) -> tuple[bool, dict[str, str]]:
    try:
        meta = read_meta(connection)
    except sqlite3.Error:
        return False, {}
    compatible = (
        meta.get("schema_version") == str(SCHEMA_VERSION)
        and meta.get("chunker_version") == str(CHUNKER_VERSION)
        and meta.get("settings_sig") == _fields_sig(cfg)
    )
    return compatible, meta


def _tf_for_chunk(cfg: Config, heading: str, path: str, text: str) -> dict[str, float]:
    """Fielded term frequencies: body + boosted heading + boosted path tokens."""
    tf: dict[str, float] = {}
    for token in tokenize(text):
        tf[token] = tf.get(token, 0.0) + 1.0
    for token in tokenize(heading):
        tf[token] = tf.get(token, 0.0) + cfg.search.title_boost
    for token in tokenize(path):
        tf[token] = tf.get(token, 0.0) + cfg.search.path_boost
    return tf


def _insert_file(
    connection: sqlite3.Connection, cfg: Config, record, now: str
) -> int:
    chunks = chunk_file(
        record.rel,
        record.text,
        kind=record.kind,
        source_id=record.source_id,
        chunk_cfg=cfg.chunking,
    )
    for chunk in chunks:
        tf = _tf_for_chunk(cfg, chunk.heading, chunk.path, chunk.text)
        cursor = connection.execute(
            """
            INSERT INTO chunks
                (path, ordinal, start_line, end_line, heading, kind, source_id,
                 weight, text, token_count)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                chunk.path,
                chunk.ordinal,
                chunk.start_line,
                chunk.end_line,
                chunk.heading,
                chunk.kind,
                chunk.source_id,
                record.weight,
                chunk.text,
                sum(tf.values()),
            ),
        )
        chunk_id = int(cursor.lastrowid)
        connection.executemany(
            "INSERT INTO postings(term, chunk_id, tf) VALUES (?, ?, ?)",
            [(term, chunk_id, value) for term, value in tf.items()],
        )
    connection.execute(
        """
        INSERT OR REPLACE INTO files
            (path, source_id, kind, weight, size, mtime, sha256, indexed_at, chunk_count)
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            record.rel,
            record.source_id,
            record.kind,
            record.weight,
            record.size,
            record.mtime,
            record.sha256,
            now,
            len(chunks),
        ),
    )
    return len(chunks)


def _existing_files(connection: sqlite3.Connection) -> dict[str, tuple[str, str, str, float]]:
    return {
        row["path"]: (row["sha256"], row["source_id"], row["kind"], row["weight"])
        for row in connection.execute("SELECT path, sha256, source_id, kind, weight FROM files")
    }


def build(cfg: Config, *, force: bool = False) -> dict:
    """Build or incrementally update the index and return build statistics."""
    started = time.perf_counter()
    scan = scan_corpus(cfg)
    path = cfg.index_path

    full_rebuild = force or not path.is_file()
    connection: sqlite3.Connection | None = None
    if not full_rebuild:
        connection = connect(cfg)
        compatible, _meta = _index_meta_is_compatible(connection, cfg)
        if not compatible:
            connection.close()
            connection = None
            full_rebuild = True

    if full_rebuild:
        path.parent.mkdir(parents=True, exist_ok=True)
        for suffix in ("", "-wal", "-shm"):
            stale = Path(str(path) + suffix)
            if stale.exists():
                try:
                    stale.unlink()
                except PermissionError as exc:
                    raise KbError(
                        f"无法重建索引：{stale} 正被其他进程占用；"
                        "关闭正在运行的 kb search/serve 后重试"
                    ) from exc
        connection = connect(cfg, create=True)
    assert connection is not None
    try:
        _ensure_schema(connection)

        added: list[str] = []
        changed: list[str] = []
        removed: list[str] = []
        if full_rebuild:
            added = list(scan.files)
        else:
            existing = _existing_files(connection)
            removed = [rel for rel in existing if rel not in scan.files]
            for rel, record in scan.files.items():
                previous = existing.get(rel)
                current = (record.sha256, record.source_id, record.kind, record.weight)
                if previous is None:
                    added.append(rel)
                elif previous != current:
                    changed.append(rel)

        now = local_now()
        with connection:
            for rel in removed:
                _delete_file(connection, rel)
            for rel in [*changed, *added]:
                record = scan.files[rel]
                if rel in changed:
                    _delete_file(connection, rel)
                _insert_file(connection, cfg, record, now)

            row = connection.execute(
                "SELECT COUNT(*) AS chunks, COALESCE(AVG(token_count), 0.0) AS avgdl FROM chunks"
            ).fetchone()
            chunk_count = int(row["chunks"])
            avgdl = float(row["avgdl"])
            meta = {
                "schema_version": str(SCHEMA_VERSION),
                "chunker_version": str(CHUNKER_VERSION),
                "tokenizer_version": str(TOKENIZER_VERSION),
                "settings_sig": _fields_sig(cfg),
                "corpus_sig": corpus_signature(scan.files),
                "built_at": now,
                "chunk_count": str(chunk_count),
                "file_count": str(len(scan.files)),
                "avgdl": repr(avgdl),
            }
            _write_meta(connection, meta)
            connection.execute("PRAGMA optimize")
    finally:
        connection.close()

    elapsed = time.perf_counter() - started
    return {
        "build_type": "full" if full_rebuild else "incremental",
        "files": len(scan.files),
        "chunks": chunk_count,
        "added": len(added),
        "changed": len(changed),
        "removed": len(removed),
        "unchanged": len(scan.files) - len(added) - len(changed),
        "skipped": scan.skipped,
        "warnings": scan.warnings,
        "seconds": elapsed,
        "index_path": str(path),
        "built_at": now,
    }


def load_meta_or_fail(cfg: Config) -> tuple[sqlite3.Connection, dict[str, str]]:
    connection = connect(cfg)
    meta = read_meta(connection)
    if meta.get("schema_version") != str(SCHEMA_VERSION):
        connection.close()
        raise KbError("索引 schema 版本不匹配，请运行: py -3 -m kb update --force")
    return connection, meta


def iter_chunks(cfg: Config):
    """Yield every chunk as a JSON-serialisable dict (used by ``kb export``)."""
    connection = connect(cfg)
    try:
        for row in connection.execute(
            """
            SELECT id, path, ordinal, start_line, end_line, heading, kind,
                   source_id, weight, text, token_count
            FROM chunks ORDER BY path, ordinal
            """
        ):
            yield dict(row)
    finally:
        connection.close()


def status(cfg: Config, scan: ScanResult | None = None) -> dict:
    """Report index freshness and basic statistics without writing anything."""
    result: dict = {
        "index_path": str(cfg.index_path),
        "exists": cfg.index_path.is_file(),
        "fresh": False,
        "built_at": None,
        "file_count": 0,
        "chunk_count": 0,
        "avgdl": 0.0,
        "corpus_chars": 0,
        "corpus_files": 0,
        "pending_changes": [],
        "size_mb": 0.0,
        "settings_sig": cfg.settings_sig(),
    }
    if scan is None:
        scan = scan_corpus(cfg)
    result["corpus_files"] = len(scan.files)
    result["corpus_chars"] = sum(len(record.text) for record in scan.files.values())
    result["warnings"] = list(scan.warnings)
    if not result["exists"]:
        return result

    result["size_mb"] = round(cfg.index_path.stat().st_size / (1024 * 1024), 2)
    connection = connect(cfg)
    try:
        meta = read_meta(connection)
        result["built_at"] = meta.get("built_at")
        result["file_count"] = int(meta.get("file_count", "0"))
        result["chunk_count"] = int(meta.get("chunk_count", "0"))
        result["avgdl"] = float(meta.get("avgdl", "0") or 0.0)
        if meta.get("settings_sig") != cfg.settings_sig():
            result["pending_changes"].append(
                "配置/分块/分词规则已变化；运行 kb update 会自动全量重建"
            )
            return result
        if meta.get("corpus_sig") == corpus_signature(scan.files):
            result["fresh"] = True
            return result
        indexed = _existing_files(connection)
        result["pending_changes"] = [
            f"+ {rel}" for rel in scan.files if rel not in indexed
        ][:20]
        result["pending_changes"] += [
            f"~ {rel}"
            for rel, record in scan.files.items()
            if rel in indexed and indexed[rel][0] != record.sha256
        ][:20]
        result["pending_changes"] += [
            f"- {rel}" for rel in indexed if rel not in scan.files
        ][:20]
    finally:
        connection.close()
    return result


__all__ = [
    "build",
    "connect",
    "index_exists",
    "iter_chunks",
    "load_meta_or_fail",
    "read_meta",
    "status",
]
