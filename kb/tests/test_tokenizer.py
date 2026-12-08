"""Tests for the mixed Chinese / code tokenizer."""

from __future__ import annotations

import unittest

from kb.tokenizer import (
    is_cjk,
    query_terms,
    term_frequencies,
    tokenize,
)


class CjkTest(unittest.TestCase):
    def test_cjk_detection(self) -> None:
        self.assertTrue(is_cjk("世"))
        self.assertTrue(is_cjk("界"))
        self.assertFalse(is_cjk("x"))
        self.assertFalse(is_cjk("，"))

    def test_bigrams(self) -> None:
        self.assertEqual(tokenize("世界坐标"), ["世界", "界坐", "坐标"])

    def test_single_character_run(self) -> None:
        self.assertEqual(tokenize("坑"), ["坑"])

    def test_mixed_text_keeps_ascii_tokens(self) -> None:
        tokens = tokenize("世界 x 语义")
        self.assertIn("世界", tokens)
        self.assertIn("语义", tokens)
        self.assertIn("x", tokens)

    def test_full_width_is_normalised(self) -> None:
        self.assertEqual(tokenize("ＡＢＣ"), tokenize("abc"))


class CodeTokenTest(unittest.TestCase):
    def test_snake_case_splits(self) -> None:
        tokens = tokenize("solve_shots")
        self.assertEqual(tokens, ["solve_shots", "solve", "shots"])

    def test_camel_case_splits(self) -> None:
        tokens = tokenize("SolveConfig")
        self.assertEqual(tokens, ["solveconfig", "solve", "config"])

    def test_uppercase_constants(self) -> None:
        tokens = tokenize("LEGACY_FAMILIES")
        self.assertEqual(tokens, ["legacy_families", "legacy", "families"])

    def test_stopwords_removed(self) -> None:
        tokens = tokenize("the code")
        self.assertNotIn("the", tokens)
        self.assertIn("code", tokens)

    def test_path_is_tokenised(self) -> None:
        tokens = tokenize("botmain/src/gwbot/solver/solve.py")
        self.assertIn("solve", tokens)
        self.assertIn("gwbot", tokens)


class QueryTest(unittest.TestCase):
    def test_query_terms_are_deduplicated(self) -> None:
        terms, cjk = query_terms("solve_shots solve_shots")
        self.assertEqual(terms.count("solve_shots"), 1)
        self.assertEqual(cjk, [])

    def test_single_cjk_character_reports_fallback_chars(self) -> None:
        terms, cjk = query_terms("坑")
        self.assertEqual(terms, ["坑"])
        self.assertEqual(cjk, ["坑"])

    def test_term_frequencies(self) -> None:
        counts = term_frequencies(["a", "a", "b"])
        self.assertEqual(counts, {"a": 2.0, "b": 1.0})


if __name__ == "__main__":
    unittest.main()
