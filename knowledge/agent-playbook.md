# Agent 使用手册（token 预算版）

> 状态：canonical · 负责人：technical_writer · 最近复核：2026-12-08
> 维护契约：kb/CONTRACT.md

目标：**用最小上下文完成开发**。项目长文档（`HANDOVER.md` 85k 字符、企划 73k、蓝图 32k）整读约 15 万 tokens，会把上下文挤爆并导致指令遵循变差。默认流程是先取压缩事实，只在必要时读原文。

## 一、开局三步（约 2–4k tokens）

    py -3 -m kb brief                                      # 项目速览：现状/口径/入口/坑（≈1.7k tokens）
    py -3 -m kb plan "这次要做的任务"                       # 任务类型、必改文档、验证命令、最小证据
    py -3 -m kb search "还缺的事实" --format context --budget compact   # ≤1.2k tokens，带 path:line

- `kb brief` 是每次新会话/压缩后的重锚点，比依赖被压缩的记忆可靠。
- `kb plan` 的任务描述用自然语言即可（中文/英文都行），会匹配 `kb/playbooks.json` 里最接近的任务类型；没匹配上会给通用流程。
- 只有在 `brief / plan / search` 都给不出所需细节时，才 `kb open <path> --start N --end N` 打开原文行区间。

## 二、检索预算

| 预算 | top_k | 上限 tokens | 用途 |
| --- | --- | --- | --- |
| `tiny` | 3 | 600 | 快速确认一个符号/一条命令 |
| `compact` | 5 | 1200 | **默认**：一般事实与实现细节 |
| `normal` | 8 | 2400 | compact 不够、问题跨多个模块时 |
| `deep` | 12 | 4800 | 需要横向对比或长清单时（尽量少用） |

- 单次检索默认 `--budget compact`；升级前先换关键词，而不是直接加预算。
- 上下文包只给片段和引用；需要完整段落再用 `kb open`，按行取，不要整文件读。
- token 数是保守估算（见 `kb/tokens.py`）：实际模型开销只会更小。
- 对比一下：`kb savings` 会打印“整读核心文档 vs brief + 一次 compact 检索”的估算差距（当前约 50×）。

## 三、事实优先级

冲突时按以下顺序采信（来源：`kb/CONTRACT.md` 第二节）：

1. 当前代码与通过的测试；
2. canonical 文档（README、HANDOVER、企划、蓝图、契约）；
3. `knowledge/` 精编条目（brief / code-map / glossary / pitfalls / facts / decisions / experiments）；
4. 模块 README 与 reference 文档；
5. HANDOVER 里标注“历史”的旧快照只能当历史。

数字必须带口径（合成/实机/上限/负结果）。合成 100% 不是实机命中率，threat_ratio 不是胜率。

## 四、改完代码/文档的闭环

    py -3 -m kb update                    # 索引同步
    py -3 -m kb check                     # 契约检查（CI 用 --strict）
    py -3 -m kb review --id <受影响条目>   # 复核后刷新日期与内容指纹

并按 `kb plan` 给出的验证命令跑测试。触发矩阵完整版在 `kb/CONTRACT.md` 第五节（T1–T11），记住高频几条：

- 改行为/接口 → 模块 README + HANDOVER 对应节（+ 必要时 knowledge 条目）；
- 改命令 → README 快速开始 + HANDOVER 第四节，并实际跑一遍；
- 改实验数字 → README 当前数字 + HANDOVER + `knowledge/experiments.md`，带日期和口径；
- 踩新坑 → `knowledge/known-pitfalls.md` + 模块 README；
- 改知识库/契约 → `kb/CONTRACT.md`、`kb/README.md`，按 T6 提升版本号；
- 新增 canonical 文档 → `kb add` 登记 + `sources` / `required_globs` + `kb review`。

## 五、不要做的事

- 不要把整读 `HANDOVER.md` / `PROJECT_PLAN_V2.md` / `PROJECT_BLUEPRINT.md` 当默认流程；需要精确章节时先检索再按行打开。
- 不要为了“保险”一次拉 `deep` 预算；先换关键词，或用 `--kind` / `--path` 缩小范围。
- 不要修改 `.kb/` 索引或手改 `reviewed_sha256`；复核只能走 `kb review`。
- 不要把截图、数据、模型、debug 输出、jar、第三方源码提交进版本库（K009）。
- 不要在知识条目里写没有来源的结论；不确定的标「（未验证）」。

## 六、MCP 工具（agent 客户端）

    py -3 -m kb serve

| 工具 | 用途 |
| --- | --- |
| `kb_brief` | 开局第一调：项目速览（≈1.7k tokens） |
| `kb_plan` | 任务剧本：必改文档 + 验证命令 + 最小证据 |
| `kb_map` | 模块/入口地图 |
| `kb_search` | 预算化检索（默认 compact） |
| `kb_open` | 打开索引内文件行区间 |
| `kb_status` | 索引状态与是否同步 |
| `kb_check` | 契约检查结果 |

配置示例见 `kb/README.md`；MCP 客户端侧建议先调 `kb_brief`，再调 `kb_plan`，最后按需 `kb_search`。

## 七、卡住时

- 索引可能过期：`py -3 -m kb stats` 看“索引与语料同步”，必要时 `kb update`。
- 检索不到：换同义词/代码符号，或 `--budget normal`；仍不行再 `--format table` 看命中路径。
- 契约报 K004：确认内容正确后 `kb review --id <id>`；不要降级检查规则。
- 需要完整交接：读 `HANDOVER.md` 第二节 + 第三十四节（这是文档里唯一建议整体读的两节）。

## 证据

- `knowledge/brief.md`（首屏事实压缩）
- `knowledge/code-map.md`（模块与入口）
- `kb/CONTRACT.md`（所有权、复核、触发矩阵、K001–K011）
- `kb/README.md`（命令、预算、MCP 配置）
- `kb/config.json`（预算与 agent 路径配置）
- `HANDOVER.md`（第二、四节与第三十四节）
