"""CLI and MCP integration tests (run the real processes)."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

from kb.tests.support import Fixture
from kb.config import load_config
from kb.store import build

REPO_ROOT = Path(__file__).resolve().parents[2]


def _run_cli(root: Path, *args: str) -> subprocess.CompletedProcess:
    command = [sys.executable, "-m", "kb", "--root", str(root), *args]
    return subprocess.run(
        command,
        cwd=str(REPO_ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=180,
    )


class CliTest(unittest.TestCase):
    def test_update_stats_search_and_check(self) -> None:
        with Fixture() as fx:
            update = _run_cli(fx.root, "update", "--json")
            self.assertEqual(update.returncode, 0, update.stderr)
            self.assertEqual(json.loads(update.stdout)["chunks"] > 0, True)

            stats = _run_cli(fx.root, "stats", "--json")
            self.assertEqual(stats.returncode, 0, stats.stderr)
            self.assertTrue(json.loads(stats.stdout)["fresh"])

            search = _run_cli(fx.root, "search", "世界 x", "--format", "json", "-k", "3")
            self.assertEqual(search.returncode, 0, search.stderr)
            payload = json.loads(search.stdout)
            self.assertEqual(payload["hits"][0]["path"], "docs/guide.md")

            context = _run_cli(fx.root, "search", "世界 x", "--format", "context")
            self.assertEqual(context.returncode, 0, context.stderr)
            self.assertIn("docs/guide.md:", context.stdout)

            check = _run_cli(fx.root, "check", "--json")
            self.assertEqual(check.returncode, 0, check.stderr)
            self.assertTrue(json.loads(check.stdout)["ok"])

    def test_eval_and_export(self) -> None:
        with Fixture() as fx:
            evaluation = _run_cli(fx.root, "eval", "--json")
            self.assertEqual(evaluation.returncode, 0, evaluation.stderr)
            self.assertTrue(json.loads(evaluation.stdout)["passed"])

            export = _run_cli(fx.root, "export", "--out", ".kb/chunks.jsonl")
            self.assertEqual(export.returncode, 0, export.stderr)
            exported = fx.root / ".kb" / "chunks.jsonl"
            self.assertTrue(exported.is_file())
            lines = [line for line in exported.read_text(encoding="utf-8").splitlines() if line]
            self.assertGreater(len(lines), 0)
            self.assertIn("docs/guide.md", lines[0])
            self.assertEqual(_run_cli(fx.root, "rules").returncode, 0)

    def test_stale_index_makes_check_fail(self) -> None:
        with Fixture() as fx:
            guide = fx.root / "docs" / "guide.md"
            guide.write_text(guide.read_text(encoding="utf-8") + "\n新行。\n", encoding="utf-8")
            check = _run_cli(fx.root, "check", "--json")
            self.assertEqual(check.returncode, 1)
            payload = json.loads(check.stdout)
            self.assertFalse(payload["ok"])
            self.assertTrue(any(item["rule"] == "K008" for item in payload["results"]))

    def test_bad_root_exits_2(self) -> None:
        with Fixture() as fx:
            bogus = fx.root / "nope"
            bogus.mkdir()
            result = _run_cli(bogus, "stats")
            self.assertEqual(result.returncode, 2)
            self.assertIn("错误", result.stderr)


    def test_export_without_index_does_not_create_file(self) -> None:
        with Fixture() as fx:
            fx.cfg.index_path.unlink()
            result = _run_cli(fx.root, "export", "--out", ".kb/chunks.jsonl")
            self.assertEqual(result.returncode, 2)
            self.assertFalse((fx.root / ".kb" / "chunks.jsonl").exists())


class McpTest(unittest.TestCase):
    def _write_agent_files(self, fx: Fixture) -> None:
        root = fx.root
        (root / "knowledge" / "brief.md").write_text(
            "# 项目速览（测试）\n\n> 状态：canonical\n\n## 一句话\n测试。（来源：`docs/guide.md`）\n\n## 证据\n- `docs/guide.md`\n",
            encoding="utf-8",
        )
        (root / "knowledge" / "code-map.md").write_text(
            "# 代码地图（测试）\n\n> 状态：canonical\n\n## 模块\n- `src/mod.py`：测试模块。（来源：`src/mod.py`）\n\n## 证据\n- `src/mod.py`\n",
            encoding="utf-8",
        )
        (root / "kb" / "playbooks.json").write_text(
            json.dumps(
                {
                    "version": 1,
                    "playbooks": [
                        {
                            "id": "generic",
                            "title": "通用流程",
                            "keywords": [],
                            "checklist": ["先 brief"],
                            "docs": ["docs/guide.md"],
                            "verify": ["py -3 -m kb check"],
                        }
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )
        from kb.contract import review_entries

        manifest = fx.manifest()
        manifest["entries"].extend(
            [
                {
                    "id": "brief",
                    "path": "knowledge/brief.md",
                    "title": "测试速览",
                    "summary": "MCP brief 测试",
                    "owner": "technical_writer",
                    "kind": "knowledge",
                    "status": "reference",
                    "tags": [],
                    "review_interval_days": 90,
                },
                {
                    "id": "code-map",
                    "path": "knowledge/code-map.md",
                    "title": "测试地图",
                    "summary": "MCP map 测试",
                    "owner": "technical_writer",
                    "kind": "knowledge",
                    "status": "reference",
                    "tags": [],
                    "review_interval_days": 90,
                },
                {
                    "id": "playbooks",
                    "path": "kb/playbooks.json",
                    "title": "测试剧本",
                    "summary": "MCP plan 测试",
                    "owner": "technical_writer",
                    "kind": "config",
                    "status": "reference",
                    "tags": [],
                    "review_interval_days": 90,
                },
            ]
        )
        fx.write_manifest(manifest)
        review_entries(fx.cfg, entry_ids=["brief", "code-map", "playbooks"])
        build(fx.cfg, force=True)

    def test_stdio_handshake_and_tools(self) -> None:
        with Fixture() as fx:
            self._write_agent_files(fx)
            messages = [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "initialize",
                    "params": {
                        "protocolVersion": "2024-11-05",
                        "capabilities": {},
                        "clientInfo": {"name": "kb-test", "version": "0"},
                    },
                },
                {"jsonrpc": "2.0", "method": "notifications/initialized"},
                {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "tools/call",
                    "params": {"name": "kb_search", "arguments": {"query": "世界 x", "top_k": 3}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 4,
                    "method": "tools/call",
                    "params": {"name": "kb_status", "arguments": {}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 5,
                    "method": "tools/call",
                    "params": {"name": "kb_check", "arguments": {}},
                },
                {"jsonrpc": "2.0", "id": 6, "method": "ping", "params": {}},
                {"jsonrpc": "2.0", "id": 7, "method": "resources/list", "params": {}},
                {
                    "jsonrpc": "2.0",
                    "id": 8,
                    "method": "tools/call",
                    "params": {"name": "kb_brief", "arguments": {}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "tools/call",
                    "params": {"name": "kb_plan", "arguments": {"task": "改 Guide"}},
                },
            ]
            stdin_text = "\n".join(json.dumps(message, ensure_ascii=False) for message in messages) + "\n"
            process = subprocess.run(
                [sys.executable, "-m", "kb", "--root", str(fx.root), "serve"],
                cwd=str(REPO_ROOT),
                input=stdin_text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
            )
            self.assertEqual(process.returncode, 0, process.stderr)
            responses = [
                json.loads(line) for line in process.stdout.splitlines() if line.strip()
            ]
            by_id = {response.get("id"): response for response in responses}
            self.assertEqual(len(responses), 9)  # notification gets no response

            self.assertEqual(by_id[1]["result"]["protocolVersion"], "2024-11-05")
            tool_names = {tool["name"] for tool in by_id[2]["result"]["tools"]}
            self.assertEqual(
                tool_names,
                {
                    "kb_brief",
                    "kb_plan",
                    "kb_map",
                    "kb_search",
                    "kb_open",
                    "kb_status",
                    "kb_check",
                },
            )

            search_result = by_id[3]["result"]
            self.assertFalse(search_result["isError"])
            self.assertIn("docs/guide.md", search_result["content"][0]["text"])

            status_text = by_id[4]["result"]["content"][0]["text"]
            self.assertIn("fresh: True", status_text)

            check_text = by_id[5]["result"]["content"][0]["text"]
            self.assertIn("ok: True", check_text)

            self.assertEqual(by_id[6]["result"], {})
            self.assertEqual(by_id[7]["error"]["code"], -32601)

            brief_text = by_id[8]["result"]["content"][0]["text"]
            self.assertFalse(by_id[8]["result"]["isError"])
            self.assertIn("项目速览", brief_text)
            plan_text = by_id[9]["result"]["content"][0]["text"]
            self.assertFalse(by_id[9]["result"]["isError"])
            self.assertIn("通用流程", plan_text)

    def test_tool_error_is_reported_not_crashing(self) -> None:
        with Fixture() as fx:
            message = {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "kb_open", "arguments": {"path": "nope/missing.md"}},
            }
            process = subprocess.run(
                [sys.executable, "-m", "kb", "--root", str(fx.root), "serve"],
                cwd=str(REPO_ROOT),
                input=json.dumps(message) + "\n",
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
            )
            self.assertEqual(process.returncode, 0, process.stderr)
            response = json.loads(process.stdout.strip())
            self.assertTrue(response["result"]["isError"])
            self.assertIn("不在知识库索引里", response["result"]["content"][0]["text"])


    def test_invalid_arguments_and_id_bearing_notification(self) -> None:
        with Fixture() as fx:
            messages = [
                {
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "tools/call",
                    "params": {"name": "kb_search", "arguments": {"query": "世界", "top_k": "abc"}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 2,
                    "method": "tools/call",
                    "params": {"name": "kb_search", "arguments": {"query": "世界", "top_k": None}},
                },
                {
                    "jsonrpc": "2.0",
                    "id": 3,
                    "method": "notifications/initialized",
                    "params": {},
                },
            ]
            stdin_text = "\n".join(json.dumps(message, ensure_ascii=False) for message in messages) + "\n"
            process = subprocess.run(
                [sys.executable, "-m", "kb", "--root", str(fx.root), "serve"],
                cwd=str(REPO_ROOT),
                input=stdin_text,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=180,
            )
            self.assertEqual(process.returncode, 0, process.stderr)
            responses = {
                response.get("id"): response
                for response in (
                    json.loads(line) for line in process.stdout.splitlines() if line.strip()
                )
            }
            self.assertEqual(set(responses), {1, 2, 3})
            self.assertTrue(responses[1]["result"]["isError"])
            self.assertIn("必须是整数", responses[1]["result"]["content"][0]["text"])
            self.assertTrue(responses[2]["result"]["isError"])
            self.assertIsNone(responses[3]["result"])


if __name__ == "__main__":
    unittest.main()
