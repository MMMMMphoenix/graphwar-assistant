# 知识条目编写规范

> 状态：canonical · 负责人：technical_writer · 最近复核：2026-12-07
> 维护契约：kb/CONTRACT.md

本目录是 Graphwar 辅助器项目的**精编知识条目**，是 RAG 知识库的第二层：第一层是 `kb/` 索引的原始文档和代码，本层的每一篇都把散落在 `HANDOVER.md`、模块 README、README 里的结论压缩成可检索、可引用、可复核的短条目。

本文件本身也遵守同一套规范，并通过 `py -3 -m kb check` 的 K006 规则检查。

## 一、什么时候新增条目

- 一个问题在多个文档里各说一半，或答案需要跨 3 个以上文件才能拼出来；
- 一个结论/数字/坑会反复被问到，但原文埋得很深；
- 一次设计决定、一次负结果、一条验收口径值得长期保留；
- 不新增的情况：原始文档已经讲清楚、且一次检索就能命中——直接引用原文，不要复制成第二份真值。

新增前先检索旧条目和原文：

    py -3 -m kb search "要写进条目的问题" --top-k 8
    py -3 -m kb search "要写进条目的问题" --format context --max-chars 6000

## 二、固定格式

每个 `knowledge/*.md` 必须满足：

1. 第一行是一级标题：`# 标题`；
2. 标题下有一段状态行（约定，不参与机器校验）：
   `> 状态：canonical · 负责人：technical_writer · 最近复核：YYYY-MM-DD`；
3. 正文按 `##` 分节，一节一个主题；每条事实尽量一行，术语密度高、便于检索；
4. 每条包含事实、数字、日期或结论的要点，都带来源标注：
   `（来源：`路径` 第X节）`；路径用反引号，仓库内的文档/代码路径必须真实存在（模型、截图等生成物与命令行示例除外）；
5. 正文至少出现一次「来源：」或「证据：」；
6. 文件末尾必须有 `## 证据` 小节，列出本篇用到的源文件路径；
7. 不允许出现 `kb/config.json` 里 `knowledge_forbidden_markers` 列出的禁用词；
8. 区分**已验证 / 未验证 / 负结果 / 上限口径**；文档没验证的结论要标「（未验证）」，不能写成事实。

示例：

    ## 示例：决策闸门
    - **闸门数值**：加权决策基线后 D3−D1 的 threat_ratio 只有 +0.025，低于企划 +0.030，按规则暂停深度决策。（来源：`HANDOVER.md` 第三十二节）

## 三、内容边界

- 只写仓库里能查到依据的事实；拿不准的写成「待确认」并注明依据，不猜。
- 一个条目只回答一类问题；超过约 180 行就拆成新文件。
- 不复制大段原文，不做整篇文档的摘要搬运。
- 不写会过期的“当前进度”式流水账；进度只保留关键节点，并带日期与来源。
- 数字必须带口径（合成/实机/上限/负结果）和日期，禁止把合成 100% 写成实机命中率。

## 四、新增与复核流程

    # 1. 新建 knowledge/xxx.md，按上面的格式写内容
    # 2. 在 MANIFEST 登记（owner 用 technical_writer）
    py -3 -m kb add --path knowledge/xxx.md --title "标题" --summary "一句话说明" \
        --owner technical_writer --kind knowledge --status canonical \
        --tags "关键词1,关键词2" --review-interval-days 90
    # 3. 复核后记录日期与内容指纹
    py -3 -m kb review --id xxx
    # 4. 刷新索引并检查契约
    py -3 -m kb update
    py -3 -m kb check

## 五、谁负责

- 文档负责人：`technical_writer`（见 `kb/config.json` 的 owners 负责人清单）。
- 技术事实由 `architect` / `backend_developer` 提供并在 PR 里复核；`qa_engineer` 负责验证数字。
- 覆盖与复核时效由 `kb/CONTRACT.md` 定义，`kb check` 强制执行；条目内容在复核后变化会被 K004 标记，必须重新 `kb review`。

## 证据

- `kb/CONTRACT.md`（维护契约与 K006 规则；角色定义见第三节）
- `kb/MANIFEST.json`（条目登记与复核指纹）
- `kb/config.json`（owners 负责人清单与契约检查的机器配置）
- `HANDOVER.md` 第276行指出“每一步要改的文档”，本目录是该规则在知识层的落地
