"""Token-efficient context surfaces tailored for coding agents.

An agent working on this repository should not read ``HANDOVER.md`` (≈85k
characters), ``PROJECT_PLAN_V2.md`` (≈73k) and the blueprint in full before it
starts: that alone overflows a typical context window.  Instead it should load:

1. :func:`brief` – a curated one-screen project brief (about 1–1.5k tokens);
2. :func:`repo_map` – a compact module/entry-point map;
3. :func:`plan_for_task` – a task playbook with the exact documents to update,
   commands to run and the minimal evidence snippets;
4. budgeted :func:`~kb.search.search` calls – tiny context packs with citations.

Everything here is read-only and independent of the index except the optional
evidence snippets appended by :func:`plan_for_task`.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path

from . import KbError
from .config import Config
from .search import format_context, search
from .tokens import estimate_tokens, truncate_to_tokens
from .util import read_text_file


def _read_required(cfg: Config, rel_path: str) -> str:
    path = cfg.root / rel_path
    if not path.is_file():
        raise KbError(f"缺少 agent 上下文文件: {rel_path}（检查 kb/config.json 的 agent 配置）")
    try:
        return read_text_file(path, cfg.max_file_bytes)
    except KbError as exc:
        raise KbError(str(exc)) from exc


def brief(cfg: Config, max_tokens: int | None = None) -> tuple[str, int]:
    """Return the curated project brief and its estimated token count."""
    text = _read_required(cfg, cfg.agent.brief_path).strip()
    if max_tokens is not None:
        text = truncate_to_tokens(text, max_tokens)
    return text, estimate_tokens(text)


def repo_map(cfg: Config, max_tokens: int | None = None) -> tuple[str, int]:
    """Return the curated module map and its estimated token count."""
    text = _read_required(cfg, cfg.agent.map_path).strip()
    if max_tokens is not None:
        text = truncate_to_tokens(text, max_tokens)
    return text, estimate_tokens(text)


@dataclass(frozen=True)
class Playbook:
    id: str
    title: str
    keywords: tuple[str, ...]
    checklist: tuple[str, ...]
    docs: tuple[str, ...]
    verify: tuple[str, ...]


def _string_list(value: object, where: str) -> tuple[str, ...]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise KbError(f"{where} 必须是字符串数组")
    return tuple(value)


def load_playbooks(cfg: Config) -> list[Playbook]:
    path = cfg.root / cfg.agent.playbooks_path
    if not path.is_file():
        raise KbError(f"缺少任务剧本文件: {cfg.agent.playbooks_path}")
    try:
        data = json.loads(path.read_text(encoding="utf-8-sig"))
    except json.JSONDecodeError as exc:
        raise KbError(f"任务剧本不是合法 JSON: {path}: {exc}") from exc
    items = data.get("playbooks") if isinstance(data, dict) else data
    if not isinstance(items, list) or not items:
        raise KbError("任务剧本必须包含非空 playbooks 数组")
    playbooks: list[Playbook] = []
    for index, item in enumerate(items):
        where = f"playbooks[{index}]"
        if not isinstance(item, dict):
            raise KbError(f"{where} 必须是对象")
        playbooks.append(
            Playbook(
                id=str(item.get("id", f"playbook-{index}")),
                title=str(item.get("title", "")),
                keywords=_string_list(item.get("keywords", []), f"{where}.keywords"),
                checklist=_string_list(item.get("checklist", []), f"{where}.checklist"),
                docs=_string_list(item.get("docs", []), f"{where}.docs"),
                verify=_string_list(item.get("verify", []), f"{where}.verify"),
            )
        )
    return playbooks


def match_playbooks(
    cfg: Config, task: str, limit: int = 2
) -> list[tuple[float, Playbook]]:
    """Rank task playbooks by keyword overlap with the agent's task text."""
    lowered = task.lower()
    scored: list[tuple[float, Playbook]] = []
    for playbook in load_playbooks(cfg):
        score = 0.0
        for keyword in playbook.keywords:
            keyword_lower = keyword.lower()
            if keyword_lower and keyword_lower in lowered:
                score += len(keyword_lower)
        if score > 0:
            scored.append((score, playbook))
    scored.sort(key=lambda item: (-item[0], item[1].id))
    if not scored:
        for playbook in load_playbooks(cfg):
            if playbook.id == "generic":
                return [(0.0, playbook)]
    return scored[:limit]


def _fallback_playbook(cfg: Config) -> Playbook:
    for playbook in load_playbooks(cfg):
        if playbook.id == "generic":
            return playbook
    return Playbook(
        id="generic",
        title="通用开发流程",
        keywords=(),
        checklist=(
            "先用 kb brief / kb map 定位，再定向检索；不要整读 HANDOVER/企划书",
            "改代码同时更新对应模块 README；数字变化同步 README 与 HANDOVER",
            "运行相关 pytest；最后运行 kb update && kb check && kb review",
        ),
        docs=("README.md", "HANDOVER.md"),
        verify=("cd botmain && py -3 -m pytest -q", "py -3 -m kb check"),
    )


def _render_evidence(cfg: Config, task: str, budget_tokens: int) -> list[str]:
    result = search(cfg, task, top_k=3, max_per_file=1)
    if not result.hits:
        return ["（没有检索到直接证据，可换关键词或先运行 kb update）"]
    lines: list[str] = []
    used = 0
    for rank, hit in enumerate(result.hits, start=1):
        snippet = hit.snippet
        if len(snippet) > 220:
            snippet = snippet[:219].rstrip() + "…"
        block = f"[{rank}] {hit.citation}（{hit.heading}）\n    {snippet}"
        cost = estimate_tokens(block)
        if used + cost > budget_tokens:
            break
        lines.append(block)
        used += cost
    return lines


def plan_for_task(cfg: Config, task: str, budget: str = "compact") -> tuple[str, int]:
    """Return a compact task plan: playbook + must-update docs + evidence."""
    task = task.strip()
    if not task:
        raise KbError("kb plan 需要任务描述")
    budget_cfg = cfg.agent.budgets.get(budget) or cfg.agent.budgets["compact"]
    matches = match_playbooks(cfg, task)
    lines: list[str] = [f"# kb plan: {task}"]

    if matches:
        primary = matches[0][1]
        lines.append(f"## 任务类型：{primary.title}")
        for item in primary.checklist:
            lines.append(f"- {item}")
        if primary.docs:
            lines.append("## 必读/必更新文档")
            for doc in primary.docs:
                lines.append(f"- `{doc}`")
        if primary.verify:
            lines.append("## 验证命令")
            for command in primary.verify:
                lines.append(f"- `{command}`")
        if len(matches) > 1:
            lines.append(
                "## 备选任务类型\n- " + matches[1][1].title
            )
    else:
        fallback = _fallback_playbook(cfg)
        lines.append(f"## 任务类型：{fallback.title}（未精确匹配，给出通用流程）")
        for item in fallback.checklist:
            lines.append(f"- {item}")
        lines.append("## 必读/必更新文档")
        for doc in fallback.docs:
            lines.append(f"- `{doc}`")

    evidence_budget = max(200, min(budget_cfg.max_tokens // 2, 700))
    lines.append("## 相关证据（最小片段，引用 path:line）")
    lines.extend(_render_evidence(cfg, task, evidence_budget))
    lines.append(
        "## 下一步\n"
        "- 需要更多细节：`py -3 -m kb search \"问题\" --budget compact`；"
        "只在必要时 `py -3 -m kb open <path> --start N --end N`\n"
        "- 完成后：`py -3 -m kb update && py -3 -m kb check && py -3 -m kb review --id <受影响条目>`"
    )
    text = truncate_to_tokens("\n".join(lines), budget_cfg.max_tokens)
    return text, estimate_tokens(text)


def savings(cfg: Config) -> dict:
    """Estimate how much prompt budget the KB-first workflow saves.

    The baseline is the old "read the docs first" behaviour: README + HANDOVER +
    plan + blueprint + module READMEs.  The optimised path is brief + map + one
    compact retrieval pack.
    """
    baseline_tokens = 0
    baseline_files = 0
    missing: list[str] = []
    for rel_path in cfg.agent.core_docs:
        path = cfg.root / rel_path
        if not path.is_file():
            missing.append(rel_path)
            continue
        baseline_tokens += estimate_tokens(read_text_file(path, cfg.max_file_bytes))
        baseline_files += 1
    brief_text, brief_tokens = brief(cfg)
    map_text, map_tokens = repo_map(cfg)
    compact = cfg.agent.budgets.get("compact") or cfg.agent.budgets["normal"]
    recommended = brief_tokens + compact.max_tokens
    ratio = (baseline_tokens / recommended) if recommended else 0.0
    return {
        "baseline_files": baseline_files,
        "baseline_tokens": baseline_tokens,
        "brief_tokens": brief_tokens,
        "map_tokens": map_tokens,
        "compact_pack_tokens": compact.max_tokens,
        "recommended_tokens": recommended,
        "ratio": ratio,
        "missing": missing,
    }


__all__ = [
    "Playbook",
    "brief",
    "repo_map",
    "load_playbooks",
    "match_playbooks",
    "plan_for_task",
    "savings",
]
