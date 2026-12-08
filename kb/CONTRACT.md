# 知识库维护契约

契约版本：1.1

生效日期：2026-12-07

适用范围：`graphwar_bot` 仓库的 RAG 知识库（`kb/` 索引引擎、`knowledge/` 精编条目、`kb/MANIFEST.json` 登记清单）。

执行器：`py -3 -m kb check`（CI 用 `--strict`；可选的提交前钩子只跑普通检查，warning 不阻塞提交）。

配套文件：

- `kb/MANIFEST.json`：机器可读的条目登记与复核指纹，契约的唯一登记处；
- `kb/config.json`：语料范围、分块参数、检查规则开关与负责人清单；
- `kb/CONTRACT.md`：本文件，规则的人读版本；
- `knowledge/README.md`：知识条目的写作规范；
- `knowledge/agent-playbook.md`：agent 的使用手册。

本契约只管三件事：**谁拥有哪块知识、多久复核一次、改动代码或文档时必须同步更新什么**。算法与研究内容以 `PROJECT_PLAN_V2.md` 为准，本契约不重复。

## 一、原则

1. **单一登记处**：任何进入索引的文件必须有且仅有一个 MANIFEST 条目负责；登记以 `kb/MANIFEST.json` 为准，不在别处维护第二份清单。
2. **无静默漂移**：canonical / reference 文档复核后内容一旦变化，K004 会用内容指纹发现，必须重新确认并 `kb review`，不能悄悄改完就算完。
3. **机器可验**：本契约的每条硬性规则都对应一个 `kb check` 规则编号（K001–K011），并在第五节触发矩阵里写明触发条件与补救命令。
4. **可检索性**：知识库的价值由检索质量决定。所有 canonical 文档与知识条目必须进入索引（K002 / K008），检索回归用 `py -3 -m kb eval` 守住。
5. **生成物不入库**：索引、截图、数据集、模型、debug 输出、游戏 jar、第三方源码不进版本库（K009，不可豁免）。
6. **口径纪律**：数字必须带口径（合成 / 实机 / 上限 / 负结果）与日期；合成基准的 100% 不等于实机命中率。

## 二、真值层级与文档状态

同一问题出现冲突时，按以下顺序采信：

| 优先级 | 来源 | 说明 |
| --- | --- | --- |
| 1 | 当前代码 + 通过的测试 | 行为以代码和测试为准，文档过期时改文档 |
| 2 | canonical 文档 | `README.md`、`HANDOVER.md`、`PROJECT_PLAN_V2.md`、`PROJECT_BLUEPRINT.md`、`kb/CONTRACT.md` |
| 3 | `knowledge/` 精编条目 | 对 canonical 文档的压缩与交叉索引（`brief.md`、`code-map.md` 也是压缩层），不引入新事实 |
| 4 | 模块 README 与 reference 文档 | 实现细节、边界、命令 |
| 5 | `HANDOVER.md` 里标注“历史”的旧快照 | 只能当历史，不能当现状 |

本知识库的首要用途是**给写代码的 agent 省上下文**：agent 默认先读 `kb brief`（约 1.7k tokens）与 `kb plan`（≤1.2k tokens），按预算检索，而不是整读长文档；`knowledge/brief.md` 与 `knowledge/code-map.md` 因此是 canonical 条目，必须随进度和目录结构更新。

文档状态定义（MANIFEST 的 `status` 字段）：

- `canonical`：当前真值，必须逐文件登记、有复核周期、有内容指纹；过期或指纹变化在 strict 模式下阻断。
- `reference`：重要但非唯一真值（模块 README、调研、法律声明等）；必须有 owner 与 summary，建议记录复核指纹。
- `historical`：冻结的历史记录，不复核；不得作为现状引用。
- `deprecated`：已废弃，保留链接与说明；不得出现在 canonical 文档的“当前做法”里。
- `draft`：未完成，检查只给 warning；不能进 canonical 引用链。

## 三、角色与所有权

负责人清单来自 `kb/config.json` 的 `owners`，与 `.squad/roster.json` 的职业角色一致：

| 角色 | 职责 | 典型条目 |
| --- | --- | --- |
| `architect` | 架构、研究方法、企划/蓝图 | `PROJECT_PLAN_V2.md`、`PROJECT_BLUEPRINT.md`、`OPEN_SOURCE_BOTS.md`、learning 设计说明 |
| `backend_developer` | 工程实现、脚本、工具、kb 引擎 | 各 `src/gwbot/*` 代码区域、`botmain/scripts`、`botmain/tools`、`kb/*.py` |
| `qa_engineer` | 测试与验收 | `botmain/tests`、`kb/tests`、验收数字复核 |
| `code_reviewer` | 代码与知识条目的技术复核 | 评审意见、知识条目的技术事实核对 |
| `technical_writer` | 文档同步与知识库维护 | 根文档复核、`knowledge/`、`kb/README.md`、`kb/CONTRACT.md` |
| `human_owner` | 项目所有者 | LICENSE、发布决定、豁免批准、不可豁免的合规决定 |

所有权规则：

1. 每个被索引文件必须被至少一个 MANIFEST 条目覆盖（K002）；
2. canonical / reference 文档必须**逐文件**用 `path` 登记，不能用目录级 glob 代替（K002）；
3. 代码区域可以用 `path_glob` 按目录登记，owner 对该区域的行为说明负责；
4. owner 对内容准确性与复核时效负责，不等于“作者”；owner 可以请其他角色评审，但登记责任不变；
5. 角色变更时，同步更新 `kb/config.json` 的 `owners`、`.squad/roster.json` 和 MANIFEST。

## 四、复核周期

`review_interval_days` 按条目单独设置；默认建议：

| 文档类别 | 默认周期 | 理由 |
| --- | --- | --- |
| `HANDOVER.md`、`knowledge/brief.md` | 30 天 | 当前进度与 agent 首屏事实变化最快 |
| `README.md`、`knowledge/*.md`（除 brief）、模块 `README.txt` | 90 天 | 随代码与结论变化 |
| `PROJECT_PLAN_V2.md`、`PROJECT_BLUEPRINT.md` | 180 天 | 企划与蓝图按阶段更新 |
| `OPEN_SOURCE_BOTS.md`、法律声明（`THIRD_PARTY_NOTICES.txt`） | 365 天 | 低变化，法律文本以版本为准 |
| `game/README.txt`、`botmain/README.txt`、reference 类 | 180 天 | 稳定说明 |
| `kb/playbooks.json`、`knowledge/code-map.md` | 90 天 | 随触发矩阵、命令和目录结构更新 |
| 代码区域条目 | 不设指纹 | 由测试与评审保证；登记 owner/summary 即可 |

复核动作定义：确认该条目 `summary` 仍然准确、owner 正确、内容与代码/测试一致；然后运行

    py -3 -m kb review --id <条目id>

该命令写入 `reviewed`（日期）与 `reviewed_sha256`（内容指纹）。`reviewed_sha256` 不能伪造：K004 会比对当前内容，内容漂移属于正确性问题、**不可豁免**。`reviewed` 不能晚于今天：K004 把未来日期当错误。

## 五、触发矩阵（改什么 → 必须同步什么）

| # | 变更类型 | 必须更新的文档/条目 | 必须运行的验证 |
| --- | --- | --- | --- |
| T1 | 改变产品行为、接口、入口函数 | 对应模块 `README.txt`；`HANDOVER.md` 对应节或新增快照；必要时 `knowledge/` 条目 | 相关 pytest；`kb update && kb check`；`kb review` 受影响的文档条目 |
| T2 | 新增/修改脚本命令 | `README.md` 快速开始；`HANDOVER.md` 第四节；模块 README；确认命令真能跑 | 实跑命令一次；`kb eval` |
| T3 | 新增/修改实验数字或结论 | `README.md` 当前数字；`HANDOVER.md` 对应快照；`knowledge/experiments.md` | 报告中口径（合成/实机/上限/负结果）、日期、命令齐全 |
| T4 | 踩到新的坑 | `knowledge/known-pitfalls.md`；相关模块 README 的“已知限制” | 坑的描述带来源与复现条件 |
| T5 | 做出新的设计决定或推翻旧决定 | `knowledge/decisions.md` 新增 ADR；企划/蓝图对应章节；deprecated 旧决定 | ADR 含决定、理由、影响、证据 |
| T6 | 修改知识库引擎、配置、契约 | `kb/CONTRACT.md`、`kb/README.md`、`kb/config.json`；必要时提升 `kb.__init__` 的 SCHEMA/CHUNKER 版本 | `kb selftest`；`kb update --force`；`kb check --strict`；`kb eval` |
| T7 | 新增文档 | MANIFEST 登记（`kb add`）；若为 canonical，还要加入 `kb/config.json` 的 `sources` 与 `required_globs`；`kb review` | `kb check`；检索该文档一次确认可命中 |
| T8 | 重命名/移动/删除文档 | 更新 MANIFEST 路径；更新所有引用链接；废弃条目改 `status` | `kb check`；`kb eval` |
| T9 | 新增数据/截图/模型/第三方源码 | 不登记、不入库；确认 `.gitignore` 覆盖 | `kb check` 的 K009 |
| T10 | 发布或提交前 | `README.md` 当前状态；`HANDOVER.md` 第二节与第九节 | `pytest`；`kb update && kb check --strict && kb eval` |
| T11 | 新增/修改 agent 首屏材料（`knowledge/brief.md`、`knowledge/code-map.md`、`kb/playbooks.json`、`kb/config.json` 的 `agent` 段） | 同步 MANIFEST 与 `kb review`；brief 的进度/口径必须与 README/HANDOVER 一致；playbooks 与触发矩阵和命令保持一致 | `kb brief` / `kb plan` 试跑；`kb savings`；`kb check` |
| T12 | 调整上下文预算（`agent.budgets`、默认 compact） | `kb/README.md`、`knowledge/agent-playbook.md`；确认 `kb eval` 不受影响 | `kb search --budget ...` 抽查；`kb eval` |

约束：`canonical` 文档的改动必须与代码改动在**同一个提交**里完成；不允许“先合并代码，文档下个版本再补”。无法一次完成时，在 MANIFEST 里建 `draft` 条目并在 PR 描述里写明补交日期（不超过 7 天）。

## 六、MANIFEST 规范

顶层字段：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `schema_version` | 是 | 固定 `1`；结构变化时提升并同步 `kb/contract.py` |
| `contract_version` | 是 | 与本契约文件头部的版本一致（K011） |
| `updated` | 是 | 最近一次修改 MANIFEST 的日期 |
| `entries` | 是 | 条目数组，见下表 |
| `waivers` | 否 | 豁免数组，见第十节 |

条目字段：

| 字段 | 必填 | 说明 |
| --- | --- | --- |
| `id` | 是 | 稳定短 id，小写 kebab-case，全库唯一；重命名文件不改 id |
| `path` | 二选一 | 仓库相对路径（精确到文件）；文档必须走这一种 |
| `path_glob` | 二选一 | 目录/文件 glob，可数组；代码区域用这一种 |
| `title` | 是 | 人读标题 |
| `summary` | 是 | 一句话说明该条目负责什么，便于 owner 判断是否过期 |
| `owner` | 是 | 第三节角色之一 |
| `kind` | 是 | `doc` / `knowledge` / `code` / `test` / `config` / `legal` / `meta` |
| `status` | 是 | `canonical` / `reference` / `historical` / `deprecated` / `draft` |
| `tags` | 否 | 检索辅助标签，字符串数组 |
| `reviewed` | canonical 必填 | 最近复核日期 `YYYY-MM-DD`，由 `kb review` 写入 |
| `review_interval_days` | canonical 必填 | 复核周期，正整数 |
| `reviewed_sha256` | canonical 必填 | 复核时内容指纹，由 `kb review` 写入，禁止手填 |

`reviewed_sha256` 由 `kb` 以 UTF-8、CRLF→LF 归一化后的内容计算，因此在 LF/CRLF 两种 checkout 下一致。

## 七、知识条目规范

`knowledge/*.md` 必须：

1. 以一级标题开头（第一行必须是 `# `，不能靠文末补一个标题）；
2. 至少出现一次 `（来源：`路径` 章节）` 形式的引用；
3. 含 `## 证据` 小节，列出所有源文件路径；
4. 反引号里出现的仓库内文档/代码路径必须真实存在；模型、截图、数据集等生成物与命令行示例不要求存在；
5. 不含占位标记（见 `kb/config.json` 的 `knowledge_forbidden_markers`）；
6. 不写没有来源的结论；未验证的写成「（未验证）」。

上述规则只检查代码块之外的正文（fenced block 里的示例不会误报也不会被当作证据）。

## 八、索引与生成物

1. 索引位于 `.kb/index.sqlite3`，**不入版本库**；新克隆的仓库先运行 `py -3 -m kb update`。
2. 索引是确定性生成物：相同语料 + 相同配置应得到相同分块；分块规则或语料配置变化时 `kb update` 会自动全量重建（`settings_sig` 不匹配），`--force` 只是手动强制重建。分块逻辑变化必须提升 `kb.__init__.CHUNKER_VERSION`，索引表结构变化必须提升 `SCHEMA_VERSION`。
3. 语料范围由 `kb/config.json` 的 `sources` / `exclude` 决定；排除项包括 `.git`、`.kb`、`botmain/data`、`botmain/debug`、`botmain/models`、`references/oss` 下的第三方源码、游戏 jar。
4. 索引只读取文本文件（UTF-8，最大 2 MB）；无法解码的字节按替换字符处理（不中断索引，但说明该文件不是正常 UTF-8，应在复核时留意）；图片、模型、数据集不进索引。
5. 检索质量回归集在 `kb/eval_queries.json`；语料或检索配置变化后必须跑 `kb eval`，阈值见 `kb/config.json` 的 `eval`。

## 九、检查规则与严重级别

`py -3 -m kb check` 输出 ERROR / WARN / INFO；`--strict` 把 WARN 升为 ERROR。退出码：0 通过，1 契约失败，2 配置或运行错误。

| 规则 | 级别 | 检查内容 | 失败后的补救 |
| --- | --- | --- | --- |
| K001 | ERROR | MANIFEST 结构、字段类型、id 唯一；canonical 必须用 `path` 逐文件登记 | 修 MANIFEST；用 `kb add` 重新登记 |
| K002 | ERROR | 每个索引文件有归属；`required_globs` 中的文档逐文件登记且被索引 | 加条目；修 `sources`/`exclude`/`required_globs` |
| K003 | ERROR/WARN | 登记的 path 存在；已登记文件确实在索引中；glob 有匹配 | 修路径；修语料范围 |
| K004 | WARN / ERROR（canonical 缺字段、reviewed 日期在未来、内容指纹漂移为 ERROR 且不可豁免；strict 把其余 WARN 升为 ERROR） | 复核过期；复核后内容变化；canonical 缺复核字段 | 确认内容后 `kb review --id <id>`；或降级 status |
| K005 | ERROR | owner 在 `kb/config.json` 的负责人清单中 | 修 owner 或补负责人清单 |
| K006 | ERROR | 知识条目格式、引用可解析、无占位标记 | 按 `knowledge/README.md` 修条目 |
| K007 | WARN（strict→ERROR） | Markdown 相对链接指向存在的路径 | 修链接或补文件 |
| K008 | ERROR | 索引存在且与语料同步 | `kb update` |
| K009 | ERROR | 生成物/敏感文件未被 git 跟踪（**不可豁免**） | `git rm --cached`；补 `.gitignore`；确认无截图/玩家名 |
| K010 | ERROR | 豁免字段合法、未过期、规则存在、K009 不可豁免 | 修豁免；或修复问题后删除豁免 |
| K011 | ERROR | MANIFEST、契约文件、配置三者版本一致 | 同步版本号 |

查看规则编号：`py -3 -m kb rules`。

## 十、豁免（waiver）

只有在**外部条件**导致无法按时履约时才允许豁免：真实环境不可得、上游依赖阻塞、需要真人采集数据。正确性、合规与生成物入库不得豁免（K009 硬性拒绝）。

豁免格式（写在 MANIFEST 的 `waivers` 数组）：

    {
      "rule": "K004",
      "entry": "handover",
      "reason": "等 2 万状态实验数字落地后统一更新第 34 节，预计 2026-12-20 前完成",
      "expires": "2026-12-20"
    }

约束：

1. 必须指定 `entry`（条目 id）或 `path`（仓库相对 glob），禁止用 `*` 一次性豁免整条规则；目标必须能匹配到 MANIFEST 里的某个条目或路径；
2. `reason` 必须写明阻塞条件与负责人；
3. `expires` 最长为 90 天；到期后 K010 报 ERROR，续期必须重新说明理由；
4. 豁免不等于修复：CI 输出会保留 WAIVED 记录，方便审计；
5. K009 不可豁免；内容指纹漂移（K004 的“复核后内容变化”）与 reviewed 日期在未来也不可豁免，因为它们属于正确性问题；K011 不建议豁免（版本不一致通常是配置错误）。

## 十一、CI 与本地钩子

CI（`.github/workflows/knowledge.yml`）在 push / pull_request 时执行（ubuntu runner 用 `python`；本地约定 `py -3`）：

    python -m kb update
    python -m kb check --strict
    python -m kb selftest
    python -m kb eval

本地可选钩子（不强制安装）：

    git config core.hooksPath kb/hooks

钩子文件 `kb/hooks/pre-commit` 会在提交前运行 `kb update` 与 `kb check`，失败则拒绝提交。Windows 下如无 `py` 启动器，可在 Git Bash 里用 `python` 解释器；钩子会依次尝试 `py -3`、`python3`、`python`。

## 十二、违规处理

1. ERROR 阻断 CI 与发布；owner 在 3 个工作日内修复，或按第十节申请豁免。
2. 复核过期（K004）连续两个周期未处理：`technical_writer` 可把条目降级为 `reference` 并记录原因；仍无人负责的条目降为 `draft` 并移出 canonical 引用链。
3. 未经复核修改 canonical 文档（K004 指纹变化）：以“文档改动 + `kb review`”在同一 PR 内修复；不得通过删除 `reviewed_sha256` 绕过。
4. 违反合规红线（K009、把截图/玩家名/游戏本体带入版本库）时，先回滚提交，再补 `.gitignore` 与说明；不适用豁免。
5. 检查规则本身需要调整时，按 T6 走契约变更，提升契约版本，并在第十五节记录。

## 十三、Agent 义务

所有在本仓库工作的 agent（包括 `.squad` 里的角色）必须：

1. 新会话开始或上下文被压缩后，先运行 `py -3 -m kb brief`（必要时 `kb plan`）重新锚定项目事实；
2. 不要整读 `HANDOVER.md`、`PROJECT_PLAN_V2.md`、`PROJECT_BLUEPRINT.md` 作为默认流程；用 `kb search --budget compact`（≤1200 tokens）按需取，确实不够再升 `normal`，并优先按行 `kb open`；
3. 回答项目问题时引用 `path:start-end`，数字带口径（合成/实机/上限/负结果）；
4. 改代码/文档后运行 `kb update && kb check`，并 `kb review` 受影响的文档条目；
5. 不修改 `.kb/` 生成物；不手改 `reviewed_sha256`；
6. 不把截图、数据集、模型、debug 输出、jar、第三方源码提交进版本库；
7. 发现文档与代码冲突时，以代码/测试为准并在 PR 里同时修文档；无法确认时标注「（未验证）」并留下证据；
8. 交接新会话时先读 `knowledge/agent-playbook.md`、`knowledge/brief.md`、`HANDOVER.md` 第二节和本契约。

## 十四、变更记录

| 版本 | 日期 | 变更 |
| --- | --- | --- |
| 1.0 | 2026-12-07 | 建立契约：知识库结构、MANIFEST 规范、K001–K011 检查规则、复核周期、触发矩阵、豁免与 CI |
| 1.1 | 2026-12-08 | 面向 agent 开发特化：brief/code-map/playbooks 纳入契约（T11/T12）、agent 默认 brief + 预算化检索、brief 30 天复核、检索预算与禁整读长文档写入 agent 义务 |

## 十五、常用命令

    py -3 -m kb update                    # 建/更新索引
    py -3 -m kb update --force            # 全量重建
    py -3 -m kb brief                     # agent 首屏（项目速览）
    py -3 -m kb plan "任务"                # 任务剧本
    py -3 -m kb map                       # 模块/入口地图
    py -3 -m kb savings                   # token 预算对比
    py -3 -m kb search "问题" --budget compact
    py -3 -m kb search "问题" --format context --max-tokens 1200
    py -3 -m kb stats                     # 索引状态与同步情况
    py -3 -m kb check                     # 契约检查
    py -3 -m kb check --strict            # CI 口径
    py -3 -m kb eval                      # 检索质量回归
    py -3 -m kb review --id <id>          # 复核并刷新指纹
    py -3 -m kb add --help                # 登记新条目
    py -3 -m kb rules                     # 规则编号表
    py -3 -m kb serve                     # MCP stdio 服务
    py -3 -m kb selftest                  # kb 单测
