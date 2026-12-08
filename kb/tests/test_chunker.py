"""Tests for document, plain-text and Python chunking."""

from __future__ import annotations

import unittest

from kb.chunker import chunk_file
from kb.config import ChunkConfig

CFG = ChunkConfig(
    md_max_chars=300,
    md_overlap_chars=60,
    txt_max_chars=300,
    txt_overlap_chars=60,
    code_max_chars=300,
)


def _chunk(text: str, path: str, kind: str = "doc"):
    return chunk_file(path, text, kind=kind, source_id="test", chunk_cfg=CFG)


class MarkdownChunkTest(unittest.TestCase):
    def test_headings_become_breadcrumbs(self) -> None:
        text = "# 标题\n\n正文一。\n\n## 小节\n\n正文二。\n"
        chunks = _chunk(text, "docs/a.md")
        self.assertEqual(len(chunks), 2)
        self.assertEqual(chunks[0].heading, "标题")
        self.assertEqual(chunks[0].start_line, 3)
        self.assertEqual(chunks[1].heading, "标题 > 小节")
        self.assertIn("正文二", chunks[1].text)

    def test_markdown_without_headings_falls_back_to_plain(self) -> None:
        text = "GRAPH WAR 测试\n\n当前状态\n\n版本 0.1。\n\n快速开始\n\n命令。\n"
        chunks = _chunk(text, "README.md")
        headings = [chunk.heading for chunk in chunks]
        self.assertTrue(any("当前状态" in heading for heading in headings))
        self.assertTrue(any("快速开始" in heading for heading in headings))

    def test_long_section_is_split_with_overlap(self) -> None:
        paragraphs = "\n\n".join(f"第{i}段" + "很长的正文" * 20 for i in range(8))
        text = "# 标题\n\n" + paragraphs
        chunks = _chunk(text, "docs/long.md")
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk.text), CFG.md_max_chars + 200)

    def test_line_numbers_are_ordered(self) -> None:
        text = "# 一\n\n甲。\n\n# 二\n\n乙。\n\n# 三\n\n丙。\n"
        chunks = _chunk(text, "docs/order.md")
        self.assertEqual([chunk.ordinal for chunk in chunks], list(range(1, len(chunks) + 1)))
        self.assertEqual([chunk.heading for chunk in chunks], ["一", "二", "三"])


class PlainTextChunkTest(unittest.TestCase):
    def test_chinese_chapter_headings(self) -> None:
        text = (
            "交接文档\n\n"
            "一、现状\n\n甲。\n\n"
            "二、下一步\n\n乙。\n\n"
            "十三、快照\n\n丙。\n\n"
            "一、子节\n\n丁。\n"
        )
        chunks = _chunk(text, "HANDOVER.md")
        headings = [chunk.heading for chunk in chunks]
        self.assertIn("一、现状", headings)
        self.assertIn("十三、快照 > 一、子节", headings)

    def test_key_value_lines_are_not_headings(self) -> None:
        text = "交接文档\n\n日期：2026-11-01\n\n正文段落。\n"
        chunks = _chunk(text, "note.txt")
        self.assertTrue(all("日期" not in chunk.heading for chunk in chunks))


class PythonChunkTest(unittest.TestCase):
    def test_top_level_symbols(self) -> None:
        text = (
            '"""Module docstring."""\n'
            "import os\n\n\n"
            "def solve_shots(ctx):\n"
            '    """Solve."""\n'
            "    return ctx\n\n\n"
            "class Config:\n"
            '    """Cfg."""\n\n'
            "    def __init__(self):\n"
            "        self.top_k = 3\n\n"
            "    def value(self):\n"
            "        return self.top_k\n"
        )
        chunks = _chunk(text, "src/mod.py", kind="code")
        headings = [chunk.heading for chunk in chunks]
        self.assertTrue(any("solve_shots" in heading for heading in headings))
        self.assertTrue(any("Config" in heading and "value" in heading for heading in headings))
        self.assertEqual(chunks[0].start_line, 1)

    def test_large_function_is_split_into_parts(self) -> None:
        body = "\n".join(f"    x{i} = {i}" for i in range(80))
        text = "def big():\n" + body + "\n    return x0\n"
        chunks = _chunk(text, "src/big.py", kind="code")
        self.assertGreater(len(chunks), 1)
        self.assertTrue(any("part 1" in chunk.heading for chunk in chunks))
        self.assertTrue(any("part 2" in chunk.heading for chunk in chunks))

    def test_syntax_error_falls_back_to_line_windows(self) -> None:
        text = "def broken(:\n    pass\n" + "\n".join(f"x{i} = {i}" for i in range(40))
        chunks = _chunk(text, "src/broken.py", kind="code")
        self.assertGreater(len(chunks), 0)
        self.assertTrue(all(chunk.text.strip() for chunk in chunks))

    def test_empty_file_returns_nothing(self) -> None:
        self.assertEqual(_chunk("", "docs/empty.md"), [])


if __name__ == "__main__":
    unittest.main()
