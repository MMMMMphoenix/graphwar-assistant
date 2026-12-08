"""Maintenance-contract validation for the knowledge base.

The contract has two halves:

* ``kb/CONTRACT.md`` – the human-readable rules (what to update, who owns it,
  how fresh it must be);
* ``kb/MANIFEST.json`` – the machine-readable registry that ``kb check``
  validates (ownership, coverage, review fingerprints, waivers).

Every check emits a *rule id* (``K001`` …) that is documented in
``kb/CONTRACT.md``.  Errors fail the check; warnings fail it under ``--strict``
(which is what CI and the optional pre-commit hook use).
"""

from __future__ import annotations

import json
import posixpath
import re
import subprocess
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path

from . import KbError
from .config import Config
from .corpus import (
    file_fingerprint,
    files_for_patterns,
    scan_corpus,
)
from .store import status as index_status
from .util import (
    atomic_write_text,
    glob_match,
    local_now,
    matches_any,
    parse_iso_date,
    read_text_file,
    today_iso,
)

KNOWN_RULES = {
    "K001": "MANIFEST 结构合法",
    "K002": "覆盖：每个索引文件都有归属，必需文档逐个登记",
    "K003": "登记的路径存在且可检索",
    "K004": "复核时效与内容指纹",
    "K005": "负责人合法",
    "K006": "知识条目格式与引用可解析",
    "K007": "Markdown 相对链接可解析",
    "K008": "索引与语料同步",
    "K009": "生成物/敏感文件未被 git 跟踪",
    "K010": "豁免有效且未过期",
    "K011": "契约版本一致",
}

_STATUSES = ("canonical", "reference", "historical", "deprecated", "draft")
_KINDS = ("doc", "knowledge", "code", "test", "config", "legal", "meta")
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_BACKTICK_RE = re.compile(r"`([^`\n]+)`")
_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)\s]+)(?:\s+\"[^\"]*\")?\)")
_CITATION_MARKERS = ("来源：", "来源:", "证据：", "证据:")
_FENCE_RE = re.compile(r"(?ms)^[ \t]*(`{3,}|~{3,}).*?^[ \t]*\1[^\n]*$")


def _strip_fenced_blocks(text: str) -> str:
    """Remove fenced code blocks so examples cannot satisfy or trip the rules."""
    return _FENCE_RE.sub("", text)


@dataclass
class CheckResult:
    rule: str
    severity: str  # "error" | "warning" | "info"
    message: str
    entry: str | None = None
    path: str | None = None
    waivable: bool = True

    def to_dict(self) -> dict:
        return {
            "rule": self.rule,
            "severity": self.severity,
            "message": self.message,
            "entry": self.entry,
            "path": self.path,
            "waivable": self.waivable,
        }


@dataclass
class Report:
    strict: bool
    results: list[CheckResult] = field(default_factory=list)
    waived: list[dict] = field(default_factory=list)
    scan_warnings: list[str] = field(default_factory=list)

    @property
    def errors(self) -> list[CheckResult]:
        return [item for item in self.results if item.severity == "error"]

    @property
    def warnings(self) -> list[CheckResult]:
        return [item for item in self.results if item.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors

    def to_dict(self) -> dict:
        return {
            "ok": self.ok,
            "strict": self.strict,
            "errors": len(self.errors),
            "warnings": len(self.warnings),
            "waived": self.waived,
            "scan_warnings": self.scan_warnings,
            "results": [item.to_dict() for item in self.results],
        }


def manifest_path(cfg: Config) -> Path:
    return cfg.root / "kb" / "MANIFEST.json"


def load_manifest(cfg: Config) -> dict:
    path = manifest_path(cfg)
    if not path.is_file():
        raise KbError(f"找不到知识库清单: {path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise KbError(f"MANIFEST.json 不是合法 JSON: {exc}") from exc
    if not isinstance(data, dict):
        raise KbError("MANIFEST.json 顶层必须是对象")
    return data


def save_manifest(cfg: Config, manifest: dict) -> None:
    manifest = dict(manifest)
    manifest["updated"] = local_now()[:10]
    atomic_write_text(
        manifest_path(cfg),
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
    )


# ---------------------------------------------------------------------------
# Entry helpers
# ---------------------------------------------------------------------------


def _entries(manifest: dict) -> list[dict]:
    entries = manifest.get("entries")
    return [entry for entry in entries if isinstance(entry, dict)] if isinstance(entries, list) else []


def entry_patterns(entry: dict) -> tuple[str, ...]:
    if isinstance(entry.get("path"), str):
        return (entry["path"],)
    glob = entry.get("path_glob")
    if isinstance(glob, list):
        return tuple(str(item) for item in glob)
    if isinstance(glob, str):
        return (glob,)
    return ()


def entry_matches(entry: dict, rel_path: str) -> bool:
    path = entry.get("path")
    if isinstance(path, str):
        return rel_path == path
    return any(glob_match(rel_path, pattern) for pattern in entry_patterns(entry))


def _waiver_matches(waiver: dict, result: CheckResult) -> bool:
    if not result.waivable:
        return False
    if str(waiver.get("rule")) != result.rule:
        return False
    target = waiver.get("entry") or waiver.get("path")
    if not isinstance(target, str) or not target or target == "*":
        return False
    if result.entry and target == result.entry:
        return True
    if result.path and glob_match(result.path, target):
        return True
    return False


# ---------------------------------------------------------------------------
# The check driver
# ---------------------------------------------------------------------------


def run_checks(
    cfg: Config,
    *,
    strict: bool = False,
    include_index: bool = True,
) -> Report:
    manifest = load_manifest(cfg)
    report = Report(strict=strict)
    scan = scan_corpus(cfg)
    report.scan_warnings = list(scan.warnings)
    all_entries = _entries(manifest)

    _check_schema(cfg, manifest, all_entries, report)
    _check_coverage(cfg, scan.files.keys(), all_entries, report)
    _check_paths(cfg, scan.files.keys(), all_entries, report)
    _check_reviews(cfg, all_entries, report)
    _check_owners(cfg, all_entries, report)
    _check_knowledge(cfg, scan.files.keys(), all_entries, report)
    _check_markdown_links(cfg, scan.files.keys(), report)
    if include_index:
        _check_index_fresh(cfg, scan, report)
    _check_tracked(cfg, report)
    _check_contract_version(cfg, manifest, report)
    _apply_waivers(manifest, report, all_entries)
    if strict:
        for item in report.results:
            if item.severity == "warning":
                item.severity = "error"
    return report


def _check_schema(
    cfg: Config, manifest: dict, entries: list[dict], report: Report
) -> None:
    if manifest.get("schema_version") != 1:
        report.results.append(
            CheckResult("K001", "error", "MANIFEST.json 的 schema_version 必须是 1")
        )
    try:
        parse_iso_date(str(manifest.get("updated", "")))
    except KbError:
        report.results.append(
            CheckResult("K001", "warning", "MANIFEST.json 缺少合法的 updated 日期（YYYY-MM-DD）")
        )
    ids: dict[str, int] = {}
    for index, entry in enumerate(entries):
        entry_id = entry.get("id")
        label = f"entries[{index}]"
        if not isinstance(entry_id, str) or not entry_id:
            report.results.append(CheckResult("K001", "error", f"{label} 缺少 id", entry=str(entry_id)))
            continue
        if entry_id in ids:
            report.results.append(
                CheckResult("K001", "error", f"条目 id 重复: {entry_id}", entry=entry_id)
            )
        ids[entry_id] = ids.get(entry_id, 0) + 1
        if not isinstance(entry.get("title"), str) or not entry["title"].strip():
            report.results.append(CheckResult("K001", "error", f"{entry_id} 缺少 title", entry=entry_id))
        if not isinstance(entry.get("summary"), str) or not entry["summary"].strip():
            report.results.append(
                CheckResult("K001", "error", f"{entry_id} 缺少 summary（负责人的一句话说明）", entry=entry_id)
            )
        if entry.get("kind") not in _KINDS:
            report.results.append(
                CheckResult("K001", "error", f"{entry_id} 的 kind 必须是 {', '.join(_KINDS)}", entry=entry_id)
            )
        if entry.get("status") not in _STATUSES:
            report.results.append(
                CheckResult(
                    "K001",
                    "error",
                    f"{entry_id} 的 status 必须是 {', '.join(_STATUSES)}",
                    entry=entry_id,
                )
            )
        has_path = isinstance(entry.get("path"), str)
        has_glob = isinstance(entry.get("path_glob"), (str, list))
        if has_path == has_glob:
            report.results.append(
                CheckResult(
                    "K001",
                    "error",
                    f"{entry_id} 必须且只能有 path 或 path_glob 之一",
                    entry=entry_id,
                )
            )
        if entry.get("status") == "canonical" and has_glob:
            report.results.append(
                CheckResult(
                    "K001",
                    "error",
                    "canonical 文档必须用 path 逐文件登记（path_glob 会跳过复核与指纹检查）",
                    entry=entry_id,
                )
            )
        tags = entry.get("tags", [])
        if not isinstance(tags, list) or not all(isinstance(tag, str) for tag in tags):
            report.results.append(
                CheckResult("K001", "error", f"{entry_id} 的 tags 必须是字符串数组", entry=entry_id)
            )
        if "reviewed" in entry:
            try:
                parse_iso_date(str(entry["reviewed"]))
            except KbError:
                report.results.append(
                    CheckResult("K001", "error", f"{entry_id} 的 reviewed 日期非法", entry=entry_id)
                )
        if "review_interval_days" in entry:
            value = entry["review_interval_days"]
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                report.results.append(
                    CheckResult(
                        "K001",
                        "error",
                        f"{entry_id} 的 review_interval_days 必须是正整数",
                        entry=entry_id,
                    )
                )
        if "reviewed_sha256" in entry and not _SHA256_RE.match(str(entry["reviewed_sha256"])):
            report.results.append(
                CheckResult("K001", "error", f"{entry_id} 的 reviewed_sha256 不是 sha256", entry=entry_id)
            )
    if not entries:
        report.results.append(CheckResult("K001", "error", "MANIFEST.json 里没有任何条目"))


def _check_coverage(
    cfg: Config, scan_paths, entries: list[dict], report: Report
) -> None:
    scan_set = set(scan_paths)
    scanned = sorted(scan_set)
    for rel_path in scanned:
        if not any(entry_matches(entry, rel_path) for entry in entries):
            report.results.append(
                CheckResult(
                    "K002",
                    "error",
                    "文件已进入索引，但 MANIFEST 里没有归属条目",
                    path=rel_path,
                )
            )
    exact_paths = {entry["path"] for entry in entries if isinstance(entry.get("path"), str)}
    for pattern in cfg.contract.required_globs:
        disk = files_for_patterns(cfg.root, [pattern])
        if not disk:
            report.results.append(
                CheckResult("K002", "error", f"contract.required_globs 没有匹配到文件: {pattern}")
            )
            continue
        for rel_path in sorted(disk):
            if rel_path not in exact_paths:
                report.results.append(
                    CheckResult(
                        "K002",
                        "error",
                        "契约要求逐文件登记的文档缺少 path 条目（不能用目录级 path_glob 代替）",
                        path=rel_path,
                    )
                )
            if rel_path not in scan_set:
                report.results.append(
                    CheckResult(
                        "K002",
                        "error",
                        "契约要求登记的文档没有进入索引语料（检查 sources/exclude）",
                        path=rel_path,
                    )
                )


def _check_paths(
    cfg: Config, scan_paths, entries: list[dict], report: Report
) -> None:
    scan_set = set(scan_paths)
    for entry in entries:
        entry_id = str(entry.get("id", "?"))
        path = entry.get("path")
        if isinstance(path, str):
            if not (cfg.root / path).is_file():
                report.results.append(
                    CheckResult("K003", "error", "登记的 path 不存在", entry=entry_id, path=path)
                )
            elif path not in scan_set:
                report.results.append(
                    CheckResult(
                        "K003",
                        "warning",
                        "已登记但没有被索引（检查 sources/exclude，该文档将无法被检索）",
                        entry=entry_id,
                        path=path,
                    )
                )
            continue
        patterns = entry_patterns(entry)
        if patterns and not files_for_patterns(cfg.root, list(patterns)):
            report.results.append(
                CheckResult(
                    "K003",
                    "warning",
                    "path_glob 没有匹配到任何文件",
                    entry=entry_id,
                )
            )


def _check_reviews(cfg: Config, entries: list[dict], report: Report) -> None:
    today = date.today()
    for entry in entries:
        if not isinstance(entry.get("path"), str):
            continue  # code areas are not fingerprinted; ownership + review suffice
        entry_id = str(entry.get("id", "?"))
        status = entry.get("status")
        if status in ("historical", "deprecated"):
            continue
        reviewed_raw = entry.get("reviewed")
        interval = entry.get("review_interval_days")
        digest = entry.get("reviewed_sha256")
        canonical = status == "canonical"

        if not reviewed_raw:
            report.results.append(
                CheckResult(
                    "K004",
                    "error" if canonical else "warning",
                    "缺少 reviewed 日期（复核后运行 kb review --id <id>）",
                    entry=entry_id,
                    path=entry["path"],
                )
            )
            continue
        reviewed = parse_iso_date(str(reviewed_raw))
        if reviewed > today:
            report.results.append(
                CheckResult(
                    "K004",
                    "error",
                    f"reviewed 日期在未来（{reviewed_raw}）；复核日期必须是已发生的日期",
                    entry=entry_id,
                    path=entry["path"],
                    waivable=False,
                )
            )
        if not interval:
            report.results.append(
                CheckResult(
                    "K004",
                    "error" if canonical else "warning",
                    "缺少 review_interval_days（文档的复核周期）",
                    entry=entry_id,
                    path=entry["path"],
                )
            )
            continue
        overdue_days = (today - reviewed).days - int(interval) - cfg.contract.review_grace_days
        if overdue_days > 0:
            report.results.append(
                CheckResult(
                    "K004",
                    "warning",
                    f"复核已过期 {overdue_days} 天；要么复核后运行 kb review --id {entry_id}，"
                    "要么降级 status",
                    entry=entry_id,
                    path=entry["path"],
                )
            )
        if not digest:
            report.results.append(
                CheckResult(
                    "K004",
                    "error" if canonical else "warning",
                    f"缺少 reviewed_sha256；运行 kb review --id {entry_id} 记录内容指纹",
                    entry=entry_id,
                    path=entry["path"],
                )
            )
            continue
        current = file_fingerprint(cfg, entry["path"])
        if current is None:
            continue  # K003 already reports the missing file
        if current != digest:
            report.results.append(
                CheckResult(
                    "K004",
                    "warning",
                    "内容在复核后发生变化；确认内容正确后运行 "
                    f"kb review --id {entry_id} 刷新指纹",
                    entry=entry_id,
                    path=entry["path"],
                    waivable=False,
                )
            )


def _check_owners(cfg: Config, entries: list[dict], report: Report) -> None:
    valid = set(cfg.roles) | {cfg.human_owner}
    for entry in entries:
        owner = entry.get("owner")
        if not isinstance(owner, str) or owner not in valid:
            report.results.append(
                CheckResult(
                    "K005",
                    "error",
                    f"owner 必须是 {', '.join(sorted(valid))} 之一",
                    entry=str(entry.get("id", "?")),
                )
            )


def _check_knowledge(
    cfg: Config, scan_paths, entries: list[dict], report: Report
) -> None:
    knowledge_files = files_for_patterns(cfg.root, ["knowledge/*.md"])
    exact_paths = {entry["path"] for entry in entries if isinstance(entry.get("path"), str)}
    known_basenames = {path.rsplit("/", 1)[-1] for path in scan_paths} | {
        path.rsplit("/", 1)[-1] for path in exact_paths
    }
    for rel_path in sorted(knowledge_files):
        try:
            text = read_text_file(knowledge_files[rel_path], cfg.max_file_bytes)
        except KbError as exc:  # pragma: no cover - unreadable file
            report.results.append(CheckResult("K006", "error", str(exc), path=rel_path))
            continue
        body = _strip_fenced_blocks(text)
        if rel_path not in exact_paths:
            report.results.append(
                CheckResult(
                    "K006",
                    "error",
                    "知识条目必须在 MANIFEST 中逐文件登记",
                    path=rel_path,
                )
            )
        first_nonempty = next(
            (line for line in body.splitlines() if line.strip()), ""
        )
        if not first_nonempty.startswith("# "):
            report.results.append(
                CheckResult("K006", "error", "知识条目第一行必须是一级标题 #", path=rel_path)
            )
        if not any(marker in body for marker in _CITATION_MARKERS):
            report.results.append(
                CheckResult(
                    "K006",
                    "error",
                    "知识条目至少需要一条（来源：`路径` 章节）标注",
                    path=rel_path,
                )
            )
        for section in cfg.contract.knowledge_required_sections:
            pattern = re.compile(r"^##\s+.*" + re.escape(section), re.MULTILINE)
            if not pattern.search(body):
                report.results.append(
                    CheckResult(
                        "K006",
                        "error",
                        f"知识条目缺少 `## {section}` 小节",
                        path=rel_path,
                    )
                )
        for marker in cfg.contract.knowledge_forbidden_markers:
            if marker in body:
                report.results.append(
                    CheckResult(
                        "K006",
                        "error",
                        f"知识条目里不允许出现占位标记 {marker}",
                        path=rel_path,
                    )
                )
        if len(text.strip()) < 200:
            report.results.append(
                CheckResult("K006", "warning", "知识条目过短（< 200 字符）", path=rel_path)
            )
        bad = [
            token
            for token in _backtick_tokens(body)
            if not _citation_resolves(cfg.root, token, known_basenames)
        ]
        if bad:
            report.results.append(
                CheckResult(
                    "K006",
                    "error",
                    "反引号引用无法解析为仓库内路径: " + ", ".join(sorted(set(bad))[:6]),
                    path=rel_path,
                )
            )


def _backtick_tokens(text: str) -> list[str]:
    return [match.group(1).strip() for match in _BACKTICK_RE.finditer(text)]


_SOURCE_EXTENSIONS = {
    "md",
    "txt",
    "py",
    "toml",
    "json",
    "yml",
    "yaml",
    "sh",
    "cfg",
    "ini",
}
# Generated artifacts (models, screenshots, datasets, logs) live outside the
# repository; citing them is fine, they just cannot be resolved on a clean clone.
_ARTIFACT_EXTENSIONS = {
    "npz",
    "png",
    "jpg",
    "jpeg",
    "bmp",
    "gif",
    "csv",
    "jsonl",
    "log",
    "jar",
    "db",
    "sqlite3",
    "pkl",
    "pt",
    "onnx",
    "zip",
    "gz",
    "bmp",
}


_ARTIFACT_PREFIXES = (
    "data/",
    "debug/",
    "models/",
    "botmain/data/",
    "botmain/debug/",
    "botmain/models/",
)


def _citation_resolves(
    root: Path, token: str, known_basenames: set[str] | None = None
) -> bool:
    """True when a backticked token does not look like a path, or the path exists."""
    token = token.strip().replace("\\", "/")
    if not token:
        return True
    token = re.sub(r":\d+(?:-\d+)?$", "", token)  # file.py:12-34 -> file.py
    token = token.rstrip("/")
    if token.startswith(("http://", "https://", "mailto:")):
        return True
    if re.match(r"^[A-Za-z]:/", token) or token.startswith("/"):
        return Path(token).exists()
    if any(char in token for char in " \t"):
        return True  # commands and prose, not paths
    if token.startswith(("-", "py ", "python ")):
        return True  # CLI flags and command snippets
    basename = token.rsplit("/", 1)[-1]
    extension = basename.rsplit(".", 1)[-1].lower() if "." in basename else ""
    if extension in _ARTIFACT_EXTENSIONS:
        return True  # not in the repository; citations to generated artifacts are allowed
    if token.startswith(_ARTIFACT_PREFIXES):
        return True  # generated data/debug/model trees are not in the repository
    if token.startswith("references/oss/") and token.count("/") >= 2:
        return True  # third-party sources are local-only
    looks_like_path = "/" in token or extension in _SOURCE_EXTENSIONS
    if not looks_like_path:
        return True
    if "*" in token or "?" in token:
        return bool(files_for_patterns(root, [token]))
    if "/" not in token and known_basenames is not None:
        # A bare script/document name such as `solve.py` is resolved through the
        # corpus so entries can cite files without repeating the full path.
        if token in known_basenames:
            return True
    return (root / token).exists()


def _check_markdown_links(cfg: Config, scan_paths, report: Report) -> None:
    if not cfg.contract.link_check:
        return
    for rel_path in sorted(scan_paths):
        if not rel_path.lower().endswith((".md", ".txt")):
            continue
        try:
            text = read_text_file(cfg.root / rel_path, cfg.max_file_bytes)
        except KbError:
            continue
        text = _strip_fenced_blocks(text)
        for match in _LINK_RE.finditer(text):
            target = match.group(1).strip()
            if not target or target.startswith(("#", "http://", "https://", "mailto:", "tel:")):
                continue
            if target.startswith("<") and target.endswith(">"):
                target = target[1:-1]
            target = target.split("#", 1)[0]
            if not target:
                continue
            if re.match(r"^[A-Za-z]:[\\/]", target) or target.startswith("/"):
                continue
            base = Path(rel_path).parent.as_posix()
            normalized = posixpath.normpath(posixpath.join(base, target))
            if normalized == ".." or normalized.startswith("../"):
                report.results.append(
                    CheckResult(
                        "K007",
                        "warning",
                        f"Markdown 相对链接逃逸仓库根目录: {target}",
                        path=rel_path,
                    )
                )
                continue
            if not (cfg.root / normalized).exists():
                report.results.append(
                    CheckResult(
                        "K007",
                        "warning",
                        f"Markdown 相对链接指向不存在的路径: {target}",
                        path=rel_path,
                    )
                )


def _check_index_fresh(cfg: Config, scan, report: Report) -> None:
    index = index_status(cfg, scan)
    if not index["exists"]:
        report.results.append(
            CheckResult(
                "K008",
                "error",
                "索引不存在；运行 py -3 -m kb update 后再检查",
            )
        )
        return
    if not index["fresh"]:
        detail = "；".join(index.get("pending_changes", [])) or "索引过期"
        report.results.append(
            CheckResult(
                "K008",
                "error",
                f"索引与语料不同步（{detail}）；运行 py -3 -m kb update",
            )
        )


def _check_tracked(cfg: Config, report: Report) -> None:
    tracked = _git_tracked(cfg.root)
    if tracked is None:
        report.results.append(
            CheckResult("K009", "warning", "无法运行 git ls-files，跳过生成物检查")
        )
        return
    flagged = 0
    for rel_path in tracked:
        if not matches_any(rel_path, cfg.contract.forbidden_tracked):
            continue
        if matches_any(rel_path, cfg.contract.forbidden_allow):
            continue
        flagged += 1
        if flagged <= 20:
            report.results.append(
                CheckResult(
                    "K009",
                    "error",
                    "生成物/敏感文件被 git 跟踪；从版本库移除并确认 .gitignore 覆盖",
                    path=rel_path,
                    waivable=False,
                )
            )
    if flagged > 20:
        report.results.append(
            CheckResult(
                "K009", "error", f"另有 {flagged - 20} 个同类文件被跟踪", waivable=False
            )
        )


def _git_tracked(root: Path) -> list[str] | None:
    try:
        completed = subprocess.run(
            ["git", "ls-files", "-z"],
            cwd=str(root),
            capture_output=True,
            timeout=30,
            check=False,
        )
    except (OSError, subprocess.SubprocessError):
        return None
    if completed.returncode != 0:
        return None
    text = completed.stdout.decode("utf-8", errors="replace")
    return [item.replace("\\", "/") for item in text.split("\0") if item]


def _check_contract_version(cfg: Config, manifest: dict, report: Report) -> None:
    wanted = cfg.contract.version
    if str(manifest.get("contract_version")) != wanted:
        report.results.append(
            CheckResult(
                "K011",
                "error",
                f"MANIFEST.contract_version 必须是 {wanted}",
            )
        )
    contract_path = cfg.root / "kb" / "CONTRACT.md"
    if not contract_path.is_file():
        report.results.append(CheckResult("K011", "error", "缺少 kb/CONTRACT.md"))
        return
    text = read_text_file(contract_path, cfg.max_file_bytes)
    pattern = re.compile(r"契约版本[:：]\s*([0-9]+\.[0-9]+)")
    match = pattern.search(text)
    if not match:
        report.results.append(
            CheckResult("K011", "error", "kb/CONTRACT.md 缺少 `契约版本：X.Y` 行")
        )
    elif match.group(1) != wanted:
        report.results.append(
            CheckResult(
                "K011",
                "error",
                f"kb/CONTRACT.md 的契约版本 {match.group(1)} 与配置 {wanted} 不一致",
            )
        )


def _apply_waivers(manifest: dict, report: Report, entries: list[dict]) -> None:
    waivers = manifest.get("waivers")
    if not isinstance(waivers, list):
        if waivers is not None:
            report.results.append(CheckResult("K010", "error", "waivers 必须是数组"))
        return
    known_ids = {str(entry.get("id")) for entry in entries}
    active: list[dict] = []
    today = date.today()
    for index, waiver in enumerate(waivers):
        label = f"waivers[{index}]"
        if not isinstance(waiver, dict):
            report.results.append(CheckResult("K010", "error", f"{label} 必须是对象"))
            continue
        rule = str(waiver.get("rule", ""))
        reason = str(waiver.get("reason", "")).strip()
        expires = str(waiver.get("expires", "")).strip()
        target = waiver.get("entry") or waiver.get("path")
        valid = True
        if rule not in KNOWN_RULES:
            report.results.append(CheckResult("K010", "error", f"{label} 的 rule 未知: {rule}"))
            valid = False
        if rule == "K009":
            report.results.append(
                CheckResult("K009", "error", "K009（生成物/敏感文件入库）不可豁免")
            )
            valid = False
        if not isinstance(target, str) or not target or target == "*":
            report.results.append(
                CheckResult(
                    "K010",
                    "error",
                    f"{label} 禁止用 * 通配符豁免；必须指定 entry 或 path",
                )
            )
            valid = False
        else:
            matches_entry = target in known_ids or any(
                entry_matches(entry, target)
                or (
                    isinstance(entry.get("path"), str)
                    and glob_match(entry["path"], target)
                )
                for entry in entries
            )
            if not matches_entry:
                report.results.append(
                    CheckResult(
                        "K010",
                        "error",
                        f"{label} 的 entry/path 不匹配任何 MANIFEST 条目: {target}",
                    )
                )
                valid = False
        if not reason:
            report.results.append(CheckResult("K010", "error", f"{label} 缺少 reason"))
            valid = False
        try:
            expiry = parse_iso_date(expires)
        except KbError:
            report.results.append(
                CheckResult("K010", "error", f"{label} 的 expires 必须是 YYYY-MM-DD")
            )
            valid = False
            expiry = today
        if expiry < today:
            report.results.append(
                CheckResult(
                    "K010",
                    "error",
                    f"{label} 已过期（{expires}）；要么修复问题，要么改成新的到期日并说明原因",
                )
            )
            valid = False
        elif (expiry - today).days > 90:
            report.results.append(
                CheckResult(
                    "K010",
                    "error",
                    f"{label} 的到期日超过 90 天上限（{expires}）；豁免必须定期复核",
                )
            )
            valid = False
        if valid:
            active.append(waiver)

    kept: list[CheckResult] = []
    for result in report.results:
        matched = next((waiver for waiver in active if _waiver_matches(waiver, result)), None)
        if matched is not None:
            report.waived.append(
                {
                    "rule": result.rule,
                    "message": result.message,
                    "path": result.path,
                    "entry": result.entry,
                    "expires": matched.get("expires"),
                    "reason": matched.get("reason"),
                }
            )
            continue
        kept.append(result)
    report.results = kept


# ---------------------------------------------------------------------------
# Mutating helpers used by the CLI
# ---------------------------------------------------------------------------


def review_entries(
    cfg: Config, *, entry_ids: list[str] | None = None, reviewed_on: str | None = None
) -> list[str]:
    """Record a review (date + content fingerprint) for exact-path entries."""
    manifest = load_manifest(cfg)
    entries = _entries(manifest)
    known = {str(entry.get("id")) for entry in entries}
    if entry_ids:
        missing = [entry_id for entry_id in entry_ids if entry_id not in known]
        if missing:
            raise KbError("MANIFEST 里没有这些条目: " + ", ".join(missing))
    reviewed_day = reviewed_on or today_iso()
    parse_iso_date(reviewed_day)
    updated: list[str] = []
    for entry in entries:
        if not isinstance(entry.get("path"), str):
            continue
        entry_id = str(entry.get("id"))
        if entry_ids and entry_id not in entry_ids:
            continue
        if entry.get("status") in ("historical", "deprecated"):
            continue
        fingerprint = file_fingerprint(cfg, entry["path"])
        if fingerprint is None:
            raise KbError(f"条目 {entry_id} 的 path 不存在: {entry['path']}")
        entry["reviewed"] = reviewed_day
        entry["reviewed_sha256"] = fingerprint
        entry.setdefault("review_interval_days", 90)
        updated.append(entry_id)
    manifest["updated"] = reviewed_day
    atomic_write_text(
        manifest_path(cfg),
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
    )
    return updated


def add_entry(cfg: Config, entry: dict) -> dict:
    """Append a new entry to MANIFEST.json after minimal validation."""
    manifest = load_manifest(cfg)
    entries = _entries(manifest)
    if any(item.get("id") == entry.get("id") for item in entries):
        raise KbError(f"条目 id 已存在: {entry.get('id')}")
    entries.append(entry)
    manifest["entries"] = entries
    atomic_write_text(
        manifest_path(cfg),
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
    )
    return entry


__all__ = [
    "CheckResult",
    "Report",
    "KNOWN_RULES",
    "load_manifest",
    "save_manifest",
    "manifest_path",
    "run_checks",
    "review_entries",
    "add_entry",
    "entry_matches",
]
