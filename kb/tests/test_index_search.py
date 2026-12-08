"""End-to-end tests for indexing, incremental updates and retrieval."""

from __future__ import annotations

import unittest

from kb.corpus import scan_corpus
from kb.search import evaluate_retrieval, format_context, open_path, search
from kb.store import build, status
from kb.tests.support import Fixture


class IndexBuildTest(unittest.TestCase):
    def test_build_and_status(self) -> None:
        with Fixture() as fx:
            info = status(fx.cfg)
            self.assertTrue(info["exists"])
            self.assertTrue(info["fresh"])
            self.assertEqual(info["corpus_files"], 4)
            self.assertGreater(info["chunk_count"], 0)

    def test_incremental_update_detects_changes(self) -> None:
        with Fixture() as fx:
            guide = fx.root / "docs" / "guide.md"
            guide.write_text(guide.read_text(encoding="utf-8") + "\n量子隧穿。\n", encoding="utf-8")
            info = status(fx.cfg)
            self.assertFalse(info["fresh"])
            self.assertTrue(any("guide.md" in item for item in info["pending_changes"]))

            stats = build(fx.cfg)
            self.assertEqual(stats["build_type"], "incremental")
            self.assertEqual(stats["changed"], 1)
            self.assertEqual(stats["added"], 0)
            self.assertTrue(status(fx.cfg)["fresh"])

            hit = search(fx.cfg, "量子隧穿", top_k=3).hits
            self.assertTrue(hit)
            self.assertEqual(hit[0].path, "docs/guide.md")

    def test_deleted_file_is_removed(self) -> None:
        with Fixture() as fx:
            (fx.root / "src" / "mod.py").unlink()
            stats = build(fx.cfg)
            self.assertEqual(stats["removed"], 1)
            paths = {hit.path for hit in search(fx.cfg, "solve_shots", top_k=5).hits}
            self.assertNotIn("src/mod.py", paths)

    def test_force_rebuild(self) -> None:
        with Fixture() as fx:
            stats = build(fx.cfg, force=True)
            self.assertEqual(stats["build_type"], "full")
            self.assertEqual(stats["files"], 4)
            self.assertTrue(status(fx.cfg)["fresh"])

    def test_scan_reads_expected_files(self) -> None:
        with Fixture() as fx:
            scan = scan_corpus(fx.cfg)
            self.assertEqual(
                sorted(scan.files),
                ["docs/guide.md", "docs/handover.md", "knowledge/glossary.md", "src/mod.py"],
            )
            self.assertEqual(scan.files["docs/guide.md"].kind, "doc")
            self.assertEqual(scan.files["knowledge/glossary.md"].kind, "knowledge")
            self.assertEqual(scan.files["src/mod.py"].kind, "code")


class SearchTest(unittest.TestCase):
    def test_chinese_query(self) -> None:
        with Fixture() as fx:
            result = search(fx.cfg, "世界 x 语义", top_k=3)
            self.assertTrue(result.hits)
            self.assertEqual(result.hits[0].path, "docs/guide.md")
            self.assertIn("世界 x", result.hits[0].snippet)

    def test_code_symbol_query(self) -> None:
        with Fixture() as fx:
            result = search(fx.cfg, "solve_shots", top_k=3, kinds=["code"])
            self.assertTrue(result.hits)
            self.assertEqual(result.hits[0].path, "src/mod.py")
            self.assertTrue(result.hits[0].heading.startswith("mod.py"))

    def test_kind_filter(self) -> None:
        with Fixture() as fx:
            result = search(fx.cfg, "感知", top_k=8, kinds=["knowledge"])
            self.assertTrue(result.hits)
            self.assertTrue(all(hit.kind == "knowledge" for hit in result.hits))

    def test_path_filter(self) -> None:
        with Fixture() as fx:
            result = search(fx.cfg, "感知", top_k=8, path_glob="docs/**")
            self.assertTrue(result.hits)
            self.assertTrue(all(hit.path.startswith("docs/") for hit in result.hits))

    def test_max_per_file(self) -> None:
        with Fixture() as fx:
            result = search(fx.cfg, "感知", top_k=8, max_per_file=1)
            paths = [hit.path for hit in result.hits]
            self.assertEqual(len(paths), len(set(paths)))

    def test_single_cjk_character_fallback(self) -> None:
        with Fixture() as fx:
            result = search(fx.cfg, "坑", top_k=5)
            self.assertEqual(result.fallback, "single-cjk-char")
            self.assertTrue(any(hit.path == "docs/handover.md" for hit in result.hits))

    def test_no_match(self) -> None:
        with Fixture() as fx:
            result = search(fx.cfg, "zzzqqqxyzzy", top_k=3)
            self.assertEqual(result.hits, [])

    def test_context_and_open(self) -> None:
        with Fixture() as fx:
            hits = search(fx.cfg, "世界 x 语义", top_k=1).hits
            context = format_context(hits, max_chars=2000)
            self.assertIn("docs/guide.md:", context)
            opened = open_path(fx.cfg, "docs/guide.md", start_line=1, end_line=3)
            self.assertIn("1  # 指南", opened)

    def test_retrieval_eval_passes(self) -> None:
        with Fixture() as fx:
            result = evaluate_retrieval(fx.cfg)
            self.assertTrue(result["passed"], result)
            self.assertGreaterEqual(result["hit_at_3"], 0.8)


class FallbackAndLimitsTest(unittest.TestCase):
    def test_multiple_single_cjk_characters_use_all_chars(self) -> None:
        with Fixture() as fx:
            result = search(fx.cfg, "坑 感", top_k=8)
            self.assertEqual(result.fallback, "single-cjk-char")
            self.assertTrue(result.hits)
            scores = [hit.score for hit in result.hits]
            self.assertEqual(scores, sorted(scores, reverse=True))
            self.assertTrue(all("坑" in hit.matched_terms or "感" in hit.matched_terms for hit in result.hits))

    def test_top_k_and_max_per_file_reject_zero(self) -> None:
        from kb import KbError

        with Fixture() as fx:
            with self.assertRaises(KbError):
                search(fx.cfg, "世界", top_k=0)
            with self.assertRaises(KbError):
                search(fx.cfg, "世界", max_per_file=0)

    def test_tokenizer_version_change_forces_full_rebuild(self) -> None:
        from unittest import mock

        with Fixture() as fx:
            with mock.patch("kb.config.TOKENIZER_VERSION", 999):
                stats = build(fx.cfg)
            self.assertEqual(stats["build_type"], "full")


if __name__ == "__main__":
    unittest.main()
