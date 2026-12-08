"""Corpus discovery: which repository files are indexed and how they are read."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path

from . import KbError
from .config import Config, SourceConfig
from .util import glob_match, matches_any, read_text_file, rel_posix, sha256_text


@dataclass(frozen=True)
class FileRecord:
    """A text file selected for indexing."""

    rel: str
    abs_path: Path
    source_id: str
    kind: str
    weight: float
    size: int
    mtime: float
    sha256: str
    text: str


@dataclass
class ScanResult:
    files: dict[str, FileRecord]
    warnings: list[str]
    skipped: int


def _iter_pattern(root: Path, pattern: str) -> list[Path]:
    """Resolve one include pattern to files (fast path for exact paths)."""
    if not any(char in pattern for char in "*?"):
        candidate = root / pattern
        return [candidate] if candidate.is_file() else []
    expanded = pattern
    if expanded == "**":
        expanded = "**/*"
    elif expanded.endswith("/**"):
        # ``Path.glob("dir/**")`` yields directories only; files need "dir/**/*".
        expanded = expanded + "/*"
    try:
        matches = list(root.glob(expanded))
    except (OSError, ValueError) as exc:  # pragma: no cover - invalid pattern
        raise KbError(f"无法展开 include 模式 {pattern!r}: {exc}") from exc
    return [path for path in matches if path.is_file()]


def files_for_patterns(root: Path, patterns: tuple[str, ...] | list[str]) -> dict[str, Path]:
    """Return ``{repo_relative_path: absolute_path}`` for a list of globs."""
    files: dict[str, Path] = {}
    for pattern in patterns:
        for path in _iter_pattern(root, pattern):
            try:
                rel = rel_posix(root, path)
            except ValueError:  # pragma: no cover - pattern escaped the root
                continue
            files[rel] = path
    return dict(sorted(files.items()))


def scan_corpus(cfg: Config) -> ScanResult:
    """Discover and read every file described by ``sources`` in the config."""
    records: dict[str, FileRecord] = {}
    warnings: list[str] = []
    skipped = 0
    assigned: set[str] = set()

    for source in cfg.sources:
        candidates: set[Path] = set()
        for pattern in source.include:
            candidates.update(_iter_pattern(cfg.root, pattern))
        for abs_path in sorted(candidates):
            try:
                rel = rel_posix(cfg.root, abs_path)
            except ValueError:  # pragma: no cover - defensive
                continue
            if rel in assigned:
                continue
            if matches_any(rel, cfg.exclude):
                skipped += 1
                continue
            if matches_any(rel, source.exclude):
                skipped += 1
                continue
            assigned.add(rel)
            try:
                text = read_text_file(abs_path, cfg.max_file_bytes)
                stat = abs_path.stat()
            except (OSError, KbError) as exc:
                warnings.append(str(exc))
                continue
            records[rel] = FileRecord(
                rel=rel,
                abs_path=abs_path,
                source_id=source.id,
                kind=source.kind,
                weight=source.weight,
                size=stat.st_size,
                mtime=stat.st_mtime,
                sha256=sha256_text(text),
                text=text,
            )

    return ScanResult(files=dict(sorted(records.items())), warnings=warnings, skipped=skipped)


def corpus_signature(files: dict[str, FileRecord]) -> str:
    """Stable fingerprint of the indexed file set and their content hashes."""
    payload = [
        [rel, record.sha256, record.source_id, record.kind, record.weight]
        for rel, record in sorted(files.items())
    ]
    blob = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
    return hashlib.sha256(blob).hexdigest()


def file_fingerprint(cfg: Config, rel_path: str) -> str | None:
    """Content hash used by the contract's reviewed-file verification."""
    path = cfg.root / rel_path
    if not path.is_file():
        return None
    try:
        return sha256_text(read_text_file(path, cfg.max_file_bytes))
    except KbError:
        return None


def aggregate_fingerprint(cfg: Config, rel_paths: list[str]) -> str | None:
    """Fingerprint of a set of files (used for glob-owned code areas)."""
    parts: list[str] = []
    for rel in sorted(rel_paths):
        digest = file_fingerprint(cfg, rel)
        if digest is not None:
            parts.append(f"{rel}\0{digest}")
    if not parts:
        return None
    return hashlib.sha256("\n".join(parts).encode("utf-8")).hexdigest()


def describe_source(source: SourceConfig) -> str:
    return f"{source.id}({source.kind})"


def is_excluded(cfg: Config, rel_path: str) -> bool:
    return matches_any(rel_path, cfg.exclude)


def glob_for_files(root: Path, pattern: str) -> list[str]:
    """Repository-relative files matching one glob (contract helper)."""
    return list(files_for_patterns(root, [pattern]).keys())


__all__ = [
    "FileRecord",
    "ScanResult",
    "scan_corpus",
    "corpus_signature",
    "file_fingerprint",
    "aggregate_fingerprint",
    "files_for_patterns",
    "describe_source",
    "is_excluded",
    "glob_for_files",
]
