"""Small shared helpers: glob matching, paths, hashing and text IO."""

from __future__ import annotations

import hashlib
import os
import re
import tempfile
from datetime import date, datetime
from functools import lru_cache
from pathlib import Path

from . import KbError


def rel_posix(root: Path, path: Path) -> str:
    """Return *path* relative to *root* with forward slashes."""
    return path.resolve().relative_to(root.resolve()).as_posix()


@lru_cache(maxsize=512)
def compile_glob(pattern: str) -> re.Pattern[str]:
    """Translate a repo-relative glob to a regular expression.

    Supported syntax is ``*`` (one path segment), ``**`` (zero or more path
    segments), ``?`` (one character) and literal text.  The patterns are always
    matched against forward-slash relative paths so behaviour is identical on
    Windows and POSIX.
    """
    out: list[str] = ["^"]
    i = 0
    n = len(pattern)
    while i < n:
        ch = pattern[i]
        if ch == "*":
            if i + 1 < n and pattern[i + 1] == "*":
                i += 2
                if i < n and pattern[i] == "/":
                    i += 1
                    out.append("(?:.*/)?")
                else:
                    out.append(".*")
                continue
            out.append("[^/]*")
        elif ch == "?":
            out.append("[^/]")
        else:
            out.append(re.escape(ch))
        i += 1
    out.append("$")
    return re.compile("".join(out))


def glob_match(path: str, pattern: str) -> bool:
    """Match a repo-relative forward-slash path against a glob pattern."""
    return compile_glob(pattern).match(path) is not None


def matches_any(path: str, patterns: tuple[str, ...] | list[str]) -> bool:
    return any(glob_match(path, pattern) for pattern in patterns)


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def read_text_file(path: Path, max_bytes: int = 4 * 1024 * 1024) -> str:
    """Read a UTF-8 text file with normalized newlines.

    Handles a UTF-8 BOM, CRLF checkouts and (as a last resort) undecodable
    bytes.  Raises :class:`KbError` when the file is too large or unreadable.
    """
    try:
        size = path.stat().st_size
    except OSError as exc:  # pragma: no cover - rare race
        raise KbError(f"无法读取文件 {path}: {exc}") from exc
    if size > max_bytes:
        raise KbError(f"文件过大，跳过索引: {path} ({size} 字节)")
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise KbError(f"无法读取文件 {path}: {exc}") from exc
    try:
        text = data.decode("utf-8-sig")
    except UnicodeDecodeError:
        text = data.decode("utf-8", errors="replace")
    return text.replace("\r\n", "\n").replace("\r", "\n")


def local_now() -> str:
    """Current local time as an ISO-8601 string with minute precision."""
    return datetime.now().isoformat(timespec="seconds")


def today_iso() -> str:
    return date.today().isoformat()


def parse_iso_date(value: str) -> date:
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError) as exc:
        raise KbError(f"日期格式必须是 YYYY-MM-DD: {value!r}") from exc


def days_between(start: date, end: date) -> int:
    return (end - start).days


def short_text(text: str, limit: int) -> str:
    text = " ".join(text.split())
    if len(text) <= limit:
        return text
    return text[: max(0, limit - 1)].rstrip() + "…"


def atomic_write_text(path: Path, text: str) -> None:
    """Write *text* atomically next to *path* (works on Windows too)."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=path.name + ".", suffix=".tmp", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):  # pragma: no cover - defensive
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
