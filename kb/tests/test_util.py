"""Tests for glob matching, text IO and hashing helpers."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from kb.util import glob_match, read_text_file, rel_posix, sha256_text


class GlobMatchTest(unittest.TestCase):
    def test_double_star_matches_zero_or_more_directories(self) -> None:
        self.assertTrue(glob_match("a/c.py", "a/**/*.py"))
        self.assertTrue(glob_match("a/b/c.py", "a/**/*.py"))
        self.assertTrue(glob_match("a/b/c/d.py", "a/**/*.py"))
        self.assertTrue(glob_match("README.md", "**/*.md"))

    def test_single_star_stays_in_one_segment(self) -> None:
        self.assertTrue(glob_match("a/b.py", "a/*.py"))
        self.assertFalse(glob_match("a/b/c.py", "a/*.py"))
        self.assertFalse(glob_match("a/b.py", "a/*.md"))

    def test_exact_and_question_mark(self) -> None:
        self.assertTrue(glob_match("README.md", "README.md"))
        self.assertFalse(glob_match("README.md", "readme.md"))
        self.assertTrue(glob_match("a1.py", "a?.py"))

    def test_trailing_double_star_matches_subtree(self) -> None:
        self.assertTrue(glob_match("botmain/debug/x.png", "botmain/debug/**"))
        self.assertFalse(glob_match("botmain/debugger/x.png", "botmain/debug/**"))

    def test_repo_paths(self) -> None:
        self.assertTrue(
            glob_match("botmain/src/gwbot/solver/solve.py", "botmain/src/gwbot/**/*.py")
        )
        self.assertFalse(
            glob_match(
                "botmain/src/gwbot/perception/vendor/graphwar_aim/vision.py",
                "botmain/src/gwbot/*/*.py",
            )
        )


class TextIOTest(unittest.TestCase):
    def test_read_text_normalises_bom_and_crlf(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "a.md"
            path.write_bytes("\ufeff第一行\r\n第二行\r第三行".encode("utf-8"))
            self.assertEqual(read_text_file(path), "第一行\n第二行\n第三行")

    def test_sha256_and_rel_path(self) -> None:
        self.assertEqual(len(sha256_text("x")), 64)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            child = root / "a" / "b.md"
            child.parent.mkdir(parents=True)
            child.write_text("x", encoding="utf-8")
            self.assertEqual(rel_posix(root, child), "a/b.md")


if __name__ == "__main__":
    unittest.main()
