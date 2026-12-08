"""Tests for the maintenance-contract checks and review workflow."""

from __future__ import annotations

import unittest
from datetime import date, timedelta
from unittest import mock

from kb.contract import add_entry, review_entries, run_checks
from kb.store import build
from kb.tests.support import Fixture


def _check(fx, *, strict: bool = False, git_tracked=None):
    tracked = [] if git_tracked is None else git_tracked
    with mock.patch("kb.contract._git_tracked", return_value=tracked):
        return run_checks(fx.cfg, strict=strict)


def _rules(report) -> list[str]:
    return [item.rule for item in report.results]


class HappyPathTest(unittest.TestCase):
    def test_fixture_passes_strict_check(self) -> None:
        with Fixture() as fx:
            report = _check(fx, strict=True)
            self.assertTrue(report.ok, report.to_dict())
            self.assertEqual(report.warnings, [])
            self.assertEqual(report.errors, [])

    def test_tracked_forbidden_file_fails(self) -> None:
        with Fixture() as fx:
            report = _check(fx, git_tracked=["botmain/debug/live.png"])
            self.assertIn("K009", _rules(report))
            self.assertFalse(report.ok)


class CoverageTest(unittest.TestCase):
    def test_unregistered_file_is_an_error(self) -> None:
        with Fixture() as fx:
            (fx.root / "docs" / "new.md").write_text("# 新文档\n\n内容。\n", encoding="utf-8")
            report = _check(fx)
            k002 = [item for item in report.results if item.rule == "K002"]
            self.assertTrue(any(item.path == "docs/new.md" for item in k002))
            self.assertFalse(report.ok)

    def test_required_doc_needs_exact_path_entry(self) -> None:
        with Fixture() as fx:
            fx.mutate_entry("guide", path="docs/guide.md", path_glob="docs/*.md")
            manifest = fx.manifest()
            for entry in manifest["entries"]:
                if entry["id"] == "guide":
                    entry.pop("path", None)
                    entry["path_glob"] = "docs/*.md"
            fx.write_manifest(manifest)
            report = _check(fx)
            self.assertFalse(report.ok)
            self.assertTrue(
                any(item.rule == "K002" and "逐文件登记" in item.message for item in report.results)
            )

    def test_code_area_without_entry_is_unowned(self) -> None:
        with Fixture() as fx:
            manifest = fx.manifest()
            manifest["entries"] = [entry for entry in manifest["entries"] if entry["id"] != "src"]
            fx.write_manifest(manifest)
            report = _check(fx)
            self.assertTrue(
                any(item.rule == "K002" and item.path == "src/mod.py" for item in report.results)
            )


class ReviewTest(unittest.TestCase):
    def test_changed_content_after_review_warns(self) -> None:
        with Fixture() as fx:
            guide = fx.root / "docs" / "guide.md"
            guide.write_text(guide.read_text(encoding="utf-8") + "\n新增一行。\n", encoding="utf-8")
            build(fx.cfg)
            report = _check(fx)
            self.assertTrue(any(item.rule == "K004" and item.entry == "guide" for item in report.results))
            self.assertTrue(report.ok)  # warning, not error
            strict_report = _check(fx, strict=True)
            self.assertFalse(strict_report.ok)

    def test_review_resolves_fingerprint_warning(self) -> None:
        with Fixture() as fx:
            guide = fx.root / "docs" / "guide.md"
            guide.write_text(guide.read_text(encoding="utf-8") + "\n新增一行。\n", encoding="utf-8")
            review_entries(fx.cfg, entry_ids=["guide"])
            build(fx.cfg)
            report = _check(fx)
            self.assertFalse(
                any(item.rule == "K004" and item.entry == "guide" for item in report.results)
            )

    def test_canonical_entry_without_review_is_error(self) -> None:
        with Fixture() as fx:
            fx.mutate_entry("guide", reviewed=None)
            manifest = fx.manifest()
            for entry in manifest["entries"]:
                if entry["id"] == "guide":
                    entry.pop("reviewed", None)
                    entry.pop("reviewed_sha256", None)
            fx.write_manifest(manifest)
            report = _check(fx)
            self.assertTrue(
                any(item.rule == "K004" and item.severity == "error" for item in report.results)
            )


class KnowledgeFormatTest(unittest.TestCase):
    def test_placeholder_marker_is_rejected(self) -> None:
        with Fixture() as fx:
            path = fx.root / "knowledge" / "glossary.md"
            path.write_text(path.read_text(encoding="utf-8") + "\nTODO 以后补。\n", encoding="utf-8")
            report = _check(fx)
            self.assertTrue(any(item.rule == "K006" for item in report.results))
            self.assertFalse(report.ok)

    def test_missing_evidence_section_is_rejected(self) -> None:
        with Fixture() as fx:
            path = fx.root / "knowledge" / "glossary.md"
            text = path.read_text(encoding="utf-8").replace("## 证据", "## 来源")
            path.write_text(text, encoding="utf-8")
            report = _check(fx)
            self.assertTrue(
                any(item.rule == "K006" and "证据" in item.message for item in report.results)
            )

    def test_unresolvable_citation_is_rejected(self) -> None:
        with Fixture() as fx:
            path = fx.root / "knowledge" / "glossary.md"
            path.write_text(
                path.read_text(encoding="utf-8") + "\n- 错误引用（来源：`nope/missing.md`）\n",
                encoding="utf-8",
            )
            report = _check(fx)
            self.assertTrue(
                any(item.rule == "K006" and "nope/missing.md" in item.message for item in report.results)
            )

    def test_broken_markdown_link_warns(self) -> None:
        with Fixture() as fx:
            path = fx.root / "docs" / "guide.md"
            path.write_text(
                path.read_text(encoding="utf-8") + "\n[坏链接](missing.md)\n", encoding="utf-8"
            )
            report = _check(fx)
            self.assertTrue(any(item.rule == "K007" for item in report.results))
            self.assertFalse(_check(fx, strict=True).ok)


class IndexFreshnessTest(unittest.TestCase):
    def test_stale_index_is_an_error(self) -> None:
        with Fixture() as fx:
            guide = fx.root / "docs" / "guide.md"
            guide.write_text(guide.read_text(encoding="utf-8") + "\n新内容。\n", encoding="utf-8")
            report = _check(fx)
            self.assertTrue(any(item.rule == "K008" for item in report.results))
            build(fx.cfg)
            self.assertTrue(_check(fx).ok)


class WaiverTest(unittest.TestCase):
    def _check_with_waiver(self, fx: Fixture, waiver: dict):
        manifest = fx.manifest()
        manifest["waivers"] = [waiver]
        fx.write_manifest(manifest)
        return _check(fx)

    def test_expired_waiver_is_error(self) -> None:
        with Fixture() as fx:
            report = self._check_with_waiver(
                fx,
                {
                    "rule": "K004",
                    "entry": "guide",
                    "reason": "测试",
                    "expires": "2000-01-01",
                },
            )
            self.assertTrue(any(item.rule == "K010" for item in report.results))

    def test_wildcard_waiver_is_rejected(self) -> None:
        with Fixture() as fx:
            report = self._check_with_waiver(
                fx,
                {
                    "rule": "K004",
                    "entry": "*",
                    "reason": "测试",
                    "expires": "2099-01-01",
                },
            )
            self.assertTrue(any(item.rule == "K010" for item in report.results))

    def test_k009_waiver_is_rejected(self) -> None:
        with Fixture() as fx:
            report = self._check_with_waiver(
                fx,
                {
                    "rule": "K009",
                    "entry": "guide",
                    "reason": "测试",
                    "expires": "2099-01-01",
                },
            )
            self.assertTrue(any(item.rule == "K009" for item in report.results))

    def test_waiver_longer_than_90_days_is_rejected(self) -> None:
        with Fixture() as fx:
            report = self._check_with_waiver(
                fx,
                {
                    "rule": "K004",
                    "entry": "guide",
                    "reason": "测试：超过 90 天",
                    "expires": "2099-01-01",
                },
            )
            self.assertTrue(
                any(item.rule == "K010" and "90" in item.message for item in report.results)
            )

    def test_valid_waiver_suppresses_overdue_warning(self) -> None:
        with Fixture() as fx:
            fx.mutate_entry(
                "guide", reviewed=(date.today() - timedelta(days=400)).isoformat()
            )
            report = self._check_with_waiver(
                fx,
                {
                    "rule": "K004",
                    "entry": "guide",
                    "reason": "测试：复核排期未到，先临时豁免",
                    "expires": (date.today() + timedelta(days=30)).isoformat(),
                },
            )
            self.assertFalse(
                any(item.rule == "K004" and item.entry == "guide" for item in report.results)
            )
            self.assertEqual(report.waived[0]["rule"], "K004")

    def test_fingerprint_drift_cannot_be_waived(self) -> None:
        with Fixture() as fx:
            guide = fx.root / "docs" / "guide.md"
            guide.write_text(guide.read_text(encoding="utf-8") + "\n未复核的改动。\n", encoding="utf-8")
            build(fx.cfg)
            report = self._check_with_waiver(
                fx,
                {
                    "rule": "K004",
                    "entry": "guide",
                    "reason": "测试：试图豁免内容漂移",
                    "expires": (date.today() + timedelta(days=30)).isoformat(),
                },
            )
            self.assertTrue(
                any(item.rule == "K004" and item.entry == "guide" for item in report.results)
            )


class VersionAndOwnerTest(unittest.TestCase):
    def test_contract_version_mismatch(self) -> None:
        with Fixture() as fx:
            manifest = fx.manifest()
            manifest["contract_version"] = "9.9"
            fx.write_manifest(manifest)
            report = _check(fx)
            self.assertTrue(any(item.rule == "K011" for item in report.results))

    def test_unknown_owner(self) -> None:
        with Fixture() as fx:
            fx.mutate_entry("guide", owner="nobody")
            report = _check(fx)
            self.assertTrue(any(item.rule == "K005" for item in report.results))


class RegistrationFlowTest(unittest.TestCase):
    def test_add_entry_then_review(self) -> None:
        with Fixture() as fx:
            new_doc = fx.root / "docs" / "extra.md"
            new_doc.write_text("# 额外文档\n\n内容。\n", encoding="utf-8")
            add_entry(
                fx.cfg,
                {
                    "id": "extra",
                    "path": "docs/extra.md",
                    "title": "额外文档",
                    "summary": "测试登记流程",
                    "owner": "technical_writer",
                    "kind": "doc",
                    "status": "canonical",
                    "tags": [],
                    "review_interval_days": 90,
                },
            )
            review_entries(fx.cfg, entry_ids=["extra"])
            build(fx.cfg)
            report = _check(fx, strict=True)
            self.assertTrue(report.ok, report.to_dict())


class HardeningTest(unittest.TestCase):
    def _check_with_waiver(self, fx: Fixture, waiver: dict):
        manifest = fx.manifest()
        manifest["waivers"] = [waiver]
        fx.write_manifest(manifest)
        return _check(fx)

    def test_canonical_entry_with_glob_is_rejected(self) -> None:
        with Fixture() as fx:
            fx.mutate_entry("guide", path=None, path_glob="docs/*.md")
            manifest = fx.manifest()
            for entry in manifest["entries"]:
                if entry["id"] == "guide":
                    entry.pop("path", None)
            fx.write_manifest(manifest)
            report = _check(fx)
            self.assertTrue(
                any(
                    item.rule == "K001" and "canonical" in item.message
                    for item in report.results
                )
            )

    def test_future_reviewed_date_is_rejected(self) -> None:
        with Fixture() as fx:
            fx.mutate_entry("guide", reviewed="2099-01-01")
            report = _check(fx)
            self.assertTrue(
                any(
                    item.rule == "K004" and "未来" in item.message
                    for item in report.results
                )
            )
            self.assertFalse(report.ok)

    def test_fenced_blocks_are_ignored_by_format_checks(self) -> None:
        with Fixture() as fx:
            path = fx.root / "knowledge" / "glossary.md"
            path.write_text(
                path.read_text(encoding="utf-8")
                + "\n```text\nTODO 只是示例\n`nope/missing.md`\n[x](missing.md)\n```\n",
                encoding="utf-8",
            )
            build(fx.cfg)
            report = _check(fx)
            self.assertFalse(any(item.rule == "K006" for item in report.results))
            self.assertFalse(any(item.rule == "K007" for item in report.results))

    def test_h1_must_be_the_first_line(self) -> None:
        with Fixture() as fx:
            path = fx.root / "knowledge" / "glossary.md"
            path.write_text(
                "前言不该在这里。\n\n" + path.read_text(encoding="utf-8"),
                encoding="utf-8",
            )
            build(fx.cfg)
            report = _check(fx)
            self.assertTrue(
                any(
                    item.rule == "K006" and "第一行" in item.message
                    for item in report.results
                )
            )

    def test_link_escaping_repository_warns(self) -> None:
        with Fixture() as fx:
            path = fx.root / "docs" / "guide.md"
            path.write_text(
                path.read_text(encoding="utf-8") + "\n[逃逸](../../outside.md)\n",
                encoding="utf-8",
            )
            build(fx.cfg)
            report = _check(fx)
            self.assertTrue(
                any(item.rule == "K007" and "逃逸" in item.message for item in report.results)
            )

    def test_waiver_accepts_path_target(self) -> None:
        with Fixture() as fx:
            fx.mutate_entry(
                "guide", reviewed=(date.today() - timedelta(days=400)).isoformat()
            )
            report = self._check_with_waiver(
                fx,
                {
                    "rule": "K004",
                    "path": "docs/guide.md",
                    "reason": "测试：按路径豁免",
                    "expires": (date.today() + timedelta(days=30)).isoformat(),
                },
            )
            self.assertFalse(
                any(item.rule == "K004" and item.entry == "guide" for item in report.results)
            )

    def test_waiver_unknown_target_is_rejected(self) -> None:
        with Fixture() as fx:
            report = self._check_with_waiver(
                fx,
                {
                    "rule": "K004",
                    "entry": "no-such-entry",
                    "reason": "测试",
                    "expires": (date.today() + timedelta(days=30)).isoformat(),
                },
            )
            self.assertTrue(any(item.rule == "K010" for item in report.results))


if __name__ == "__main__":
    unittest.main()
