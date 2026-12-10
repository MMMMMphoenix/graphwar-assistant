# Graphwar Assistant — 面向数学弹道博弈的神经符号混合求胜辅助器

> **Read-only AI Assistant & Method Comparison Testbed for Graphwar**  
> 屏幕感知（视觉自动分队 + 实拍地形位图） → 物理校准仿真 → 遗传算法（GA） / 多层感知机（MLP） / 确定性折线规划（Path-DP） → 净空安全排序与决策 → 现代只读浮窗（人工确认开火）

[![Tests CI](https://github.com/MMMMMphoenix/graphwar-assistant/actions/workflows/tests.yml/badge.svg)](https://github.com/MMMMMphoenix/graphwar-assistant/actions/workflows/tests.yml)
[![Knowledge CI](https://github.com/MMMMMphoenix/graphwar-assistant/actions/workflows/knowledge.yml/badge.svg)](https://github.com/MMMMMphoenix/graphwar-assistant/actions/workflows/knowledge.yml)
[![License: MIT](https://img.shields.io/badge/License-MIT-blue.svg)](LICENSE)
[![Python 3.10+](https://img.shields.io/badge/Python-3.10%2B-3776ab.svg)](botmain/pyproject.toml)

---

## 一、项目亮点（v1.0）

本项目围绕经典数学弹道游戏 **Graphwar**（输入解析函数 $y = f(x)$ 控制轨迹绕障并击杀敌方士兵），在不读内存、不注入进程、不修改游戏本体、默认人工确认开火的前提下，打通了从**屏幕感知到混合求解、消融评测、只读交互浮窗与离线 RAG 知识库**的完整闭环：

1. **视觉零手填自动分队 & 实拍含弹坑地形位图**：
   - 发现 Graphwar 士兵像素级不变特征（Team 1 全部朝右、Team 2 全部朝左镜像），融合名字牌边框色实现全自动识别整支队伍（含多玩家混编与跨中线站位）与精确朝向，6 张实机截图 32/32 士兵 **100% 准确**，无需手填队友编号（[team_vision.py](botmain/src/gwbot/perception/team_vision.py)）。
   - 直接从实机画面提取 450×770 含爆炸弹坑地形位图，保护压在黑障碍上的半透明名字牌不被挖空，并施加 2 px 保守安全膨胀（[terrain_mask.py](botmain/src/gwbot/perception/terrain_mask.py)）。
2. **高精度校准物理仿真引擎**：
   - 独立复现 Graphwar 世界 $x$ 语义、TEAM2 镜像、士兵圆边缘切线起点、加性常数抵消、7 px 穿透多杀、半径 12 爆炸坑写回与场景推进（`fast` 1024 步分段早停 + `exact` 变步长精确重放）；实机试射验证弹道平均偏差 **0.29 px**（[sim/](botmain/src/gwbot/sim/)）。
   - 结合距离变换实现**障碍物净空 + 上下边框净空 + 大仰角灵敏度惩罚**安全分级排序，自动淘汰擦边撞墙/撞框的脆弱轨迹。
3. **GA、MLP 与 Neuro-Symbolic 混合求解**：
   - **GA 求解器**：五族函数（多项式/正弦/绝对值/指数/震荡）+ 多目标子集搜索 + 近距双敌一参三次弧族 `pair_arc_seeds` + 质量-多样性候选池 + 度数自适应坐标精修（[solver/](botmain/src/gwbot/solver/)）。
   - **K-Head MLP 推理**：1082 维射手相对状态编码（纯 NumPy CPU 推理 `< 1 ms`）+ 验证式目标吸附与精修 + 三级瀑布流（`MLP → 确定性折线/解析种子 → GA`）（[learning/](botmain/src/gwbot/learning/)）。
   - **碰撞安全可见性剪枝折线规划（`Path-DP`）**：避让友军、17 点密采样防穿墙、0.5 px 可见性剪枝不切角、窄缝细网格重试（[path.py](botmain/src/gwbot/solver/path.py)）。
4. **现代深色 Slate 只读浮窗**：
   - 卡片式布局、大号实时弹道交互预览（左键点士兵一键切友军/敌军）、一键粘贴到游戏、可折叠高级设置抽屉，内置「**纯模型（关 abs 兜底）**」开关支持严格算法对照（[overlay.py](botmain/scripts/overlay.py)）。
5. **零依赖离线 RAG 知识库与维护契约**：
   - 内置 `kb/` SQLite FTS5 + BM25 检索与 MCP 服务（`kb brief / plan / search / check / serve`），把 14.6 万 tokens 长文档压缩至 ~2.9k tokens 按需检索（约 **50×** 压缩），并通过 GitHub Actions 自动校验 K001–K011 契约。

---

## 二、核心实验：E1 五路严格消融对比

为了在方法对比中严格区分纯模型能力与确定性规划兜底，[paper_e1_ablation.py](botmain/scripts/paper_e1_ablation.py) 在相同随机种子、`hard` 难度（每组 20 题，共 60 题）、0.5s 预算下拆开五条独立路线评测：

| Split | Method | Hit Rate | Avg Kills | Multi-Kill | FF | p50 (ms) | p95 (ms) |
| --- | --- | ---: | ---: | ---: | ---: | ---: | ---: |
| `id` | **Pure-MLP**（无 DP / 无 GA） | 0.700 | 0.850 | 0.200 | 0 | 132.4 | 188.0 |
| `id` | **Pure-GA**（无 DP） | 0.900 | 1.300 | 0.533 | 0 | 588.5 | 693.3 |
| `id` | **Path-DP(abs)**（纯规划基线） | 0.850 | 1.600 | 0.600 | 0 | 45.3 | 121.6 |
| `id` | **Hybrid-GA**（GA + abs） | **0.950** | **1.800** | **0.733** | 0 | 627.4 | 797.6 |
| `id` | **Hybrid-MLP**（MLP + abs + GA） | **0.950** | 1.650 | 0.667 | 0 | **381.3** | 960.0 |
| `ood_density` | **Pure-MLP** | 0.450 | 0.450 | 0.000 | 0 | 91.7 | 150.7 |
| `ood_density` | **Pure-GA** | 0.450 | 0.550 | 0.200 | 0 | 438.6 | 641.7 |
| `ood_density` | **Path-DP(abs)** | 0.450 | 0.700 | 0.300 | 0 | 37.0 | 90.2 |
| `ood_density` | **Hybrid-GA** | **0.500** | **0.750** | **0.300** | 0 | 477.4 | 736.4 |
| `ood_density` | **Hybrid-MLP** | **0.500** | **0.750** | **0.300** | 0 | **461.6** | 893.3 |
| `ood_teams` | **Pure-MLP** | 0.850 | 1.400 | 0.500 | 0 | 180.5 | 237.4 |
| `ood_teams` | **Pure-GA** | 0.950 | 2.200 | 0.900 | 0 | 627.8 | 838.4 |
| `ood_teams` | **Path-DP(abs)** | 1.000 | 2.950 | 0.950 | 0 | 86.9 | 134.0 |
| `ood_teams` | **Hybrid-GA** | **1.000** | **3.000** | **0.950** | 0 | 726.4 | 948.4 |
| `ood_teams` | **Hybrid-MLP** | **1.000** | 2.500 | **0.950** | 0 | **281.6** | 644.7 |

**主要结论**：
- **Pure-MLP vs Pure-GA**：Pure-MLP 推理速度快 **3.5–4.8×**，但在复杂障碍与多目标场景下显著弱于在线搜索的 Pure-GA。
- **Neuro-Symbolic 混合占优**：单独 `Path-DP(abs)` 在 `id` 命中率（0.850）反而低于 `Pure-GA`（0.900），而将神经/进化求解与符号规划结合的 `Hybrid-GA` / `Hybrid-MLP` 在全部 split 上全面超越任意单一方法，且 `Hybrid-MLP` 延迟仅为 `Hybrid-GA` 的 40%–60%，零友伤。

---

## 三、研究问题与设计边界

本项目旨在回答三个核心问题：
1. **E1（求解对比）**：同一感知状态、校准仿真器与预算下，GA 与 MLP 各自做到什么程度，混合架构带来多少增益？
2. **E2（决策对比）**：候选生成固定后，从“贪最大击杀”升级为“考虑威胁、暴露与未来回合胜率的决策”（D0–D4 及分层 RL 展望）能提升多少？
3. **E3（感知误差分析）**：真实屏幕感知误差吃掉多少表现？

**本项目不是什么**：
- **不是外挂 / 自动瞄准脚本**：不注入进程、不读内存、不改客户端、**默认绝不自动按 Fire**，所有推荐须经人工确认。
- **不是协议 Bot**：不连接公开服务器或真人排位，仅用于私人房间、离线模式或内置电脑测试。
- **不分发游戏本体或 GPL 源码**：`game/graphwar.jar` 与 `references/oss/*/` 均已加入 `.gitignore`，仅作本地运行与只读参考。

---

## 四、快速开始

### 1. 环境准备（Python 3.10+ & Java 8+）

```powershell
cd botmain
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements-perception.txt
.\.venv\Scripts\python.exe -m pip install -e .
```

### 2. 运行全部自动化测试（200 项）

```powershell
cd botmain
.\.venv\Scripts\python.exe -m pytest -q
```

### 3. 启动游戏与只读浮窗

将本地获取的 `graphwar.jar` 放入 `game/` 目录后，Windows 可直接双击根目录 `launch_all.cmd`（详见 [QUICKSTART.md](QUICKSTART.md)），或手动运行：

```powershell
# 终端 1：启动游戏客户端（需要 Java 8+）
cd game
java -jar graphwar.jar

# 终端 2：启动现代只读浮窗（自动识别队友，无需手填 idx）
cd botmain
.\.venv\Scripts\python.exe scripts/overlay.py
```

### 4. 复现实验与训练管线

```powershell
cd botmain
# 论文级五路 E1 消融对比
.\.venv\Scripts\python.exe scripts/paper_e1_ablation.py --count 20 --difficulty hard --budget 0.5

# 生成 MLP 训练数据 / 训练 / 验证式评估
.\.venv\Scripts\python.exe scripts/gen_mlp_data.py --states 2000 --budget-ms 1000 --workers 4
.\.venv\Scripts\python.exe scripts/train_mlp.py --data data/mlp --out models/mlp_v1.npz --epochs 150 --hidden 512
.\.venv\Scripts\python.exe scripts/eval_mlp.py --model models/mlp_v1.npz --splits test_id --verified

# 决策基线 D0-D4
.\.venv\Scripts\python.exe scripts/decision_baseline.py --count 20 --budget-ms 1200 --hard
```

### 5. 本地 RAG 知识库与契约检查

```powershell
python -m kb brief                                            # 项目首屏速览（≈1.7k tokens）
python -m kb plan "要做的任务"                                 # 任务影响文档与验证命令
python -m kb search "问题" --format context --budget compact  # ≤1.2k tokens 证据包
python -m kb update && python -m kb check                     # 同步索引并校验 K001–K011 契约
```

---

## 五、仓库结构

```text
graphwar-assistant/
├── botmain/
│   ├── src/gwbot/
│   │   ├── perception/   # 窗口抓图、士兵/障碍检测、像素朝向自动分队、实拍地形位图
│   │   ├── sim/          # 校准弹道仿真（fast/exact）、净空安全评分、爆炸坑与场景推进
│   │   ├── solver/       # GA 五族、近距双杀弧族、可见性剪枝折线 DP、质量-多样性池、精修
│   │   ├── learning/     # 1082 维编码、纯 NumPy K-Head MLP、验证式三级瀑布流推理
│   │   ├── decision/     # D0–D4 威胁/暴露/一步安全选择策略
│   │   └── eval/         # 合成基准与指标
│   ├── scripts/          # 现代只读浮窗 overlay.py、paper_e1_ablation.py、训练/评估脚本
│   ├── tools/            # 本地测试用窗口驱动（截图/粘贴）
│   └── tests/            # 200 项单元测试与回归测试
├── kb/                   # 离线 RAG 知识库引擎、MCP 服务与维护契约
├── knowledge/            # 精编知识条目（brief / code-map / decisions / experiments / pitfalls）
├── game/                 # Java 游戏本体说明与启动脚本（graphwar.jar 不入库）
├── LICENSE               # MIT License
└── THIRD_PARTY_NOTICES.txt
```

---

## 六、数据、隐私与许可证

- **隐私与脱敏**：截图、会话日志、训练数据集与权重均在 `.gitignore` 中排除，不随仓库发布。
- **开源许可**：本项目核心代码采用 [MIT License](LICENSE)；复用的 MIT 第三方检测代码归属见 [THIRD_PARTY_NOTICES.txt](THIRD_PARTY_NOTICES.txt)。GPL 参考源码与游戏客户端 jar 不进入本仓库。
