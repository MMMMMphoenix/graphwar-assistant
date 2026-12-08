# 项目速览（agent 首屏）

> 状态：canonical · 负责人：technical_writer · 最近复核：2026-12-08
> 维护契约：kb/CONTRACT.md

**先读这一页，再按需检索。** 本文件把开局需要的事实压缩到约 1.7k tokens（保守估算）；`HANDOVER.md`（85k 字符）、`PROJECT_PLAN_V2.md`（73k 字符）和蓝图只用于查证具体细节，不要整篇读入上下文。

## 一句话

Graphwar 求胜辅助器：截取真实 Java 客户端画面 → 识别士兵/障碍 → 校准仿真预测弹道 → 用 GA 或 MLP 生成候选函数 → 决策层挑选 → 人在浮窗确认后开火。不修改游戏、不读内存、不做协议 bot，默认人工确认开火，只在自己房间/离线/内置机器人环境使用。（来源：`README.md` 开头与「不是什么」）

当前版本 0.9（2026-11-01）。项目要回答三个问题：同一感知状态与预算下 GA 和 MLP 各做到什么程度（E1）；把“看到能杀就杀”换成“为胜率决策”能提高多少（E2）；感知误差吃掉多少胜率（E3）。（来源：`README.md`「这个项目要回答的问题」）

## 当前进度（2026-11-01 口径）

- 工程主链路已打通：感知、校准仿真、GA 四族 + 折线候选、地形改造候选、MLP 验证式推理、实机只读浮窗、D0–D4 选择基线、正式 hard E1、188 项测试通过。（来源：`HANDOVER.md` 第二节、第三十四节；`README.md`「当前状态」）
- 完成度估计：按 12 周企划约 **50%–55%**；可自动化工程部分约 80%–85%，剩余主要是人工数据、真实环境验收、研究实验和发布。（来源：`HANDOVER.md` 第三十四节）
- 下一步顺序：① 人工修正 6 张感知模板并扩到 300 张、≥100 次真实试射；② 生成 2 万状态数据集并补 `test_ood_perception`；③ 对手联赛与回合推进，把选择基线升级成胜率；④ 正式 E1/E2/E3 与消融；⑤ LICENSE、提交推送、干净环境复现。（来源：`HANDOVER.md` 第三十四节）

## 数字口径（最容易误读）

- 合成标准集命中率 **1.000 是“保证有清空通道”的上限**，不是实机命中率；正式 hard E1 的可解上限是 id 0.70 / ood_density 0.30 / ood_teams 0.90。（来源：`README.md`「当前数字」；`HANDOVER.md` 第三十三节）
- MLP 验证式推理（目标点吸附 + 精修 + exact 排序）在合成四份 split 上 top-1 1.000 也是上限；真实保存帧上 MLP 单独 4/6，接 GA 兜底 6/6。（来源：`HANDOVER.md` 第二十五、二十八节）
- 决策闸门：加权 + 多样候选池后 D3−D1 的 threat_ratio 仅 **+0.025**，低于企划 +0.030，按规则暂停深度决策，D5a MCTS / D5b RL 不启动。（来源：`HANDOVER.md` 第三十二、三十四节）
- 实机验证仍很少：真实试射个位数，目标是 100–200 次；TEAM2 镜像、障碍命中、多杀、地形写回后的回合推进仍未验证。（来源：`HANDOVER.md` 第三十四节）
- 测试数 188 是 2026-11-01 文档口径；改代码后以实际 pytest 结果为准。（来源：`HANDOVER.md` 第三十四节）

## 模块与入口（详见 `knowledge/code-map.md`）

- `botmain/src/gwbot/perception`：截图、检测、状态适配、名字牌分组、基准工具
- `botmain/src/gwbot/sim`：校准弹道、地形位图、爆炸坑、场景推进（fast/exact）
- `botmain/src/gwbot/solver`：GA、函数族、种子、候选池、精修、折线、地形候选；入口 `solve_shots(ctx, SolveConfig(...))`
- `botmain/src/gwbot/eval`：合成基准状态与指标
- `botmain/src/gwbot/learning`：MLP 编码/数据/模型/验证式推理/GA 兜底
- `botmain/src/gwbot/decision`：D0–D4 策略、威胁/暴露/一步安全
- `botmain/scripts`：探针、演示、数据生成、训练评估、E1、决策基线、浮窗 `overlay.py`、推荐 `recommend.py`
- `botmain/tools/game_window.py`：测试用点击/粘贴/截图
- `kb/`：本知识库引擎与维护契约；`knowledge/`：精编条目

## 最容易踩的坑（完整清单见 `knowledge/known-pitfalls.md`）

- 表达式里的 `x` 是**世界 x**，不是相对射手距离；输出必须用 `F(x - x_shooter_facing)`（`expression_at`）。（来源：`HANDOVER.md` 第六、八节）
- 本机默认 Python 2.7；命令一律用 `py -3`（3.10+）。（来源：`HANDOVER.md` 第四、八节）
- 截图坐标是 AWT 逻辑坐标，输入时要按系统缩放 1.5 换算成物理屏幕坐标；中文输入法会吞字母，公式必须用剪贴板 paste。（来源：`HANDOVER.md` 第四、五、八节）
- 射手检测中心有系统性 y 偏差（实测约 −4.76 px，红圈校正；不要直接拿检测中心进仿真）。（来源：`HANDOVER.md` 第二十九节）
- 本机客户端常只打一回合就结束（名单里 Team 2 空着）；要用大厅换边按钮把电脑玩家换到 Team 2。（来源：`HANDOVER.md` 第八节）
- 合成 100% ≠ 实机；决策指标 threat_ratio ≠ 胜率；真实帧回归默认把队友当敌人，只能当回归检查。（来源：`knowledge/known-pitfalls.md` 第六、七节）
- 截图、会话日志可能含玩家名字，数据集/模型/debug/游戏 jar 不进版本库。（来源：`README.md` 数据与隐私；`HANDOVER.md` 第九节）

## Agent 工作流（token 预算）

1. 开局：`py -3 -m kb brief`（本页）→ `py -3 -m kb plan "你的任务"`（必改文档 + 验证命令）。
2. 需要项目事实：`py -3 -m kb search "问题" --format context --budget compact`（≤1200 tokens，带 `path:line` 引用）；不够再升 `normal`。
3. 只在需要完整片段时：`py -3 -m kb open <path> --start N --end N`；不要整读长文档。
4. 改完代码/文档：`py -3 -m kb update && py -3 -m kb check && py -3 -m kb review --id <受影响条目>`，并跑相关 pytest。
5. 维护契约（谁负责、复核周期、触发矩阵、K001–K011 规则）见 `kb/CONTRACT.md`；卡住时看 `knowledge/agent-playbook.md`。

## 什么时候必须读原文

- 精确数字/实验表：用 `kb search` 命中后 `kb open` 对应行（`HANDOVER.md` 第 17–34 节是历史快照）。
- 接手/交接：`HANDOVER.md` 第二节（当前进度）和第三十四节（完成度与阻塞项）。
- 改契约或知识库：`kb/CONTRACT.md` 全文；改算法：`PROJECT_PLAN_V2.md` 对应章节。

## 证据

- `README.md`（定位、当前状态、当前数字、不是什么）
- `HANDOVER.md`（第二、四、五、六、八、九、二十五、二十八、二十九、三十二、三十三、三十四节）
- `knowledge/code-map.md`（模块与入口的压缩版）
- `knowledge/known-pitfalls.md`（坑的完整清单）
- `kb/CONTRACT.md`（维护契约）
