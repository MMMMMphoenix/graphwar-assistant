"""Tests for the agent-oriented surfaces: tokens, brief/map/plan/savings."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

from kb.agent import brief, load_playbooks, match_playbooks, plan_for_task, repo_map, savings
from kb.search import format_context, search
from kb.tests.support import Fixture
from kb.tokens import estimate_tokens, truncate_to_tokens

REPO_ROOT = Path(__file__).resolve().parents[2]

BRIEF_MD = """# 项目速览（测试）

> 状态：canonical · 负责人：technical_writer · 最近复核：2026-12-08

## 一句话
这是一个测试用的项目速览。（来源：`docs/guide.md`）

## Agent 工作流
1. `kb brief`
2. `kb search --budget compact`

## 证据
- `docs/guide.md`
"""

MAP_MD = """# 代码地图（测试）

> 状态：canonical · 负责人：technical_writer · 最近复核：2026-12-08

## 模块
- `src/mod.py`：假求解器源码，入口 `solve_shots`。（来源：`src/mod.py`）

## 证据
- `src/mod.py`
"""

PLAYBOOKS = {
    "version": 1,
    "playbooks": [
        {
            "id": "generic",
            "title": "通用流程",
            "keywords": [],
            "checklist": ["先 brief 再检索"],
            "docs": ["docs/guide.md"],
            "verify": ["py -3 -m kb check"],
        },
        {
            "id": "solver",
            "title": "改求解器 / GA",
            "keywords": ["求解器", "ga", "solve_shots", "候选"],
            "checklist": ["跑求解器测试", "更新 solver README"],
            "docs": ["src/mod.py"],
            "verify": ["py -3 -m pytest tests/test_solver.py -q"],
        },
    ],
}


def _write_agent_files(fx: Fixture) -> None:
    (fx.root / "knowledge" / "brief.md").write_text(BRIEF_MD, encoding="utf-8")
    (fx.root / "knowledge" / "code-map.md").write_text(MAP_MD, encoding="utf-8")
    (fx.root / "kb" / "playbooks.json").write_text(
        json.dumps(PLAYBOOKS, ensure_ascii=False, indent=2), encoding="utf-8"
    )
    fx.rebuild()


def _run_cli(root: Path, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "kb", "--root", str(root), *args],
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )


class TokenTest(unittest.TestCase):
    def test_estimate_is_positive_and_monotonic(self) -> None:
        self.assertGreater(estimate_tokens("中文测试"), 0)
        self.assertGreater(estimate_tokens("中文测试" * 10), estimate_tokens("中文测试"))
        self.assertEqual(estimate_tokens(""), 0)

    def test_truncate_respects_budget(self) -> None:
        text = "很长的中文内容。" * 200
        truncated = truncate_to_tokens(text, 100)
        self.assertLessEqual(estimate_tokens(truncated), 100)
        self.assertIn("已截断", truncated)

    def test_context_pack_token_budget(self) -> None:
        with Fixture() as fx:
            hits = search(fx.cfg, "世界 x 语义", top_k=5).hits
            packed = format_context(hits, max_tokens=120)
            self.assertLessEqual(estimate_tokens(packed), 120)


class AgentFilesTest(unittest.TestCase):
    def test_brief_and_map(self) -> None:
        with Fixture() as fx:
            _write_agent_files(fx)
            text, tokens = brief(fx.cfg)
            self.assertIn("项目速览", text)
            self.assertGreater(tokens, 0)
            shortened, short_tokens = brief(fx.cfg, max_tokens=20)
            self.assertLessEqual(short_tokens, 20)
            map_text, _ = repo_map(fx.cfg)
            self.assertIn("代码地图", map_text)

    def test_playbooks_and_plan(self) -> None:
        with Fixture() as fx:
            _write_agent_files(fx)
            playbooks = load_playbooks(fx.cfg)
            self.assertEqual(len(playbooks), 2)
            matches = match_playbooks(fx.cfg, "改求解器 GA 的候选生成")
            self.assertEqual(matches[0][1].id, "solver")
            self.assertEqual(match_playbooks(fx.cfg, "随便改点什么")[0][1].id, "generic")
            plan, tokens = plan_for_task(fx.cfg, "改求解器 GA 的候选生成", "compact")
            self.assertIn("改求解器 / GA", plan)
            self.assertIn("pytest", plan)
            self.assertLessEqual(tokens, 1200)

    def test_savings_reports_ratio(self) -> None:
        with Fixture() as fx:
            _write_agent_files(fx)
            info = savings(fx.cfg)
            self.assertGreater(info["brief_tokens"], 0)
            self.assertGreater(info["compact_pack_tokens"], 0)
            self.assertGreaterEqual(info["ratio"], 0.0)


class AgentCliTest(unittest.TestCase):
    def test_cli_brief_map_plan_savings(self) -> None:
        with Fixture() as fx:
            _write_agent_files(fx)
            brief_result = _run_cli(fx.root, "brief")
            self.assertEqual(brief_result.returncode, 0, brief_result.stderr)
            self.assertIn("项目速览", brief_result.stdout)
            self.assertLessEqual(estimate_tokens(brief_result.stdout), 200)

            map_result = _run_cli(fx.root, "map", "--max-tokens", "40")
            self.assertEqual(map_result.returncode, 0, map_result.stderr)
            self.assertIn("代码地图", map_result.stdout)

            plan_result = _run_cli(fx.root, "plan", "改求解器 GA", "--budget", "tiny")
            self.assertEqual(plan_result.returncode, 0, plan_result.stderr)
            self.assertIn("改求解器 / GA", plan_result.stdout)

            savings_result = _run_cli(fx.root, "savings", "--json")
            self.assertEqual(savings_result.returncode, 0, savings_result.stderr)
            payload = json.loads(savings_result.stdout)
            self.assertIn("brief_tokens", payload)

    def test_search_budget_limits_context(self) -> None:
        with Fixture() as fx:
            result = _run_cli(
                fx.root, "search", "世界 x", "--format", "context", "--budget", "tiny"
            )
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertLessEqual(estimate_tokens(result.stdout), 700)


if __name__ == "__main__":
    unittest.main()
