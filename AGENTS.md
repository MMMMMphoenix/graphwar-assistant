
## 知识库（kb）——先查再答，控制上下文

项目文档很长（`HANDOVER.md` 85k 字符、企划 73k 字符，整读约 15 万 tokens 会挤爆上下文）。用本地知识库按需取，不要整篇读：

    py -3 -m kb brief                                            # 首屏：现状/口径/入口/坑（≈1.7k tokens）
    py -3 -m kb plan "任务描述"                                   # 该任务要改哪些文档、跑什么验证
    py -3 -m kb search "问题" --format context --budget compact   # ≤1.2k tokens 证据包（带 path:line）
    py -3 -m kb open <path> --start N --end N                    # 只在需要完整片段时

规则：回答或动手前先 `kb brief` + `kb plan`；检索默认 compact，不够再 normal，禁止把整读 HANDOVER/企划/蓝图当默认流程。改完代码或文档跑 `py -3 -m kb update && py -3 -m kb check`，复核文档后 `py -3 -m kb review --id <条目>`。完整规则见 `kb/CONTRACT.md` 与 `knowledge/agent-playbook.md`；MCP 工具：`py -3 -m kb serve`（kb_brief / kb_plan / kb_search / kb_map / kb_open / kb_status / kb_check）。没有 `py` 时直接用仓库根的 `kb.cmd`（自动找 Python 3.10+，默认以仓库根为工作目录；Linux/macOS 用 `./kb.sh`；也可用 `python3` / `python`）。
