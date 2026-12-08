"""Configuration model for the local knowledge base.

Everything is loaded from ``kb/config.json``; the dataclasses below validate the
file early so that a typo produces one clear error instead of a confusing
failure deep inside the indexer.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from . import CHUNKER_VERSION, KbError, SCHEMA_VERSION, TOKENIZER_VERSION
from .util import matches_any

_KINDS = ("doc", "knowledge", "code", "test", "config")


def find_root(explicit: str | Path | None = None) -> Path:
    """Locate the repository root (the directory containing ``kb/config.json``).

    *explicit* wins; otherwise the current directory and its parents are
    searched, and the package location is used as a last resort.  This lets
    ``py -3 -m kb`` work from a subdirectory without extra flags.
    """
    if explicit is not None:
        root = Path(explicit).expanduser().resolve()
        if not (root / "kb" / "config.json").is_file():
            raise KbError(f"{root} 不是知识库根目录：找不到 kb/config.json")
        return root
    cwd = Path.cwd().resolve()
    for candidate in (cwd, *cwd.parents):
        if (candidate / "kb" / "config.json").is_file():
            return candidate
    package_root = Path(__file__).resolve().parent.parent
    if (package_root / "kb" / "config.json").is_file():
        return package_root
    raise KbError("找不到知识库根目录：请在仓库根目录运行，或使用 --root 指定")


@dataclass(frozen=True)
class SourceConfig:
    id: str
    kind: str
    include: tuple[str, ...]
    exclude: tuple[str, ...]
    weight: float

    def matches(self, rel_path: str) -> bool:
        if not matches_any(rel_path, self.include):
            return False
        return not matches_any(rel_path, self.exclude)


@dataclass(frozen=True)
class ChunkConfig:
    md_max_chars: int
    md_overlap_chars: int
    txt_max_chars: int
    txt_overlap_chars: int
    code_max_chars: int


@dataclass(frozen=True)
class SearchConfig:
    default_top_k: int
    max_per_file: int
    title_boost: float
    path_boost: float
    coverage_boost: float
    k1: float
    b: float


@dataclass(frozen=True)
class ContractConfig:
    version: str
    required_globs: tuple[str, ...]
    forbidden_tracked: tuple[str, ...]
    forbidden_allow: tuple[str, ...]
    knowledge_required_sections: tuple[str, ...]
    knowledge_forbidden_markers: tuple[str, ...]
    review_grace_days: int
    link_check: bool


@dataclass(frozen=True)
class BudgetConfig:
    top_k: int
    max_tokens: int


@dataclass(frozen=True)
class AgentConfig:
    """Paths and budgets for the token-efficient agent workflow."""

    brief_path: str
    map_path: str
    playbooks_path: str
    core_docs: tuple[str, ...]
    budgets: dict[str, BudgetConfig]


@dataclass(frozen=True)
class EvalConfig:
    queries_path: str
    min_hit_at_1: float
    min_hit_at_3: float


@dataclass(frozen=True)
class Config:
    schema_version: int
    root: Path
    path: Path
    index_path: Path
    max_file_bytes: int
    sources: tuple[SourceConfig, ...]
    exclude: tuple[str, ...]
    chunking: ChunkConfig
    search: SearchConfig
    contract: ContractConfig
    eval: EvalConfig
    agent: AgentConfig
    human_owner: str
    roles: dict[str, str]

    # -- derived helpers -------------------------------------------------
    @property
    def owner_ids(self) -> tuple[str, ...]:
        return (self.human_owner, *self.roles)

    def source_for(self, rel_path: str) -> SourceConfig | None:
        for source in self.sources:
            if source.matches(rel_path):
                return source
        return None

    def settings_sig(self) -> str:
        """Fingerprint of everything that changes chunk boundaries or scoring."""
        payload = {
            "schema": SCHEMA_VERSION,
            "chunker": CHUNKER_VERSION,
            "tokenizer": TOKENIZER_VERSION,
            "exclude": list(self.exclude),
            "sources": [
                [s.id, s.kind, list(s.include), list(s.exclude), s.weight] for s in self.sources
            ],
            "chunking": vars(self.chunking),
            "search": vars(self.search),
            "max_file_bytes": self.max_file_bytes,
        }
        blob = json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        return hashlib.sha256(blob).hexdigest()


def _as_str(value: Any, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise KbError(f"配置项 {where} 必须是非空字符串")
    return value


def _as_int(value: Any, where: str, minimum: int | None = None) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise KbError(f"配置项 {where} 必须是整数")
    if minimum is not None and value < minimum:
        raise KbError(f"配置项 {where} 必须 >= {minimum}")
    return value


def _as_float(value: Any, where: str, minimum: float | None = None) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise KbError(f"配置项 {where} 必须是数字")
    number = float(value)
    if minimum is not None and number < minimum:
        raise KbError(f"配置项 {where} 必须 >= {minimum}")
    return number


def _as_str_list(value: Any, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) and item for item in value):
        raise KbError(f"配置项 {where} 必须是字符串数组")
    return tuple(value)


def _as_dict(value: Any, where: str) -> dict[str, Any]:
    if not isinstance(value, dict):
        raise KbError(f"配置项 {where} 必须是对象")
    return value


def _parse_sources(raw: Any) -> tuple[SourceConfig, ...]:
    if not isinstance(raw, list) or not raw:
        raise KbError("配置项 sources 必须是非空数组")
    sources: list[SourceConfig] = []
    seen: set[str] = set()
    for index, item in enumerate(raw):
        where = f"sources[{index}]"
        data = _as_dict(item, where)
        source_id = _as_str(data.get("id"), f"{where}.id")
        if source_id in seen:
            raise KbError(f"sources id 重复: {source_id}")
        seen.add(source_id)
        kind = _as_str(data.get("kind"), f"{where}.kind")
        if kind not in _KINDS:
            raise KbError(f"{where}.kind 必须是 {', '.join(_KINDS)} 之一")
        include = _as_str_list(data.get("include"), f"{where}.include")
        exclude = _as_str_list(data.get("exclude", []), f"{where}.exclude")
        weight = _as_float(data.get("weight", 1.0), f"{where}.weight", 0.0)
        sources.append(SourceConfig(source_id, kind, include, exclude, weight))
    return tuple(sources)


def _parse_chunking(raw: Any) -> ChunkConfig:
    data = _as_dict(raw, "chunking")
    return ChunkConfig(
        md_max_chars=_as_int(data.get("md_max_chars", 1800), "chunking.md_max_chars", 200),
        md_overlap_chars=_as_int(data.get("md_overlap_chars", 200), "chunking.md_overlap_chars", 0),
        txt_max_chars=_as_int(data.get("txt_max_chars", 1800), "chunking.txt_max_chars", 200),
        txt_overlap_chars=_as_int(data.get("txt_overlap_chars", 200), "chunking.txt_overlap_chars", 0),
        code_max_chars=_as_int(data.get("code_max_chars", 1600), "chunking.code_max_chars", 200),
    )


def _parse_search(raw: Any) -> SearchConfig:
    data = _as_dict(raw, "search")
    return SearchConfig(
        default_top_k=_as_int(data.get("default_top_k", 8), "search.default_top_k", 1),
        max_per_file=_as_int(data.get("max_per_file", 3), "search.max_per_file", 1),
        title_boost=_as_float(data.get("title_boost", 2.2), "search.title_boost", 0.0),
        path_boost=_as_float(data.get("path_boost", 1.3), "search.path_boost", 0.0),
        coverage_boost=_as_float(data.get("coverage_boost", 0.2), "search.coverage_boost", 0.0),
        k1=_as_float(data.get("k1", 1.2), "search.k1", 0.0),
        b=_as_float(data.get("b", 0.75), "search.b", 0.0),
    )


def _parse_contract(raw: Any) -> ContractConfig:
    data = _as_dict(raw, "contract")
    return ContractConfig(
        version=_as_str(data.get("version"), "contract.version"),
        required_globs=_as_str_list(data.get("required_globs", []), "contract.required_globs"),
        forbidden_tracked=_as_str_list(data.get("forbidden_tracked", []), "contract.forbidden_tracked"),
        forbidden_allow=_as_str_list(data.get("forbidden_allow", []), "contract.forbidden_allow"),
        knowledge_required_sections=_as_str_list(
            data.get("knowledge_required_sections", ["证据"]),
            "contract.knowledge_required_sections",
        ),
        knowledge_forbidden_markers=_as_str_list(
            data.get("knowledge_forbidden_markers", ["TODO", "TBD", "待补", "占位", "FIXME"]),
            "contract.knowledge_forbidden_markers",
        ),
        review_grace_days=_as_int(data.get("review_grace_days", 0), "contract.review_grace_days", 0),
        link_check=bool(data.get("link_check", True)),
    )


def _parse_eval(raw: Any) -> EvalConfig:
    data = _as_dict(raw, "eval")
    return EvalConfig(
        queries_path=_as_str(data.get("queries_path", "kb/eval_queries.json"), "eval.queries_path"),
        min_hit_at_1=_as_float(data.get("min_hit_at_1", 0.5), "eval.min_hit_at_1", 0.0),
        min_hit_at_3=_as_float(data.get("min_hit_at_3", 0.85), "eval.min_hit_at_3", 0.0),
    )


_DEFAULT_CORE_DOCS = (
    "README.md",
    "HANDOVER.md",
    "PROJECT_PLAN_V2.md",
    "PROJECT_BLUEPRINT.md",
    "OPEN_SOURCE_BOTS.md",
    "botmain/README.txt",
    "game/README.txt",
    "botmain/src/gwbot/perception/README.txt",
    "botmain/src/gwbot/sim/README.txt",
    "botmain/src/gwbot/solver/README.txt",
    "botmain/src/gwbot/learning/README.txt",
    "botmain/src/gwbot/decision/README.txt",
)

_DEFAULT_BUDGETS = {
    "tiny": {"top_k": 3, "max_tokens": 600},
    "compact": {"top_k": 5, "max_tokens": 1200},
    "normal": {"top_k": 8, "max_tokens": 2400},
    "deep": {"top_k": 12, "max_tokens": 4800},
}


def _parse_agent(raw: Any) -> AgentConfig:
    data = _as_dict(raw, "agent")
    budgets_raw = _as_dict(data.get("budgets", _DEFAULT_BUDGETS), "agent.budgets")
    budgets: dict[str, BudgetConfig] = {}
    for name, payload in budgets_raw.items():
        where = f"agent.budgets.{name}"
        item = _as_dict(payload, where)
        budgets[str(name)] = BudgetConfig(
            top_k=_as_int(item.get("top_k", 5), f"{where}.top_k", 1),
            max_tokens=_as_int(item.get("max_tokens", 1200), f"{where}.max_tokens", 100),
        )
    if not budgets:
        raise KbError("agent.budgets 不能为空")
    return AgentConfig(
        brief_path=_as_str(data.get("brief_path", "knowledge/brief.md"), "agent.brief_path"),
        map_path=_as_str(data.get("map_path", "knowledge/code-map.md"), "agent.map_path"),
        playbooks_path=_as_str(
            data.get("playbooks_path", "kb/playbooks.json"), "agent.playbooks_path"
        ),
        core_docs=_as_str_list(
            data.get("core_docs", list(_DEFAULT_CORE_DOCS)), "agent.core_docs"
        ),
        budgets=budgets,
    )


def _parse_owners(raw: Any) -> tuple[str, dict[str, str]]:
    data = _as_dict(raw, "owners")
    human = _as_str(data.get("human_owner"), "owners.human_owner")
    roles_raw = _as_dict(data.get("roles"), "owners.roles")
    if not roles_raw:
        raise KbError("owners.roles 不能为空")
    roles: dict[str, str] = {}
    for role_id, label in roles_raw.items():
        roles[_as_str(role_id, "owners.roles 的键")] = _as_str(label, f"owners.roles.{role_id}")
    return human, roles


def load_config(root: str | Path | None = None, config_path: str | Path | None = None) -> Config:
    """Load and validate ``kb/config.json``."""
    repo_root = find_root(root)
    path = Path(config_path).expanduser() if config_path else repo_root / "kb" / "config.json"
    path = path.resolve() if path.is_absolute() else (repo_root / path).resolve()
    if not path.is_file():
        raise KbError(f"找不到配置文件: {path}")
    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise KbError(f"配置文件不是合法 JSON: {path}: {exc}") from exc
    data = _as_dict(raw, "根节点")
    schema_version = _as_int(data.get("schema_version", 1), "schema_version", 1)
    if schema_version != SCHEMA_VERSION:
        raise KbError(
            f"配置 schema_version={schema_version}，当前 kb 需要 {SCHEMA_VERSION}；"
            "请同步 kb/ 与 kb/config.json"
        )
    index_raw = _as_str(data.get("index_path", ".kb/index.sqlite3"), "index_path")
    index_path = Path(index_raw)
    if not index_path.is_absolute():
        index_path = repo_root / index_path
    human, roles = _parse_owners(data.get("owners"))
    config = Config(
        schema_version=schema_version,
        root=repo_root,
        path=path,
        index_path=index_path.resolve(),
        max_file_bytes=_as_int(data.get("max_file_bytes", 2 * 1024 * 1024), "max_file_bytes", 1024),
        sources=_parse_sources(data.get("sources")),
        exclude=_as_str_list(data.get("exclude", []), "exclude"),
        chunking=_parse_chunking(data.get("chunking", {})),
        search=_parse_search(data.get("search", {})),
        contract=_parse_contract(data.get("contract", {})),
        eval=_parse_eval(data.get("eval", {})),
        agent=_parse_agent(data.get("agent", {})),
        human_owner=human,
        roles=roles,
    )
    _check_overlaps(config)
    return config


def _check_overlaps(config: Config) -> None:
    """Warn-free sanity check: an exact doc must not be captured twice."""
    sample_paths = [
        prompt for source in config.sources for prompt in source.include if "*" not in prompt
    ]
    for rel_path in sample_paths:
        owners = [source.id for source in config.sources if source.matches(rel_path)]
        if len(owners) > 1:
            raise KbError(f"文件 {rel_path} 同时属于多个 sources: {', '.join(owners)}")
