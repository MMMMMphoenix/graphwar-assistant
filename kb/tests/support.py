"""Test helpers: a tiny throw-away repository with a knowledge base."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path

from kb.config import load_config
from kb.contract import load_manifest, review_entries, save_manifest
from kb.store import build

GUIDE_MD = """# 指南

## 坐标

世界 x 语义：表达式 x 是世界坐标，不是相对射手的距离。（来源：`docs/guide.md`）

## 求解

solve_shots 是求解入口，返回经过复核的候选。

## 其他

感知存在一个坑：检测中心有系统偏差。
"""

HANDOVER_TXT = """交接文档

一、现状

感知部分完成，存在一个坑。

二、下一步

继续做感知标定。

十三、快照

历史记录。

一、子节

快照细节。
"""

GLOSSARY_MD = """# 术语速查

> 状态：canonical · 负责人：technical_writer · 最近复核：2026-12-07

## 一、术语

- **世界 x**：表达式里的 x 是世界坐标，不是相对射手的距离。（来源：`docs/guide.md` 坐标一节）
- **solve_shots**：求解入口，返回经过复核的候选。（来源：`src/mod.py` 的 solve_shots）
- **感知坑**：感知存在检测中心偏差，接仿真前要修正。（来源：`docs/handover.md` 现状）

## 证据

- `docs/guide.md`
- `src/mod.py`
- `docs/handover.md`
"""

MOD_PY = '''"""Support module for kb tests."""

import os


def solve_shots(ctx):
    """Return a fake solution with one hit."""
    return {"ctx": ctx, "hits": 1}


class Config:
    """Fake solver config."""

    def __init__(self):
        self.top_k = 3

    def value(self):
        return self.top_k
'''

CONTRACT_MD = """# 测试仓库维护契约

契约版本：1.0

用于 kb 单元测试。
"""

CONFIG_JSON = {
    "schema_version": 1,
    "index_path": ".kb/index.sqlite3",
    "max_file_bytes": 2097152,
    "sources": [
        {
            "id": "docs",
            "kind": "doc",
            "weight": 1.25,
            "include": ["docs/*.md", "docs/*.txt"],
        },
        {
            "id": "knowledge",
            "kind": "knowledge",
            "weight": 1.5,
            "include": ["knowledge/*.md"],
        },
        {
            "id": "code",
            "kind": "code",
            "weight": 1.0,
            "include": ["src/*.py"],
        },
    ],
    "exclude": [".kb/**", "**/__pycache__/**"],
    "chunking": {
        "md_max_chars": 1800,
        "md_overlap_chars": 200,
        "txt_max_chars": 1800,
        "txt_overlap_chars": 200,
        "code_max_chars": 1600,
        "min_chunk_chars": 40,
    },
    "search": {
        "default_top_k": 8,
        "max_per_file": 3,
        "title_boost": 2.2,
        "path_boost": 1.3,
        "coverage_boost": 0.2,
        "k1": 1.2,
        "b": 0.75,
    },
    "owners": {
        "human_owner": "human_owner",
        "roles": {
            "architect": "架构与研究设计",
            "backend_developer": "工程实现",
            "qa_engineer": "测试与验收",
            "code_reviewer": "代码审查",
            "technical_writer": "文档同步与知识库维护",
        },
    },
    "contract": {
        "version": "1.0",
        "required_globs": ["docs/*.md"],
        "forbidden_tracked": ["botmain/debug/**", "*.log"],
        "forbidden_allow": [],
        "knowledge_required_sections": ["证据"],
        "knowledge_forbidden_markers": ["TODO", "TBD", "待补", "占位", "FIXME"],
        "review_grace_days": 0,
        "link_check": True,
    },
    "eval": {
        "queries_path": "kb/eval_queries.json",
        "min_hit_at_1": 0.5,
        "min_hit_at_3": 0.8,
    },
}

MANIFEST_ENTRIES = [
    {
        "id": "guide",
        "path": "docs/guide.md",
        "title": "指南",
        "summary": "测试文档：坐标与求解入口",
        "owner": "technical_writer",
        "kind": "doc",
        "status": "canonical",
        "tags": ["坐标", "求解"],
        "review_interval_days": 90,
    },
    {
        "id": "handover",
        "path": "docs/handover.md",
        "title": "交接文档",
        "summary": "测试文档：纯文本章节结构",
        "owner": "technical_writer",
        "kind": "doc",
        "status": "canonical",
        "tags": ["交接"],
        "review_interval_days": 90,
    },
    {
        "id": "glossary",
        "path": "knowledge/glossary.md",
        "title": "术语速查",
        "summary": "测试知识条目：术语与坑",
        "owner": "technical_writer",
        "kind": "knowledge",
        "status": "canonical",
        "tags": ["术语"],
        "review_interval_days": 90,
    },
    {
        "id": "src",
        "path_glob": "src/*.py",
        "title": "测试源码区域",
        "summary": "假的求解器源码，用于测试覆盖与检索",
        "owner": "backend_developer",
        "kind": "code",
        "status": "reference",
        "tags": ["code"],
    },
]

EVAL_QUERIES = {
    "queries": [
        {"query": "世界 x 语义", "expect": ["docs/guide.md"]},
        {"query": "solve_shots 求解入口", "expect": ["src/mod.py"]},
        {"query": "感知 坑", "expect": ["docs/handover.md", "knowledge/glossary.md"]},
    ]
}


class Fixture:
    """A temporary repository with a working index and reviewed manifest."""

    def __init__(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix="kb-test-")
        self.root = Path(self._tmp.name)
        self._write_files()
        self.cfg = load_config(self.root)
        build(self.cfg)
        review_entries(self.cfg)

    # -- lifecycle -------------------------------------------------------
    def __enter__(self) -> "Fixture":
        return self

    def __exit__(self, *_exc) -> None:
        self._tmp.cleanup()

    # -- setup helpers ---------------------------------------------------
    def _write(self, rel_path: str, text: str) -> None:
        path = self.root / rel_path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8", newline="\n")

    def _write_files(self) -> None:
        self._write("docs/guide.md", GUIDE_MD)
        self._write("docs/handover.md", HANDOVER_TXT)
        self._write("knowledge/glossary.md", GLOSSARY_MD)
        self._write("src/mod.py", MOD_PY)
        self._write("kb/CONTRACT.md", CONTRACT_MD)
        self._write("kb/config.json", json.dumps(CONFIG_JSON, ensure_ascii=False, indent=2))
        self._write(
            "kb/eval_queries.json", json.dumps(EVAL_QUERIES, ensure_ascii=False, indent=2)
        )
        manifest = {
            "schema_version": 1,
            "contract_version": "1.0",
            "updated": "2026-12-07",
            "entries": [dict(entry) for entry in MANIFEST_ENTRIES],
            "waivers": [],
        }
        self._write("kb/MANIFEST.json", json.dumps(manifest, ensure_ascii=False, indent=2))

    # -- mutating helpers ------------------------------------------------
    def manifest(self) -> dict:
        return load_manifest(self.cfg)

    def write_manifest(self, manifest: dict) -> None:
        save_manifest(self.cfg, manifest)

    def mutate_entry(self, entry_id: str, **changes) -> None:
        manifest = self.manifest()
        for entry in manifest["entries"]:
            if entry["id"] == entry_id:
                entry.update(changes)
                break
        else:  # pragma: no cover - defensive
            raise AssertionError(f"entry not found: {entry_id}")
        save_manifest(self.cfg, manifest)

    def rebuild(self, force: bool = False) -> dict:
        return build(self.cfg, force=force)
