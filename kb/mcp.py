"""A small Model Context Protocol (MCP) stdio server for the knowledge base.

The server speaks newline-delimited JSON-RPC 2.0 on stdin/stdout and exposes
read-only tools: ``kb_search``, ``kb_open``, ``kb_status`` and ``kb_check``.
It has no third-party dependencies, so it can be wired into any MCP-capable
agent client directly::

    py -3 -m kb serve

Example client configuration (Claude Desktop / DSH style)::

    {
      "mcpServers": {
        "graphwar-kb": {
          "command": "py",
          "args": ["-3", "-m", "kb", "serve"],
          "cwd": "<repository-root>"
        }
      }
    }

stdout is reserved for protocol messages; diagnostics go to stderr.
"""

from __future__ import annotations

import io
import json
import sys
import traceback

from . import KbError, __version__
from .config import Config
from .search import format_context, format_hit_table, open_path, search
from .store import status as index_status

PROTOCOL_VERSION = "2024-11-05"
SERVER_NAME = "graphwar-kb"


def _tool_definitions() -> list[dict]:
    budget_schema = {
        "type": "string",
        "enum": ["tiny", "compact", "normal", "deep"],
        "description": "Preset token budget: tiny 600 / compact 1200 / normal 2400 / deep 4800 tokens",
    }
    return [
        {
            "name": "kb_brief",
            "description": (
                "START HERE at the beginning of every session. Returns the curated project "
                "brief (about 1.7k tokens, conservative estimate): what the project is, "
                "current status with evidence-level caveats, module map summary, key entry "
                "points, top pitfalls and the token-budget workflow. Do NOT read HANDOVER.md, "
                "PROJECT_PLAN_V2.md or PROJECT_BLUEPRINT.md in full: that is ~150k tokens and "
                "causes context overflow; use kb_brief + kb_plan + kb_search instead."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "max_tokens": {"type": "integer", "minimum": 300, "maximum": 4000},
                },
            },
        },
        {
            "name": "kb_map",
            "description": (
                "Compact repository map: modules, their responsibilities, key files/entry "
                "points, tests and common commands. Use it to locate code before opening "
                "files or searching."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "max_tokens": {"type": "integer", "minimum": 300, "maximum": 4000},
                },
            },
        },
        {
            "name": "kb_plan",
            "description": (
                "Task playbook for this repository. Give it the agent's task in Chinese or "
                "English (e.g. '改 MLP 推理', 'update solver defaults') and it returns, in "
                "≤1200 tokens: the matching task type, exact documents that must be updated, "
                "verification commands, and minimal evidence snippets with path:line."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "task": {"type": "string", "description": "Task or change description"},
                    "budget": budget_schema,
                },
                "required": ["task"],
            },
        },
        {
            "name": "kb_search",
            "description": (
                "Budgeted BM25 retrieval over Chinese docs and Python source. Use a small "
                "budget first (default compact ≤1200 tokens); only escalate to normal/deep "
                "when the compact pack is genuinely insufficient. Returns citable excerpts "
                "with repo-relative `path:start-end` references."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "query": {"type": "string", "description": "Search query (Chinese or English)"},
                    "top_k": {"type": "integer", "minimum": 1, "maximum": 20},
                    "kind": {
                        "type": "string",
                        "enum": ["doc", "knowledge", "code", "test", "config"],
                        "description": "Optional corpus filter",
                    },
                    "path_glob": {
                        "type": "string",
                        "description": "Optional repo-relative glob, e.g. botmain/src/gwbot/solver/**",
                    },
                    "format": {
                        "type": "string",
                        "enum": ["context", "table"],
                        "default": "context",
                    },
                    "budget": budget_schema,
                    "max_chars": {"type": "integer", "minimum": 500, "maximum": 30000},
                },
                "required": ["query"],
            },
        },
        {
            "name": "kb_open",
            "description": (
                "Open a slice of an indexed repository file with line numbers. Use after "
                "kb_search when a full chunk or neighbouring lines are needed."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "description": "Repo-relative path, e.g. HANDOVER.md"},
                    "start_line": {"type": "integer", "minimum": 1},
                    "end_line": {"type": "integer", "minimum": 1},
                    "max_chars": {"type": "integer", "minimum": 500, "maximum": 30000, "default": 8000},
                },
                "required": ["path"],
            },
        },
        {
            "name": "kb_status",
            "description": (
                "Report knowledge-base and index status: built_at, file/chunk counts, "
                "corpus freshness and index path. Call it when search results look stale."
            ),
            "inputSchema": {"type": "object", "properties": {}},
        },
        {
            "name": "kb_check",
            "description": (
                "Run the maintenance-contract check (coverage, review freshness, "
                "index sync, knowledge-entry format). Returns errors/warnings by rule id."
            ),
            "inputSchema": {
                "type": "object",
                "properties": {
                    "strict": {"type": "boolean", "default": False},
                    "max_items": {"type": "integer", "minimum": 1, "maximum": 100, "default": 20},
                },
            },
        },
    ]


def _int_arg(
    arguments: dict, name: str, default: int, minimum: int, maximum: int
) -> int:
    """Coerce an integer argument, rejecting strings/bools with a clear error."""
    value = arguments.get(name, default)
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise KbError(f"参数 {name} 必须是整数，收到: {value!r}")
    number = int(value)
    if number < minimum or number > maximum:
        raise KbError(f"参数 {name} 必须在 {minimum}..{maximum} 之间")
    return number


def _tool_search(cfg: Config, arguments: dict) -> str:
    query = str(arguments.get("query", "")).strip()
    if not query:
        raise KbError("kb_search 需要非空 query")
    budget_name = arguments.get("budget", "compact")
    budget = cfg.agent.budgets.get(str(budget_name))
    if budget is None:
        raise KbError("参数 budget 必须是 tiny/compact/normal/deep 之一")
    top_k = arguments.get("top_k", budget.top_k)
    if isinstance(top_k, bool) or not isinstance(top_k, int):
        raise KbError("参数 top_k 必须是整数")
    top_k = _int_arg({"top_k": top_k}, "top_k", budget.top_k, 1, 20)
    kind = arguments.get("kind")
    if kind is not None and not isinstance(kind, str):
        raise KbError("参数 kind 必须是字符串")
    kinds = (kind,) if kind else None
    path_glob = arguments.get("path_glob")
    if path_glob is not None and not isinstance(path_glob, str):
        raise KbError("参数 path_glob 必须是字符串")
    output_format = arguments.get("format", "context")
    if output_format not in ("context", "table"):
        raise KbError("参数 format 必须是 context 或 table")
    max_chars = arguments.get("max_chars")
    if max_chars is not None:
        max_chars = _int_arg(arguments, "max_chars", budget.max_tokens, 500, 30000)
    result = search(
        cfg,
        query,
        top_k=top_k,
        kinds=kinds,
        path_glob=path_glob,
    )
    if output_format == "table":
        body = format_hit_table(result.hits)
    elif max_chars is not None:
        body = format_context(result.hits, max_chars=max_chars)
    else:
        body = format_context(result.hits, max_tokens=budget.max_tokens)
    fallback = f"\n（检索模式：{result.fallback}）" if result.fallback else ""
    if not result.hits:
        body = "没有命中。尝试更短的关键词或不同说法；如果索引可能过期，调用 kb_status 检查。"
    return f"# kb_search: {query}（budget={budget_name}）\n{body}{fallback}"


def _tool_brief(cfg: Config, arguments: dict) -> str:
    from .agent import brief

    max_tokens = arguments.get("max_tokens")
    if max_tokens is not None:
        max_tokens = _int_arg(arguments, "max_tokens", 1500, 300, 4000)
    text, tokens = brief(cfg, max_tokens)
    return f"{text}\n\n（kb brief 约 {tokens} tokens）"


def _tool_map(cfg: Config, arguments: dict) -> str:
    from .agent import repo_map

    max_tokens = arguments.get("max_tokens")
    if max_tokens is not None:
        max_tokens = _int_arg(arguments, "max_tokens", 1200, 300, 4000)
    text, tokens = repo_map(cfg, max_tokens)
    return f"{text}\n\n（kb map 约 {tokens} tokens）"


def _tool_plan(cfg: Config, arguments: dict) -> str:
    from .agent import plan_for_task

    task = str(arguments.get("task", "")).strip()
    if not task:
        raise KbError("kb_plan 需要非空 task")
    budget = str(arguments.get("budget", "compact"))
    if budget not in cfg.agent.budgets:
        raise KbError("参数 budget 必须是 tiny/compact/normal/deep 之一")
    text, tokens = plan_for_task(cfg, task, budget)
    return f"{text}\n\n（kb plan 约 {tokens} tokens）"


def _tool_open(cfg: Config, arguments: dict) -> str:
    path = str(arguments.get("path", "")).strip()
    if not path:
        raise KbError("kb_open 需要 path")
    start_line = arguments.get("start_line")
    end_line = arguments.get("end_line")
    if start_line is not None:
        start_line = _int_arg(arguments, "start_line", 1, 1, 10_000_000)
    if end_line is not None:
        end_line = _int_arg(arguments, "end_line", 1, 1, 10_000_000)
    return open_path(
        cfg,
        path,
        start_line=start_line,
        end_line=end_line,
        max_chars=_int_arg(arguments, "max_chars", 8000, 500, 30000),
    )


def _tool_status(cfg: Config, _arguments: dict) -> str:
    info = index_status(cfg)
    lines = [
        "# kb_status",
        f"index_path: {info['index_path']}",
        f"exists: {info['exists']}",
        f"fresh: {info['fresh']}",
        f"built_at: {info['built_at']}",
        f"files: {info['file_count']}",
        f"chunks: {info['chunk_count']}",
        f"corpus_files: {info['corpus_files']}",
        f"corpus_chars: {info['corpus_chars']}",
    ]
    if info.get("pending_changes"):
        lines.append("pending_changes: " + "；".join(info["pending_changes"]))
    if not info["fresh"]:
        lines.append("提示：运行 `py -3 -m kb update` 刷新索引。")
    return "\n".join(lines)


def _tool_check(cfg: Config, arguments: dict) -> str:
    from .contract import run_checks

    report = run_checks(cfg, strict=bool(arguments.get("strict", False)))
    limit = _int_arg(arguments, "max_items", 20, 1, 100)
    lines = [
        "# kb_check",
        f"ok: {report.ok}",
        f"errors: {len(report.errors)}  warnings: {len(report.warnings)}  waived: {len(report.waived)}",
    ]
    for item in report.results[:limit]:
        lines.append(f"[{item.severity.upper()}] {item.rule} {item.message}" + (f" ({item.path})" if item.path else ""))
    if len(report.results) > limit:
        lines.append(f"… 另有 {len(report.results) - limit} 条，运行 py -3 -m kb check 查看")
    for warning in report.scan_warnings:
        lines.append(f"[WARN] 语料 {warning}")
    return "\n".join(lines)


def _dispatch(cfg: Config, method: str, params: dict):
    if method == "initialize":
        return {
            "protocolVersion": PROTOCOL_VERSION,
            "capabilities": {"tools": {"listChanged": False}},
            "serverInfo": {"name": SERVER_NAME, "version": __version__},
        }
    if method in ("notifications/initialized", "initialized"):
        return None
    if method == "ping":
        return {}
    if method == "tools/list":
        return {"tools": _tool_definitions()}
    if method == "tools/call":
        name = params.get("name")
        arguments = params.get("arguments") or {}
        if not isinstance(arguments, dict):
            raise KbError("tools/call 的 arguments 必须是对象")
        handlers = {
            "kb_brief": _tool_brief,
            "kb_map": _tool_map,
            "kb_plan": _tool_plan,
            "kb_search": _tool_search,
            "kb_open": _tool_open,
            "kb_status": _tool_status,
            "kb_check": _tool_check,
        }
        handler = handlers.get(name)
        if handler is None:
            raise KbError(f"未知工具: {name}")
        try:
            text = handler(cfg, arguments)
            return {"content": [{"type": "text", "text": text}], "isError": False}
        except KbError as exc:
            return {"content": [{"type": "text", "text": f"工具执行失败: {exc}"}], "isError": True}
    raise _MethodNotFound(method)


class _MethodNotFound(Exception):
    pass


def _send(stream, payload: dict) -> None:
    stream.write(json.dumps(payload, ensure_ascii=False) + "\n")
    stream.flush()


def _error_response(msg_id, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": msg_id, "error": {"code": code, "message": message}}


def serve(cfg: Config, *, stdin=None, stdout=None) -> int:
    """Serve MCP over newline-delimited JSON until stdin reaches EOF."""
    input_stream = stdin or _configure_stream(sys.stdin)
    output_stream = stdout or _configure_stream(sys.stdout)
    for raw_line in input_stream:
        line = raw_line.strip()
        if not line:
            continue
        try:
            message = json.loads(line)
        except json.JSONDecodeError as exc:
            _send(output_stream, _error_response(None, -32700, f"JSON 解析失败: {exc}"))
            continue
        if not isinstance(message, dict):
            _send(output_stream, _error_response(None, -32600, "请求必须是对象"))
            continue
        msg_id = message.get("id")
        is_notification = "id" not in message
        method = message.get("method")
        if not isinstance(method, str):
            if not is_notification:
                _send(output_stream, _error_response(msg_id, -32600, "缺少 method"))
            continue
        params = message.get("params") or {}
        if not isinstance(params, dict):
            if not is_notification:
                _send(output_stream, _error_response(msg_id, -32602, "params 必须是对象"))
            continue
        try:
            result = _dispatch(cfg, method, params)
        except _MethodNotFound:
            if not is_notification:
                _send(output_stream, _error_response(msg_id, -32601, f"未知方法: {method}"))
            continue
        except KbError as exc:
            if not is_notification:
                _send(output_stream, _error_response(msg_id, -32602, str(exc)))
            continue
        except Exception as exc:  # pragma: no cover - defensive
            print(f"[kb-mcp] internal error in {method}: {exc}", file=sys.stderr)
            traceback.print_exc(file=sys.stderr)
            if not is_notification:
                _send(output_stream, _error_response(msg_id, -32603, f"内部错误: {exc}"))
            continue
        if not is_notification and result is not None:
            _send(output_stream, {"jsonrpc": "2.0", "id": msg_id, "result": result})
        elif not is_notification:
            # Requests must always receive a response, even when the method has
            # no meaningful result (e.g. an id-bearing notifications/* request).
            _send(output_stream, {"jsonrpc": "2.0", "id": msg_id, "result": None})
    return 0


def _configure_stream(stream):
    """Re-wrap a console stream as UTF-8 so Windows code pages cannot break JSON."""
    try:
        buffer = stream.buffer
    except AttributeError:
        return stream
    return io.TextIOWrapper(buffer, encoding="utf-8", errors="replace", newline="\n")


__all__ = ["serve", "PROTOCOL_VERSION"]
