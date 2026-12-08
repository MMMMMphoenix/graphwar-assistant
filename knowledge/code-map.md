# 代码地图（模块与入口）

> 状态：canonical · 负责人：technical_writer · 最近复核：2026-12-08
> 维护契约：kb/CONTRACT.md

按“我要改什么 → 去哪里”使用；找具体函数时先 `kb search "符号名"`，不要逐文件读。

## 顶层目录

- `game/`：Java 游戏本体与启动脚本；`game/graphwar.jar` 只留本地、不提交（SHA-256 b44c5f9b…a5111，607525 字节）。（来源：`README.md` 游戏本体；`game/README.txt`）
- `botmain/`：全部辅助器代码；包名 `gwbot`，`py -3 -m pytest -q` 在 `botmain` 下运行。（来源：`botmain/README.txt`）
- `botmain` 下的 data / debug / models：截图、日志、数据集、模型，生成物，不进版本库。（来源：`README.md` 数据与隐私；`.gitignore`）
- `references/oss/`：第三方参考源码，本地只读；只提交 `README.txt`、`MANIFEST.txt`、`.gitignore`。（来源：`references/oss/README.txt`）
- `kb/`：知识库引擎 + 维护契约；`knowledge/`：精编知识条目；`.kb/`：生成的索引，gitignore。（来源：`kb/README.md`）

## botmain/src/gwbot（按目录）

| 模块 | 职责 | 关键文件/入口 | 对应测试 |
| --- | --- | --- | --- |
| `perception/` | 截图、坐标区/十字检测、士兵与障碍检测、状态适配、名字牌颜色分组、基准度量 | `window_capture.py`、`state.py`、`name_tags.py`、`benchmark.py`；vendor 复用 MIT 检测器 | `botmain/tests/test_perception_*.py` |
| `sim/` | 校准弹道、命中/地形规则、爆炸坑、场景推进 | `context.py`（`ShotContext`）、`trajectory.py`、`engine.py`（`advance`）、`terrain.py` | `botmain/tests/test_sim_trajectory.py`、`botmain/tests/test_engine.py` |
| `solver/` | GA 求解：函数族、种子、子集、候选池、硬约束、精修、折线、地形候选 | `solve.py`（`solve_shots`、`SolveConfig`）、`ga.py`、`families.py`、`seeds.py`、`refine.py`、`path.py`、`terrain_shot.py` | `botmain/tests/test_solver_*.py`、`botmain/tests/test_terrain_shot.py` |
| `eval/` | 合成基准状态（id/ood_density/ood_teams）、hard 难度、指标 | `benchmark.py`、`metrics.py` | 由 `test_solver_v2.py` 等间接覆盖 |
| `learning/` | MLP 编码、数据生成、K 头模型、曲线损失、验证式推理、GA 兜底 | `encoding.py`、`dataset.py`、`mlp.py`、`infer.py`、`evaluate.py`、`tensors.py` | `botmain/tests/test_learning_*.py` |
| `decision/` | D0–D4 选择策略、威胁/暴露/一步安全风险 | `policies.py` | `botmain/tests/test_decision_policies.py` |

（来源：`HANDOVER.md` 第三节；`botmain/src/gwbot/*/README.txt`）

## botmain/scripts（入口脚本）

- 感知：`perception_probe.py`（单图/窗口分析）、`perception_stability.py`（红圈偏差）、`perception_benchmark.py`（template/evaluate/synthetic）。
- 求解/决策实验：`ga_demo.py`、`eval_ga.py`、`e1_compare.py`、`decision_baseline.py`、`eval_real_frames.py`。
- MLP 链路：`gen_mlp_data.py`、`check_mlp_data.py`、`spotcheck_mlp_data.py`、`train_mlp.py`、`eval_mlp.py`、`dagger_labels.py`。
- 实机：`overlay.py`（只读浮窗，日常用）、`recommend.py`（终端推荐，只推荐不开火）。
- 工具：`botmain/tools/game_window.py`（info/shot/click/paste，测试摆局用）。

（来源：`HANDOVER.md` 第三、四节；`README.md` 快速开始）

## 常用命令（在 botmain 下，除非另注）

- 全量测试：`py -3 -m pytest -q`（文档口径 188 passed，以实际为准）。
- 合成基准：`py -3 scripts/eval_ga.py --split all --count 20 --budget-ms 2000`。
- 方法对比：`py -3 scripts/e1_compare.py --splits id,ood_density,ood_teams --count 10 --budgets 250,500,1000,2000 --hard`。
- 决策基线：`py -3 scripts/decision_baseline.py --count 20 --budget-ms 1200 --top-k 4 --pool-runs 3 --hard --weight-pattern 1,2,3 --response-budget-ms 150`。
- 浮窗：`py -3 scripts/overlay.py --team 1,2,3,4,6,7`；终端推荐：`py -3 scripts/recommend.py --solo`。
- 知识库（仓库根）：`py -3 -m kb brief`、`py -3 -m kb plan "任务"`、`py -3 -m kb search "问题" --budget compact`、`py -3 -m kb update && py -3 -m kb check`。

（来源：`README.md` 快速开始；`HANDOVER.md` 第四节）

## kb/ 与 knowledge/

- `kb/cli.py`：命令入口；`kb/search.py`：BM25 检索与上下文包；`kb/agent.py`：brief/map/plan/savings；`kb/contract.py`：K001–K011 检查；`kb/mcp.py`：MCP 工具服务；`kb/store.py`：SQLite 索引；`kb/config.json`：语料与预算配置；`kb/MANIFEST.json`：条目登记。
- 知识条目：`knowledge/brief.md`（本类首屏）、`code-map.md`（本页）、`glossary.md`、`known-pitfalls.md`、`verified-facts.md`、`decisions.md`、`experiments.md`、`agent-playbook.md`。

## 找代码的示例查询

- `kb search "solve_shots 入口"` → `botmain/src/gwbot/solver/README.txt`、`botmain/src/gwbot/solver/solve.py`
- `kb search "名字牌颜色分组"` → `botmain/src/gwbot/perception/name_tags.py`、`botmain/scripts/overlay.py`
- `kb search "advance 地形写回"` → `botmain/src/gwbot/sim/engine.py`、`botmain/src/gwbot/sim/README.txt`
- `kb search "验证式推理 infer"` → `botmain/src/gwbot/learning/infer.py`、`botmain/src/gwbot/learning/README.txt`

## 证据

- `README.md`（目录、快速开始）
- `HANDOVER.md`（第三、四节）
- `botmain/README.txt`
- `botmain/src/gwbot/perception/README.txt`
- `botmain/src/gwbot/sim/README.txt`
- `botmain/src/gwbot/solver/README.txt`
- `botmain/src/gwbot/learning/README.txt`
- `botmain/src/gwbot/decision/README.txt`
- `kb/README.md`
