# kb —— 仓库本地 RAG 知识库

`kb` 是 Graphwar 辅助器仓库自带的**本地检索知识库**：把文档、模块 README、知识条目和 Python 源码切成带行号的分块，用 BM25 建立索引，支持命令行检索、LLM 用的上下文包、MCP 工具服务，以及一套可执行的维护契约（`kb check`）。

- 零第三方依赖：只用 Python 标准库，索引是一个 SQLite 文件；
- 离线、确定性：不联网、不调用嵌入模型/API；同一语料 + 同一配置得到同一索引；
- 中文可用：中文按字符二元组索引，英文标识符按 `solve_shots → solve/shots` 拆分，代码按函数/类切块；
- 契约可执行：覆盖、复核时效、内容指纹、知识条目格式、索引同步、生成物入库都由 `py -3 -m kb check` 机器检查。

> 维护规则（谁负责、多久复核、改代码要同步什么）见 [`kb/CONTRACT.md`](CONTRACT.md)。本文件只讲工具怎么用。

## 快速开始

在仓库根目录（有 `kb/config.json` 的目录）执行：

    py -3 -m kb update                       # 建索引（首次或语料变化后）
    py -3 -m kb brief                        # agent 首屏：项目速览（≈1.7k tokens）
    py -3 -m kb plan "改 MLP 推理的兜底"       # 任务剧本：必改文档 + 验证命令 + 最小证据
    py -3 -m kb search "世界 x 语义" -k 5     # 检索
    py -3 -m kb search "问题" --format context --budget compact   # ≤1200 tokens 的证据包
    py -3 -m kb savings                      # 对比整读文档 vs KB 首屏的 token 预算
    py -3 -m kb stats                        # 看索引状态与是否同步
    py -3 -m kb check                        # 维护契约检查

没有 `py` 启动器时用仓库根的 `kb.cmd`（或 `./kb.sh`），它按 `KB_PYTHON` → `py -3` → `python3` → DSH 自带运行时 → `python` 的顺序找一个 3.10+ 解释器，并自动切到仓库根；`kb.cmd` 不带参数时直接启动 MCP 服务。例如：

    .\kb.cmd brief
    .\kb.cmd search "世界 x" --format context --budget compact

## 为 agent 开发优化（token 预算）

这个知识库的主要用途是**给写代码的 agent 省上下文**：项目长文档（HANDOVER 85k 字符 + 企划 73k + 蓝图 32k + 模块 README）整读约 15 万 tokens，足以挤爆上下文并让模型开始丢指令。KB 把它换成按需的小包：

| 入口 | 内容 | token 预算 |
| --- | --- | --- |
| `kb brief` | 项目速览：定位、当前进度、数字口径、模块入口、top 坑、工作流 | ≈1.7k（保守估算） |
| `kb map` | 模块职责/关键文件/测试的命令行地图 | ≈1.4k |
| `kb plan "任务"` | 任务类型 + 必改文档 + 验证命令 + 最小证据 | ≤1.2k（默认 compact） |
| `kb search --budget compact` | 带 `path:line` 的检索上下文包 | ≤1.2k |
| `kb open <path> --start N --end N` | 只在需要完整片段时按行打开 | 自定 |

预算预设（`kb/config.json` 的 `agent.budgets`）：

| 预算 | top_k | 上限 tokens | 场景 |
| --- | --- | --- | --- |
| `tiny` | 3 | 600 | 确认一个符号/一条命令 |
| `compact` | 5 | 1200 | 默认 |
| `normal` | 8 | 2400 | 跨模块问题 |
| `deep` | 12 | 4800 | 横向对比/长清单（少用） |

推荐的 agent 流程：`kb brief` → `kb plan "任务"` → 按需 `kb search --budget compact` → 必要时 `kb open`。`kb savings` 当前估算：整读 12 个核心文档约 14.6 万 tokens，而 brief + 一次 compact 检索约 2.9k tokens，约 **50×** 差距；典型开发会话（brief + plan + 2 次检索）约 6k tokens。

token 数由 `kb/tokens.py` 保守估算（中文按 0.85 token/字、其它按 3.5 字符/token），实际模型开销只会更小。预算只限制上下文包和规划输出，不改变检索排序。

## 目录与产物

    kb/                  引擎、配置、契约、清单、测试
      config.json        语料范围、分块参数、检索参数、契约配置、负责人、agent 预算
      MANIFEST.json      条目登记与复核指纹（契约的机器可读部分）
      CONTRACT.md        维护契约（人读，规则编号 K001–K011）
      README.md          本文件
      playbooks.json     任务剧本（kb plan 用：必改文档/验证命令）
      eval_queries.json  检索质量回归集（golden queries）
      __init__.py        版本常量与 KbError
      config.py          配置加载与校验
      corpus.py          语料发现、读取、内容指纹
      tokenizer.py       中文二元组 + 代码标识符分词
      chunker.py         Markdown/纯文本/Python 分块
      store.py           SQLite 索引：增量构建、状态、导出
      search.py          BM25 检索、片段、上下文包、检索评测
      tokens.py          保守 token 估算与预算截断
      agent.py           agent 首屏：brief/map/plan/savings
      contract.py        契约检查、复核、登记
      mcp.py             MCP stdio 服务（7 个只读工具）
      cli.py             命令行
      tests/             单元测试（stdlib unittest）
      hooks/pre-commit   可选的提交前钩子
    knowledge/           精编知识条目（写作规范见 knowledge/README.md）
    .kb/                 生成物：索引与导出，已 gitignore（首次使用前不存在）

## 命令参考

| 命令 | 作用 |
| --- | --- |
| `kb update [--force]` | 增量构建索引；语料/分块配置变化会自动全量重建，`--force` 用于手动强制重建 |
| `kb brief [--max-tokens]` | 项目速览（agent 首屏） |
| `kb map [--max-tokens]` | 模块与入口地图 |
| `kb plan "任务" [--budget]` | 任务剧本：必改文档、验证命令、最小证据 |
| `kb savings [--json]` | 整读文档 vs KB 首屏的 token 估算对比 |
| `kb search <关键词> [-k N] [--kind doc] [--path GLOB]` | BM25 检索，默认表格输出 |
| `kb search <关键词> --format context --budget compact` | 输出 ≤1200 tokens 的可引用上下文包 |
| `kb search <关键词> --format context --max-tokens N` | 自定义 token 预算 |
| `kb search <关键词> --format json` | 机器可读结果（含 `path:start-end`、score、snippet） |
| `kb open <path> [--start N] [--end N]` | 打开索引内文件的指定行区间 |
| `kb stats [--json]` | 索引路径、构建时间、文件/分块数、语料是否同步 |
| `kb check [--strict] [--no-index] [--json]` | 契约检查；`--strict` 是 CI 口径 |
| `kb eval [--verbose] [--json]` | 用 `kb/eval_queries.json` 跑检索质量回归 |
| `kb review --id <id> / --all [--date YYYY-MM-DD]` | 复核条目并写入内容指纹 |
| `kb add --path ... --title ... --owner ...` | 登记新文档或代码区域条目 |
| `kb export [--out .kb/chunks.jsonl]` | 导出全部分块（接入外部向量库/重排器） |
| `kb serve` | MCP stdio 服务 |
| `kb selftest` | 运行 kb 自带单元测试 |
| `kb rules` | 列出契约规则编号 |

全局参数：`--root <仓库根>`（默认自动向上查找）、`--config <路径>`、`--debug`。参数要写在子命令前，例如 `py -3 -m kb --root . search "问题"`。

## 检索是怎么工作的

1. **语料**：`kb/config.json` 的 `sources` 定义哪些文件进入索引、按什么 `kind`（doc / knowledge / code / test / config）和权重；`exclude` 排除生成物、第三方源码、jar、截图目录等。
2. **分块**：Markdown 按标题分节；纯文本（`HANDOVER.md`、模块 README）按中文数字章节（`一、`…）和短标题行分节；Python 用 `ast` 按顶层函数/类切块，大函数按行切分。每个分块记录 `path:start_line-end_line`。
3. **分词**：中文连续字符按二元组索引（“世界坐标” → 世界/界坐/坐标）；ASCII 标识符保留全名并拆子词（`solve_shots → solve_shots, solve, shots`）；标题与路径的词频带 boost。
4. **打分**：标题/路径加权后的 fielded BM25（k1/b 可配），按 source 权重与查询词覆盖率加权，按文件限流（`max_per_file`），截图选命中词最集中的窗口。
5. **回退**：单个中文字无法组成二元组时，用 `instr()` 扫描兜底（查询里多个单字时全部参与、按出现次数排序）；混合查询（如 `solve 坑`）会先用 BM25，再补上单字命中。单字兜底基于字符扫描，没有词形归一，命中质量弱于多字查询。

局限：没有语义向量，同义改写（“怎么启动游戏” vs “运行方式”）依赖词面重叠；需要语义召回时可用 `kb export` 导出分块，自行接向量库，本工具仍负责分块、行号与契约。当前语料规模约 125 个文件 / 1900 个分块，以 `kb stats` 为准。

## 接入 MCP 客户端

`py -3 -m kb serve` 在 stdin/stdout 上说 MCP（JSON-RPC 2.0，newline-delimited），提供七个只读工具：

| 工具 | 作用 |
| --- | --- |
| `kb_brief` | 开局第一调：项目速览（≈1.7k tokens） |
| `kb_plan` | 任务剧本：必改文档、验证命令、最小证据 |
| `kb_map` | 模块与入口地图 |
| `kb_search` | 预算化检索，默认 `compact`（≤1.2k tokens） |
| `kb_open` | 打开索引内文件的行区间 |
| `kb_status` | 索引状态、是否与语料同步 |
| `kb_check` | 运行维护契约检查并返回规则结果 |

MCP 客户端侧建议：先 `kb_brief`，再按任务 `kb_plan`，之后才 `kb_search`；`kb_open` 只按行取需要的片段。

MCP 客户端配置示例（把 `<仓库根>` 换成实际路径；没有 `py` 时可把 `command` 换成 `<仓库根>\kb.cmd`、`args` 留空）：

    {
      "mcpServers": {
        "graphwar-kb": {
          "command": "py",
          "args": ["-3", "-m", "kb", "serve"],
          "cwd": "<仓库根>"
        }
      }
    }

stdout 只用于协议消息，诊断写 stderr。MCP 工具是只读的，不会改文件；写操作（update/review/check 修复）仍走 CLI。

## 配置要点

`kb/config.json` 主要字段：

- `sources`：`{id, kind, include:[glob...], exclude:[glob...], weight}`，按顺序匹配、先到先得；同一文件只应属于一个 source（配置不强制去重，新增语料时请避免重叠）。
- `exclude`：全局排除 glob。
- `chunking`：`md_max_chars` / `txt_max_chars` / `code_max_chars` / `md_overlap_chars` / `txt_overlap_chars`。
- `search`：`default_top_k`、`max_per_file`、`title_boost`、`path_boost`、`coverage_boost`、BM25 的 `k1`/`b`。
- `owners`：负责人 id 与说明；MANIFEST 的 `owner` 必须在此列表里。
- `contract`：契约版本、`required_globs`、禁止入库的文件模式、知识条目格式规则、豁免宽限。
- `agent`：`brief_path` / `map_path` / `playbooks_path`、`core_docs`（savings 基线）、`budgets` 预算预设。
- `eval`：检索评测集路径与最低 `hit@1` / `hit@3`。

**改动分块/分词/配置后**：运行 `kb update`（配置变化会自动全量重建，`--force` 可手动强制）；改动索引表结构、分块逻辑或分词/字段权重时，要分别提升 `kb/__init__.py` 里的 `SCHEMA_VERSION` / `CHUNKER_VERSION` / `TOKENIZER_VERSION`（三者都在 `settings_sig` 里，普通 `kb update` 会自动全量重建）。

## 加语料 / 加条目

1. 新文档：写好后在 `kb/config.json` 的 `sources` 加文件（canonical 文档还要加进 `contract.required_globs`）；
2. 用 `kb add` 在 `MANIFEST.json` 登记（owner、kind、status、summary、tags）；
3. 确认内容后 `kb review --id <id>`；
4. `kb update && kb check`；
5. 在 `kb/eval_queries.json` 加 1–2 条该文档能回答的 golden query（可选但推荐）。

知识条目的写作规范见 `knowledge/README.md`；触发矩阵见 `kb/CONTRACT.md` 第五节。

## 测试与 CI

    py -3 -m unittest discover -s kb/tests -t .   # 等价于 py -3 -m kb selftest
    py -3 -m pytest kb/tests -q                   # 装了 pytest 也可以

CI 在 `.github/workflows/knowledge.yml`：`kb update` → `kb check --strict` → `kb selftest` → `kb eval`。

## 故障排查

- **“索引不存在”**：先 `py -3 -m kb update`。
- **新会话不知道从哪开始**：`py -3 -m kb brief`，再 `py -3 -m kb plan "任务"`。
- **觉得检索结果太多/太少**：用 `--budget tiny|compact|normal|deep` 调，默认 compact；`kb savings` 看预算差距。
- **“索引与语料不同步”**：`kb update`；如果刚改过 `kb/config.json` 的语料/分块配置，正常 `kb update` 会自动全量重建，仍不对时可加 `--force`。
- **检索结果和当前文档不一致**：`kb stats` 看 `built_at` 是否早于文档修改时间，然后 `kb update`。
- **K004 报“内容在复核后发生变化”**：确认改动正确后 `kb review --id <id>`；不要手改 `reviewed_sha256`。
- **K002 报“没有归属条目”**：给新文件 `kb add` 登记；canonical 文档必须逐文件 `path` 登记。
- **K008 在干净 clone 上失败**：属正常——CI 里先跑 `kb update` 再检查。
- **Windows 控制台中文乱码**：CLI 已把标准输出重设为 UTF-8；若仍乱码，`chcp 65001` 或在 Windows Terminal 里运行。
- **`py` 命令不存在**：本仓库约定 `py -3`；用仓库根 `kb.cmd`（`./kb.sh`）自动找解释器，或把命令里的 `py -3` 换成可用的 `python3` / `python`（3.10+）。

## 为什么没有向量检索

项目要求可复现、离线、零依赖，且语料以中文技术文档为主、查询多为术语和代码符号；字符二元组 + BM25 在这个规模（约 125 文件 / 1900 分块，以 `kb stats` 为准）上已经足够，且便于审计。需要语义召回时用 `kb export` 导出分块，接外部向量库，不影响契约与行号引用。
