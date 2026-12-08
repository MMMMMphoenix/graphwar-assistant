"""Command-line interface: ``py -3 -m kb <command>``."""

from __future__ import annotations

import argparse
import json
import re
import sys
import traceback
from pathlib import Path

from . import __version__, KbError
from .config import Config, load_config
from .contract import (
    KNOWN_RULES,
    add_entry,
    load_manifest,
    review_entries,
    run_checks,
)
from .search import (
    evaluate_retrieval,
    format_context,
    format_hit_table,
    open_path,
    search,
)
from .store import build, iter_chunks, status


# ---------------------------------------------------------------------------
# Output helpers
# ---------------------------------------------------------------------------


def _print(text: str = "") -> None:
    print(text)


def _print_json(payload: dict) -> None:
    print(json.dumps(payload, ensure_ascii=False, indent=2))


def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except (AttributeError, ValueError):  # pragma: no cover - non-console streams
            pass


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------


def cmd_update(cfg: Config, args: argparse.Namespace) -> int:
    stats = build(cfg, force=args.force)
    if args.json:
        _print_json(stats)
        return 0
    print(
        f"索引{'全量重建' if stats['build_type'] == 'full' else '增量更新'}完成："
        f"{stats['files']} 文件 / {stats['chunks']} 分块"
        f"（新增 {stats['added']}，变化 {stats['changed']}，删除 {stats['removed']}，"
        f"未变 {stats['unchanged']}），用时 {stats['seconds']:.2f}s"
    )
    print(f"索引文件: {stats['index_path']}")
    for warning in stats["warnings"]:
        print(f"警告: {warning}")
    return 0


def cmd_search(cfg: Config, args: argparse.Namespace) -> int:
    query = " ".join(args.query).strip()
    if not query:
        raise KbError("查询不能为空")
    top_k = args.top_k
    max_tokens = args.max_tokens
    max_chars = args.max_chars
    budget = None
    if args.budget:
        budget = cfg.agent.budgets.get(args.budget)
        if budget is None:
            raise KbError(
                "未知 budget: "
                + args.budget
                + "，可用: "
                + ", ".join(sorted(cfg.agent.budgets))
            )
    elif args.format == "context" and max_tokens is None and max_chars is None:
        budget = cfg.agent.budgets.get("compact")
    if top_k is None and budget is not None:
        top_k = budget.top_k
    if args.format == "context" and max_tokens is None and max_chars is None and budget is not None:
        max_tokens = budget.max_tokens
    result = search(
        cfg,
        query,
        top_k=top_k,
        kinds=args.kind or None,
        path_glob=args.path,
        max_per_file=args.max_per_file,
        debug=args.debug,
    )
    if args.format == "json":
        payload = {
            "query": query,
            "terms": result.terms,
            "fallback": result.fallback,
            "hits": [
                {
                    "rank": index,
                    "path": hit.path,
                    "start_line": hit.start_line,
                    "end_line": hit.end_line,
                    "heading": hit.heading,
                    "kind": hit.kind,
                    "score": round(hit.score, 4),
                    "snippet": hit.snippet,
                }
                for index, hit in enumerate(result.hits, start=1)
            ],
        }
        if args.debug:
            payload["debug"] = result.debug
        _print_json(payload)
        return 0
    if args.debug:
        print(f"分词: {result.terms}  fallback={result.fallback}")
    if args.format == "context":
        content = format_context(result.hits, max_chars=max_chars, max_tokens=max_tokens)
        print(content)
        if args.debug:
            from .tokens import estimate_tokens

            print(f"（上下文约 {estimate_tokens(content)} tokens）")
        return 0
    print(format_hit_table(result.hits))
    if result.hits:
        print(
            "提示: 用 --format context --budget compact 生成 ≤1200 tokens 的可引用上下文包；"
            "用 py -3 -m kb open <path> 打开完整片段。"
        )
    return 0


def cmd_brief(cfg: Config, args: argparse.Namespace) -> int:
    from .agent import brief

    text, tokens = brief(cfg, args.max_tokens)
    print(text)
    return 0


def cmd_map(cfg: Config, args: argparse.Namespace) -> int:
    from .agent import repo_map

    text, tokens = repo_map(cfg, args.max_tokens)
    print(text)
    return 0


def cmd_plan(cfg: Config, args: argparse.Namespace) -> int:
    from .agent import plan_for_task

    task = " ".join(args.task).strip()
    text, tokens = plan_for_task(cfg, task, args.budget)
    print(text)
    return 0


def cmd_savings(cfg: Config, args: argparse.Namespace) -> int:
    from .agent import savings

    info = savings(cfg)
    if args.json:
        _print_json(info)
        return 0
    print("Agent 上下文预算（保守 token 估算）")
    print(f"  旧做法：整读核心文档 {info['baseline_files']} 个")
    print(f"    约 {info['baseline_tokens']} tokens")
    print(f"  KB 首屏：kb brief 约 {info['brief_tokens']} tokens；kb map 约 {info['map_tokens']} tokens")
    print(f"  单次检索（compact）≤ {info['compact_pack_tokens']} tokens")
    print(
        f"  推荐首轮上下文 ≈ {info['recommended_tokens']} tokens"
        f"（brief + 一次 compact 检索）"
    )
    if info["recommended_tokens"]:
        print(f"  预计节省 ≈ {info['ratio']:.0f}×")
    for missing in info["missing"]:
        print(f"  警告: core_docs 中缺少 {missing}")
    return 0


def cmd_open(cfg: Config, args: argparse.Namespace) -> int:
    print(
        open_path(
            cfg,
            args.path,
            start_line=args.start,
            end_line=args.end,
            max_chars=args.max_chars,
        )
    )
    return 0


def cmd_stats(cfg: Config, args: argparse.Namespace) -> int:
    info = status(cfg)
    if args.json:
        _print_json(info)
        return 0
    print("知识库状态")
    print(f"  根目录: {cfg.root}")
    print(f"  索引文件: {info['index_path']}")
    if not info["exists"]:
        print("  索引不存在；运行 py -3 -m kb update 构建")
        return 0
    print(f"  构建时间: {info['built_at']}")
    print(
        f"  文件/分块: {info['file_count']} / {info['chunk_count']}"
        f"  平均块长: {info['avgdl']:.1f} tokens"
    )
    print(
        f"  当前语料: {info['corpus_files']} 文件 / {info['corpus_chars']} 字符"
        f"  索引大小: {info['size_mb']} MB"
    )
    print(f"  索引与语料同步: {'是' if info['fresh'] else '否'}")
    for change in info.get("pending_changes", []):
        print(f"    {change}")
    if not info["fresh"]:
        print("  运行 py -3 -m kb update 同步索引")
    for warning in info.get("warnings", []):
        print(f"  警告: {warning}")
    return 0


def cmd_check(cfg: Config, args: argparse.Namespace) -> int:
    report = run_checks(cfg, strict=args.strict, include_index=not args.no_index)
    if args.json:
        _print_json(report.to_dict())
        return 0 if report.ok else 1
    label = "契约检查（strict）" if report.strict else "契约检查"
    print(f"{label}: {cfg.contract.version}")
    for item in report.results:
        prefix = {"error": "[ERROR]", "warning": "[WARN ]", "info": "[INFO ]"}[item.severity]
        location = ""
        if item.path:
            location = f" {item.path}"
        elif item.entry:
            location = f" 条目={item.entry}"
        print(f"{prefix} {item.rule}{location}  {item.message}")
    for warning in report.scan_warnings:
        print(f"[WARN ] 语料  {warning}")
    for waiver in report.waived:
        print(
            f"[WAIVED] {waiver['rule']} {waiver.get('path') or waiver.get('entry') or ''}"
            f"  {waiver.get('reason', '')}（到期 {waiver.get('expires')}）"
        )
    print(
        f"摘要: {len(report.errors)} errors, {len(report.warnings)} warnings, "
        f"{len(report.waived)} waived"
    )
    return 0 if report.ok else 1


def cmd_review(cfg: Config, args: argparse.Namespace) -> int:
    if not args.all and not args.id:
        raise KbError("review 需要 --all 或 --id <条目id>（可重复）")
    updated = review_entries(cfg, entry_ids=None if args.all else args.id, reviewed_on=args.date)
    if not updated:
        print("没有需要复核的条目。")
        return 0
    print("已复核并记录内容指纹: " + ", ".join(updated))
    return 0


def cmd_add(cfg: Config, args: argparse.Namespace) -> int:
    owner = args.owner
    if owner not in cfg.owner_ids:
        raise KbError("owner 必须是: " + ", ".join(cfg.owner_ids))
    if args.kind not in ("doc", "knowledge", "code", "test", "config", "legal", "meta"):
        raise KbError("kind 不合法")
    if args.status not in ("canonical", "reference", "historical", "deprecated", "draft"):
        raise KbError("status 不合法")
    entry_id = args.id or _slugify(args.path)
    entry: dict = {
        "id": entry_id,
        "title": args.title,
        "summary": args.summary,
        "owner": owner,
        "kind": args.kind,
        "status": args.status,
        "tags": [tag.strip() for tag in (args.tags or "").split(",") if tag.strip()],
    }
    if args.glob:
        entry["path_glob"] = args.path
    else:
        entry["path"] = args.path
        entry["review_interval_days"] = args.review_interval_days
    add_entry(cfg, entry)
    print(f"已登记条目 {entry_id}")
    if not args.glob:
        print(
            f"下一步: 打开 {args.path} 确认内容后运行 py -3 -m kb review --id {entry_id}，"
            "然后运行 py -3 -m kb update && py -3 -m kb check"
        )
    else:
        print("下一步: 运行 py -3 -m kb update && py -3 -m kb check")
    return 0


def _slugify(path: str) -> str:
    text = path.replace("\\", "/").strip("/")
    text = re.sub(r"\.(md|txt|py|toml|json|yml|yaml|sh)$", "", text, flags=re.IGNORECASE)
    text = re.sub(r"[^A-Za-z0-9]+", "-", text).strip("-").lower()
    return text or "entry"


def cmd_eval(cfg: Config, args: argparse.Namespace) -> int:
    result = evaluate_retrieval(cfg)
    if args.json:
        _print_json(result)
        return 0 if result["passed"] else 1
    print(
        f"检索评测: {result['total']} 条查询  hit@1={result['hit_at_1']:.3f}"
        f"  hit@3={result['hit_at_3']:.3f}  MRR={result['mrr']:.3f}"
    )
    print(
        f"阈值: hit@1 >= {result['min_hit_at_1']:.2f}, "
        f"hit@3 >= {result['min_hit_at_3']:.2f}"
    )
    for row in result["rows"]:
        if row["rank"] == 0 or args.verbose:
            status_text = f"rank {row['rank']}" if row["rank"] else "MISS"
            print(f"  {status_text:10s} {row['query']}  ->  {row['top']}")
    print("结果: " + ("PASS" if result["passed"] else "FAIL"))
    return 0 if result["passed"] else 1


def cmd_export(cfg: Config, args: argparse.Namespace) -> int:
    if not cfg.index_path.is_file():
        raise KbError("索引不存在；先运行 py -3 -m kb update")
    out_path = Path(args.out)
    if not out_path.is_absolute():
        out_path = cfg.root / out_path
    out_path.parent.mkdir(parents=True, exist_ok=True)
    count = 0
    with out_path.open("w", encoding="utf-8", newline="\n") as handle:
        for chunk in iter_chunks(cfg):
            handle.write(json.dumps(chunk, ensure_ascii=False) + "\n")
            count += 1
    print(f"已导出 {count} 个分块到 {out_path}")
    print("用途：接入外部向量库/重排器；导出文件是生成物，不要提交进版本库（.kb/ 已被忽略）。")
    return 0


def cmd_serve(cfg: Config, _args: argparse.Namespace) -> int:
    from .mcp import serve

    return serve(cfg)


def cmd_selftest(_cfg: Config | None, _args: argparse.Namespace) -> int:
    import unittest

    root = Path(__file__).resolve().parent.parent
    suite = unittest.defaultTestLoader.discover(
        start_dir=str(root / "kb" / "tests"), top_level_dir=str(root)
    )
    result = unittest.TextTestRunner(verbosity=2).run(suite)
    return 0 if result.wasSuccessful() else 1


def cmd_rules(_cfg: Config, _args: argparse.Namespace) -> int:
    print("契约规则")
    for rule, description in KNOWN_RULES.items():
        print(f"  {rule}  {description}")
    return 0


# ---------------------------------------------------------------------------
# Argument parsing
# ---------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="kb",
        description="Graphwar 仓库本地 RAG 知识库（索引、检索、维护契约检查、MCP 服务）",
    )
    parser.add_argument("--root", default=None, help="仓库根目录（默认自动向上查找）")
    parser.add_argument("--config", default=None, help="自定义 kb/config.json 路径")
    parser.add_argument("--version", action="version", version=f"kb {__version__}")
    parser.add_argument(
        "--debug", action="store_true", help="出现异常时打印完整堆栈"
    )
    subparsers = parser.add_subparsers(dest="command", required=True)

    update = subparsers.add_parser("update", help="构建或增量更新索引")
    update.add_argument("--force", action="store_true", help="全量重建索引")
    update.add_argument("--json", action="store_true")
    update.set_defaults(func=cmd_update)

    build_parser_ = subparsers.add_parser("build", help="update 的别名")
    build_parser_.add_argument("--force", action="store_true")
    build_parser_.add_argument("--json", action="store_true")
    build_parser_.set_defaults(func=cmd_update)

    search_parser = subparsers.add_parser("search", help="检索知识库")
    search_parser.add_argument("query", nargs="+", help="查询文本，建议加引号")
    search_parser.add_argument("-k", "--top-k", type=int, default=None)
    search_parser.add_argument("--kind", action="append", help="过滤 kind，可重复")
    search_parser.add_argument("--path", default=None, help="仓库相对 glob 过滤，逗号分隔")
    search_parser.add_argument("--max-per-file", type=int, default=None)
    search_parser.add_argument(
        "--format", choices=("table", "context", "json"), default="table"
    )
    search_parser.add_argument("--max-chars", type=int, default=None)
    search_parser.add_argument(
        "--max-tokens", type=int, default=None, help="上下文包的 token 预算（保守估算）"
    )
    search_parser.add_argument(
        "--budget",
        choices=("tiny", "compact", "normal", "deep"),
        default=None,
        help="预设预算：tiny 600 / compact 1200 / normal 2400 / deep 4800 tokens",
    )
    search_parser.add_argument("--debug", action="store_true", help="打印分词与候选信息")
    search_parser.set_defaults(func=cmd_search)

    brief_parser = subparsers.add_parser("brief", help="打印项目速览（agent 首屏，约 1–1.5k tokens）")
    brief_parser.add_argument("--max-tokens", type=int, default=None)
    brief_parser.set_defaults(func=cmd_brief)

    map_parser = subparsers.add_parser("map", help="打印模块与入口地图")
    map_parser.add_argument("--max-tokens", type=int, default=None)
    map_parser.set_defaults(func=cmd_map)

    plan_parser = subparsers.add_parser("plan", help="按任务类型给出必改文档、验证命令和最小证据")
    plan_parser.add_argument("task", nargs="+", help="任务描述，例如 \"改 MLP 推理\"")
    plan_parser.add_argument(
        "--budget", choices=("tiny", "compact", "normal", "deep"), default="compact"
    )
    plan_parser.set_defaults(func=cmd_plan)

    savings_parser = subparsers.add_parser("savings", help="对比整读文档与 KB 首屏的 token 预算")
    savings_parser.add_argument("--json", action="store_true")
    savings_parser.set_defaults(func=cmd_savings)

    open_parser = subparsers.add_parser("open", help="打开索引内文件片段")
    open_parser.add_argument("path", help="仓库相对路径")
    open_parser.add_argument("--start", type=int, default=None)
    open_parser.add_argument("--end", type=int, default=None)
    open_parser.add_argument("--max-chars", type=int, default=8000)
    open_parser.set_defaults(func=cmd_open)

    stats_parser = subparsers.add_parser("stats", help="查看索引状态")
    stats_parser.add_argument("--json", action="store_true")
    stats_parser.set_defaults(func=cmd_stats)

    check = subparsers.add_parser("check", help="运行维护契约检查")
    check.add_argument("--strict", action="store_true", help="warning 也视为失败")
    check.add_argument("--no-index", action="store_true", help="跳过索引同步检查")
    check.add_argument("--json", action="store_true")
    check.set_defaults(func=cmd_check)

    review = subparsers.add_parser("review", help="复核条目并记录内容指纹")
    review.add_argument("--id", action="append", default=None)
    review.add_argument("--all", action="store_true")
    review.add_argument("--date", default=None, help="复核日期 YYYY-MM-DD，默认今天")
    review.set_defaults(func=cmd_review)

    add = subparsers.add_parser("add", help="登记新的文档/代码区域条目")
    add.add_argument("--path", required=True, help="仓库相对路径或 glob（配合 --glob）")
    add.add_argument("--glob", action="store_true", help="path 视为 path_glob")
    add.add_argument("--id", default=None)
    add.add_argument("--title", required=True)
    add.add_argument("--summary", required=True)
    add.add_argument("--owner", required=True)
    add.add_argument("--kind", required=True)
    add.add_argument("--status", default="reference")
    add.add_argument("--tags", default="")
    add.add_argument("--review-interval-days", type=int, default=90)
    add.set_defaults(func=cmd_add)

    eval_parser = subparsers.add_parser("eval", help="运行检索质量评测")
    eval_parser.add_argument("--json", action="store_true")
    eval_parser.add_argument("--verbose", action="store_true")
    eval_parser.set_defaults(func=cmd_eval)

    serve_parser = subparsers.add_parser("serve", help="启动 MCP stdio 服务")
    serve_parser.set_defaults(func=cmd_serve)

    export_parser = subparsers.add_parser("export", help="导出分块 JSONL（用于外部向量库）")
    export_parser.add_argument("--out", default=".kb/chunks.jsonl", help="输出路径，默认 .kb/chunks.jsonl")
    export_parser.set_defaults(func=cmd_export)

    selftest = subparsers.add_parser("selftest", help="运行 kb 自带单元测试")
    selftest.set_defaults(func=cmd_selftest)

    rules = subparsers.add_parser("rules", help="列出契约规则编号")
    rules.set_defaults(func=cmd_rules)

    return parser


def main(argv: list[str] | None = None) -> int:
    _configure_stdio()
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        cfg = load_config(args.root, args.config)
        return int(args.func(cfg, args))
    except KbError as exc:
        print(f"错误: {exc}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:  # pragma: no cover
        print("已中断", file=sys.stderr)
        return 130
    except Exception as exc:  # pragma: no cover - defensive
        print(f"内部错误: {exc}", file=sys.stderr)
        if getattr(args, "debug", False):
            traceback.print_exc()
        return 2


__all__ = ["main", "build_parser"]
