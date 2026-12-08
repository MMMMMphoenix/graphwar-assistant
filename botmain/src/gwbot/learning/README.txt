LEARNING：MLP 状态编码和 GA 监督数据

日期：2026-10-31
对应企划：PROJECT_PLAN_V2.md 的 5.12、5.13、9.8、9.10；工程蓝图 2.x 的 learning 层

这是什么

gwbot.learning 负责 MLP 路线的数据侧，目前有两块：

encoding.py   把一份 ShotContext 或一行 JSONL 状态编码成 relative-32x32-v1 输入向量。
dataset.py    用校准仿真器生成基准状态，用 solve_shots 打标签，按 9.8 的 JSONL 格式写分片、manifest 和失败集。
quality.py    重新读取已写出的 JSONL，重建 ShotContext，重放每条标签，并统计重复状态、家族/复杂度分布和失败原因。
tensors.py    把 JSONL 记录堆成训练张量：输入、目标掩码、K 组家族的 one-hot 下标、K 组归一化参数和参数掩码。
mlp.py        K 头 MLP 的前向、WTA 损失、手写反向传播、Adam 训练、模型卡保存/加载和候选解码。
curves.py     可选的曲线级辅助损失：把候选和标签弹道在固定的若干前向距离上比较，并提供解析雅可比。
param_stats.py 按数据分布估计的参数归一化常数（中位数中心、p90 绝对偏差半宽），mlp 和 curves 共用。
evaluate.py   把网络输出的候选送进 exact 仿真器，统计 top-1/top-K 命中率、友伤、家族一致性和推理延迟。
infer.py      验证式推理：MLP 提案 → 坐标精修（可选）→ exact 重放 → 排序；K 个全灭时可接 solve_shots 兜底。

还没有实现：DAgger、候选先验/排序器、价值网络、与决策层的连接。当前主线是行为克隆、验证式推理和分布内/分布外评估。

输入编码 relative-32x32-v1

所有位置都用射手朝向坐标，单位是世界单位。dx 沿开火方向为正（TEAM2 的 dx 已经乘过 facing，所以同一局面在两边编码相同），dy 向上为正。这不是屏幕像素坐标，也不是全局世界坐标。

输入共 1082 维，分成三段：

1. 目标特征 8 乘 6 共 48 维。前方目标先排（按 dx 从小到大），背后目标排在最后（按距离），最多八个；超过八个时优先保留本回合打得到的前方目标，不足补零，target_mask 记录哪些槽位有效。每个目标六个特征：dx、dy、是否存活、队伍（1 敌人，0 友军）、是否被地形遮挡、到最近地形表面的距离。位置分别除以 50 和 30，距离除以 25 后截断到 1。遮挡用射击原点到目标的线段与障碍圆求交计算；没有地形时距离特征为 1。

2. 地形栅格 32 乘 32 共 1024 维。窗口从射手位置（dx=0）到前方平面边缘（dx=25-x_shooter），纵向覆盖画布 [-15,15] 减去射手 y。第 0 行是画布上方。每格用 4 乘 4 子采样判断是否被障碍圆覆盖。企划 5.13 写的是“以射手为中心”，这里改成前向窗口，因为弹道只向前走，居中窗口会漏掉射手靠近自己边缘时的可达区域。5.13 提到的“到最近地形边缘的距离”栅格通道没有放进第一版，否则维度翻倍；要做必须同时升级 grid_version。

3. 全局特征 10 维：回合/20、存活敌人/8、存活友军/8、目标总数/8、函数模式（normal=1，differential=0）、时间预算/5 秒、射手世界 x/25、射手世界 y/15、障碍数/32、朝向（+1/-1）。

归一化常数写在 CANVAS 里，生成 manifest 时一并记录。推理必须用同一套常数，不能按当前局面重新归一化。

ShotContext.terrain_mask 目前不参与编码：栅格只读障碍圆。爆炸后的位图地形编码要等感知位图接入后再补，并同样升级 grid_version。

JSONL 记录格式

一行一个状态，字段按 9.8，并补了几个编码必需项：

    {
      "state_id": "train-0000-11000033000",
      "map_seed": 11000033000,
      "split": "train",
      "source": "simulator",
      "turn": 0,
      "canvas": {"xmin": -25.0, "xmax": 25.0, "ymin": -15.0, "ymax": 15.0},
      "shooter": {"x": -10.316992, "y": -2.488846},
      "facing": 1,
      "function_mode": "normal",
      "time_budget_s": 1.0,
      "targets": [{"dx": 13.508348, "dy": 6.432814, "team": 1,
                   "alive": true, "occluded": false}, ...],
      "obstacles": [{"dx": 4.0, "dy": -5.0, "r": 2.1}, ...],
      "grid_version": "relative-32x32-v1",
      "labels": [
        {"family": "poly", "params": [0.47621],
         "expression": "0.47621*(x + 10.31699)",
         "hit_set": [0], "kill_count": 1, "complexity": 2, "ga_time_ms": 143},
        ...
      ]
    }

约定：

shooter.x 是朝向世界坐标（游戏里表达式用的 x 轴，TEAM2 已镜像），不是截图像素；targets/obstacles 的 dx/dy 都以射手为原点、facing 为前向。team 1 表示可击杀敌人，0 表示友军。occluded 表示射手到目标的直线被地形挡住。

labels 只保留至少击杀一个敌人的合法候选，按 (-kill_count, complexity, 文本长度, 文本) 排序后取前 K。hit_set 是 targets 列表里的下标，不区分队伍；生成时 solve_shots 已过滤友伤，所以当前样本里都是敌人。params 是函数族的原始参数，不是表达式文本解析结果。ga_time_ms 是整个状态的求解耗时，同一状态的所有标签相同。

每个标签在写入前都用 exact 仿真器重放：把世界表达式 G(x) 还原成射手相对曲线 F(t)=G(x_shooter+t)，比较命中集合。不一致的标签丢弃并计入 mismatch；如果整条状态没有剩余标签，就写入 failed 而不是主集。

K 头 MLP（mlp.py）

第一版按企划 5.12/5.14 做行为克隆：输入 1082 维向量，接两层 ReLU 隐藏层（默认 256），输出 K 个头；每个头同时给出四族分类概率（softmax）和五个归一化参数。K 默认 5，与 top-K 标签对齐。

注意函数族：GA 现在默认多了一个复合族 ripple（二次趋势 + 小正弦，见 solver/README.txt），但 MLP 的输出布局仍固定为 poly/sin/abs/exp 四族。dataset.py 生成标签时显式传 LEGACY_FAMILIES，避免写出模型没有家族下标的 ripple 标签；否则 tensors.FAMILY_INDEX 会直接 KeyError。因此 MLP 目前不会原生输出复合函数，浮窗的“震荡增强”是在推理后对 MLP 提案做小正弦变体并 exact 复核。要原生支持 ripple，需要把 FAMILY_NAMES 扩到五族、重写 curves.py 的 ripple 前向/雅可比、重新生成含 ripple 标签的数据并重训；在 v1+refine 还没有稳定迁移到实机之前，不建议先付这笔成本。

参数归一化用训练标签的分布统计（param_stats.py）：每个家族每一维的中心取中位数，半宽取绝对偏差的 90 分位，norm=(value-center)/half_range。最初按 PARAM_BOUNDS 归一化，poly 用 ±8，但标签的多项式系数集中在 ±1.4 附近，网络把大部分精度花在了标签从不出现的范围上；改成数据分布后 test_id top-5 从 24% 升到 28.7%。推理时用“预测出来的家族”的中心和半宽反归一化，raw 先裁剪到 [-1,1]，再调用 solver.families.repair 裁剪到合法边界。sin/abs/exp 的参数个数固定；poly 的阶数不单独预测，解码固定用五阶，所以训练时 poly 的五个维度全部参与回归，标签里不足五阶的系数以 0 为目标。这一点在 tensors.py 的 param_mask 里体现。

损失是 WTA：对每条标签，在 K 个头里选“家族交叉熵 + 参数 Huber + 曲线 Huber”最小的那个头。参数项和曲线项只在头的预测家族等于标签家族时计入，家族错的头只付分类损失（企划 5.14）。每批按标签数归一化。反向传播是手写的 numpy 实现，没有 torch 依赖；tests/test_learning_mlp.py 用中心差分逐参数校验梯度。优化器 Adam，权重衰减只作用于权重矩阵。

曲线级辅助损失（curves.py，MLPConfig.curve_weight，0 表示关闭）是为命中精度加的。参数 Huber 的误差和实际脱靶像素不成比例：同量的系数误差在近距离可能只差一两像素，在远距离可能差几十像素；而且两个都能命中的解在参数空间里可能相距很远。曲线项把射手相对曲线在 18 个前向距离（0.5 到 40 世界单位）上的竖直偏移和标签曲线比较，Huber delta 0.5 世界单位，只比较标签曲线仍位于画布内的样本。预测曲线由网络输出的归一化参数解析求值，梯度通过解析雅可比回传。远距离高次项的雅可比很大，会在共享隐层里淹没家族分类，因此每个雅可比元素截断到 ±50，预测曲线本身截断到 ±20；中心差分测试只在校验点未触发截断时精确。train_mlp.py 默认 --curve-weight 0.0（旧目标，可复现 v1）；v4 实验用 0.1，并可用 --init 从已有模型 warm start。

模型保存为 .npz（权重 + JSON 模型卡），模型卡记录 config、编码版本、家族顺序和归一化常数；推理必须用同一张卡。训练报告写到同名 .report.json。模型和数据集都在 .gitignore 里，不进版本库。

评估（evaluate.py）

网络输出的 K 个候选全部经过 repair 和 exact 仿真，不信任网络本身。报告：top-1 命中率（第一个候选至少击杀一个敌人）、top-K 命中率、友伤率、top-1/最佳击杀数、top-1 家族是否落在该状态的 GA 标签家族集合里、单状态前向延迟。top-K 命中率是 MLP 路线的关键指标，因为决策层可以在 K 个候选中再选。

当前结果（2026-10-31，本机）

数据集：data/mlp 共 2200 个状态、10962 条标签，0 失败。train 1400、val 300、test_id 300、test_ood_density 100、test_ood_teams 100。标签家族 poly 8229、sin 2063、exp 583、abs 87；复杂度 2/3/4 分别 2540/5555/2867；每个状态大多 5 条标签；目标数 1 到 9（队伍规模偏移集出现 9 人），障碍数 3 到 28。check_mlp_data.py 全量 2200 条 0 问题、0 重复、0 失败；spotcheck_mlp_data.py 抽 100 条、495 条标签，全部 exact 重放一致。

v1 基线模型：hidden 512、heads 5、150 epoch、batch 64、lr 0.001、seed 0；训练 1400 状态 6981 条标签。train_loss 0.044、val_loss 0.123、家族准确率 1.000。模型约 6.5 MB。

v1 基线评估（每状态 5 个候选，全部 exact 仿真）：

    split              top-1   top-5   友伤率   平均最佳击杀   家族一致   前向
    val                0.057   0.323   0.100    0.34          0.987      1.3 ms
    test_id            0.057   0.330   0.087    0.35          0.983      0.9 ms
    test_ood_density   0.030   0.310   0.110    0.31          0.970      1.0 ms
    test_ood_teams     0.120   0.520   0.190    0.57          0.990      1.4 ms

解释：管线是通的，家族分类几乎全对，但参数回归的精度不够。命中需要曲线误差远小于 7 像素；用 Huber 直接回归函数系数时，验证集参数误差仍在标签分布标准差的同一量级，所以 top-1 命中率很低，而 5 个候选里至少一个命中的比例约三成。队伍规模偏移集的 top-5 更高，主要因为敌人更多、可命中面积更大，不是模型更强。

v4 曲线项实验是一次负结果（2026-10-31，curve_weight=0.1，hidden 512、150 epoch，其余同 v1）：

    split              top-1   top-5   友伤率   平均最佳击杀   家族一致   前向
    val                0.040   0.273   0.090    0.29           0.987      0.89 ms
    test_id            0.053   0.270   0.097    0.28           0.983      0.98 ms
    test_ood_density   0.020   0.290   0.100    0.30           0.970      0.86 ms
    test_ood_teams     0.100   0.440   0.170    0.52           0.990      0.86 ms

训练 168.2 秒，final train_loss 0.446，train curve MAE 3.91 世界单位；val_loss 0.579，val curve MAE 4.02。相对 v1，test_id top-5 从 33.0% 降到 27.0%，top-1 从 5.7% 降到 5.3%，友伤从 8.7% 升到 9.7%，家族一致性和前向延迟基本不变。曲线误差停在约 4 个世界单位（约 60 像素），远大于 7 像素命中半径；10% 权重的曲线项不足以改变以参数 Huber 为主的 WTA 选头，而高次项雅可比必须截断到 ±50 才能不让共享隐层崩掉，实际优化的是被截断的代理目标。结论：v4 不作为主线模型，v1 仍是基线；曲线项代码保留为可选实验，默认关闭。

DAgger（2026-11-01，两版）：`scripts/dagger_labels.py` 先用 MLP 验证式推理判断哪些 hard 状态值得标签，再用 `solve_shots` 打标签。第一版只收“MLP 全灭”，120 状态得到 14 条（train 11 / val 3），v11 warm-start 后 hard 只剩 19/30（v1 20/30）。第二版启用 `--keep-partial`（MLP 有命中但 solver 击杀更多也收）和 `--fast-label`，150 状态得到 41 条（train 33 / val 8，约 27 条 partial）；标签生成直接 `families=LEGACY_FAMILIES, use_path=False`，避免 path 标签。v12 用 `train_mlp.py --extra-data` 合并原 train 微调 60 epoch：标准 split --verified 仍是 top-1 1.000，平均击杀 val 1.34 / test_id 1.37（v1 1.35 / 1.33），hard 20/30、平均击杀 0.87（v1 20/30、0.83），但分布内友伤从 0 升到 0.7%。结论：两版 DAgger 都没有提升 hard 命中率，v12 只在多杀上略有收益、友伤略差，不作为默认模型；v11/v12 只留本地。标签生成记住一条：MLP 四族头不能吃 `Family.PATH`，任何标签脚本都要过滤或直接传 LEGACY_FAMILIES。详见 HANDOVER 第二十七节。

v10 目标点/敌人邻域损失实验（2026-11-01，target_weight=0.5，target_region_width=2.0，hidden 512、150 epoch）：

第一版直接比较“预测曲线在敌人 x 处的高度”和“敌人高度”，有两个问题：标签自己的曲线在这项指标上 p90 误差 7.9 世界单位（陡曲线经常在邻近 x 命中）；辅助项按 family_correct 门控后被 WTA 利用，错误家族的头反而更便宜，家族准确率从 1.00 掉到 0.66。修复方式是辅助项不参与选头（先用 CE + 参数 Huber 选头，再把辅助项加到被选中的头），并改成敌人 x ±2 世界单位内的固定采样点、与标签曲线比较的邻域损失；有效标签的损失为零。v10 家族准确率回到 1.000，但旧的置信度排序指标仍然退步：test_id top-1 27.7%、top-5 89.0%（v1 41.7%/93.3%）。改用浮窗真实路径 --verified 后：val top-1 1.000、test_id 0.997、test_id 友伤率 0.010、平均最佳击杀 1.39（v1 + 吸附为 test_id 1.000/0.000/1.33）。结论：v10 在验证式推理下和 v1 基本持平但没有收益，友伤略高，不作为主线；target_weight 代码和开关保留，等 DAgger/更多数据再复测，模型只留在本地。

warm-start 实验（2026-10-31，全部从 v1 初始化，hidden 512、60 epoch、lr 3e-4，除非注明）：

    variant  curve_weight   val top1/top5     test_id top1/top5
    v5       0.3            0.077 / 0.330     0.070 / 0.360
    v6       0.1            0.067 / 0.317     0.043 / 0.320
    v8       0.5            家族准确率崩到 0.48，弃用
    v9       0.2            0.053 / 0.303     0.037 / 0.337
    v7       从 v5 续训 0.1  0.060 / 0.320     0.063 / 0.313

v5 单独训练有小幅提升（test_id top-1 7.0%、top-5 36.0%、友伤 7.0%），但不稳定，OOD density 回退；v8 直接崩。**不作为主线模型**，v1 仍作为推理精修的基座。

验证式推理（v1 + `--refine`）是这一轮的主要结果：

    split              top-1   top-5   友伤率   平均最佳击杀   家族一致   前向
    val                0.433   0.933   0.000    1.08           0.987      0.92 ms
    test_id            0.417   0.933   0.000    1.08           0.983      0.93 ms
    test_ood_density   0.300   0.880   0.000    0.98           0.970      0.92 ms
    test_ood_teams     0.570   0.950   0.010    1.30           0.990      0.89 ms

这里的 top-1/top-5 不是网络一次前向的结果，而是“网络提案 + 候选坐标精修 + exact 复核”的完整推理路径。300 个 test_id 状态总耗时约 30.4 秒（每状态约 100 ms，包含 5 个候选的精修和 exact 仿真）；纯前向仍是约 0.9 ms。v5 + refine 反而只有 test_id top-1 18.3%、top-5 94.0%，说明曲线微调后的参数虽然曲线误差更低，但局部可修复性变差；因此主推 v1 + refine，不推 v5。

精修使用 solver 的 `coordinate_refine`，只接受评分严格变好的参数变化，再做 exact 仿真；它不是训练，不改变模型权重。`evaluate.py` 的 `refine` 参数和 `eval_mlp.py --refine` 打开这条路径；`infer.py` 把同一条路径封装成可复用的推荐函数，并预留 GA 兜底。

下一步：GA 兜底（K 个全灭时调用 solve_shots）、目标点软命中损失、DAgger 和把 MLP+精修接进实机推荐面板。不要先扩数据或换大模型。

目录结构

    data/mlp/
      manifest.json
      train/shard-00000.jsonl
      val/shard-00000.jsonl
      test_id/shard-00000.jsonl
      test_ood_density/shard-00000.jsonl
      test_ood_teams/shard-00000.jsonl
      failed/train-shard-00000.jsonl
      ...

test_ood_perception 不在这里生成：按企划 9.8，它来自真实截图加人工修正和噪声注入，属于感知路线。data/ 默认不进版本库。

生成命令

在 botmain 目录：

    # 管线冒烟，约几秒
    py -3 scripts/gen_mlp_data.py --out data/mlp-smoke --states 6 --budget-ms 150 --workers 2

    # 企划 9.10 第一步：2000 状态调试集
    py -3 scripts/gen_mlp_data.py --states 2000 --budget-ms 1000 --workers 4

    # 另外加两份小规模分布外测试集
    py -3 scripts/gen_mlp_data.py --out data/mlp --ood-states 300

默认把 --states 按 70/15/15 分给 train/val/test_id。--ood-states 给 ood_density 和 ood_teams 各生成同样多的状态。--no-verify 只用于调试，正式数据必须保留重放校验。

质量检查命令：

    py -3 scripts/check_mlp_data.py --data data/mlp --sample 100
    py -3 scripts/check_mlp_data.py --data data/mlp --report debug/mlp_quality.json
    py -3 scripts/spotcheck_mlp_data.py --data data/mlp --count 100

check_mlp_data.py 会从记录里的射手朝向坐标重建 ShotContext（原点固定 400,240），再 exact 重放每条标签；同时报告重复局面、每个状态的标签数、目标数、障碍数、家族/复杂度和失败原因。有任何 schema 错误、重放不一致或重复状态时退出码为 1。--sample 只检查每个 split 的前 N 条，但失败集会全量统计。

训练和评估命令：

    py -3 scripts/train_mlp.py --data data/mlp --out models/mlp_v1.npz --epochs 50
    py -3 scripts/train_mlp.py --data data/mlp --out models/mlp_v4.npz --epochs 150 --hidden 512 --curve-weight 0.1
    py -3 scripts/eval_mlp.py --model models/mlp_v1.npz --splits test_id,val
    py -3 scripts/eval_mlp.py --model models/mlp_v1.npz --splits test_id --refine
    py -3 scripts/eval_mlp.py --model models/mlp_v4.npz --splits val,test_id,test_ood_density,test_ood_teams --report debug/mlp_v4_eval.json

train_mlp.py 只读 train/val，不碰测试集；--limit-train/--limit-val 用于冒烟。--curve-weight 默认 0（旧目标），正数打开曲线项；--target-weight 打开敌人邻域曲线损失（默认 0，v10 负结果，见下）；--init 从已有 .npz warm start，架构必须一致。eval_mlp.py 默认每个 split 全量，--limit/--shuffle 用于抽查；--refine 打开“MLP 提案 + 坐标精修 + exact 复核”；--verified 才是浮窗实际路径（每个提案先做目标点吸附 target_repairs，再做坐标精修，最后按 exact 命中数排序）。旧的按网络置信度排序的数字不能和 --verified 混用。两个脚本都不写屏、不启动游戏。

`gwbot.learning.infer.infer_record(record, params, config, top_k=5, refine=True, ga_fallback=False, refine_rounds=3, target_fits=2, fallback_on_single=True)` 提供同样的验证式推理；`infer_context(context, params, config, ...)` 直接吃实时 ShotContext，供浮窗使用；`rank_genomes` 可以单独用于已有候选。GA 兜底默认关闭，但浮窗的“MLP失败兜底GA”默认开启，且兜底会把 MLP 的 K 个提案作为 GA 初始种子（SolveConfig.seeds），不再冷启动。兜底触发条件在 2026-11-01 扩展为“0 命中，或只有 1 杀且仍有多个敌人”：hard E1 上 MLP 经常单杀、GA 能双杀，只按全灭兜底会丢掉这部分多杀价值；`fallback_on_single=False` 恢复旧的仅全灭兜底。

验证式推理的实测（v1，每状态 5 个候选，全部 exact 回放；2026-11-01）：

    split              top-1   top-5   mean best kills   耗时
    val                1.000   1.000   1.35              248 ms
    test_id            1.000   1.000   1.33              254 ms
    test_ood_density   1.000   1.000   1.22              206 ms
    test_ood_teams     1.000   1.000   1.84              287 ms

对照：关掉目标点吸附（target_fits=0）时，test_id top-1/top-5 是 0.933/0.933，val 0.933，ood_density 0.880，ood_teams 0.950；精修轮数从 3 加到 5/8 没有额外收益，只增加耗时（3 轮 254 ms，5 轮 303 ms，8 轮 329 ms），所以默认保持 3 轮、吸附 2 个敌人。注意合成 benchmark 保证每个状态至少有一条无遮挡通道，所以 100% 是上限；真实感知帧仍会出现全灭，必须依赖 GA/折线兜底，不能把这组数字当成实机命中率。旧的 `eval_mlp.py`（不带 --verified）在 test_id 上仍是 top-1 41.7%、top-5 93.3%，它衡量的是“网络置信度排序”，不是浮窗的最终输出。

真实保存帧（`scripts/eval_real_frames.py`，6 张有红圈的帧，默认 solo，1000 ms）：GA 和 GA+折线都是 6/6、平均击杀 1.50，p50 约 1.1 秒；MLP 单独 4/6、平均击杀 1.00、p50 248 ms（失败的两帧都是射手在右侧、facing=-1）；MLP+GA 兜底 6/6、平均击杀 1.33，触发兜底的两帧约 1.1–1.6 秒。折线候选在这 6 帧没有额外收益。样本只有 6 帧且未标注真实队友，只能当回归检查。

浮窗已经接入 MLP：`scripts/overlay.py --model-mode mlp`，或在面板“模型”里切换。同一批 20 个 test_id 状态、同一上下文上，MLP+refine top-1/top-5 为 95%/95%、2.01 秒；GA 1 秒预算为 100%/100%、16.46 秒。MLP 接近 GA 命中率、快约 8 倍；样本只有 20 个状态，完整 E1 还没跑。

实机 1v1 同一回合、同一 ShotContext 上，MLP 的 5 个提案全部没有命中（0.13 秒），GA 1.5 秒找到 5 个命中候选（1.46 秒）。合成 test_id 的 93% top-5 没有直接迁移到真实感知状态；MLP 单独作为实机生成器还不可靠，必须先接 GA 兜底，或继续 DAgger / 真实感知数据微调。不要把离线 test_id 数字当成实机命中率。

第二次实机（平衡 1v1，MLP + 默认 GA 兜底）：MLP rank 1 的五次多项式 exact 命中 index 2、友伤 0；粘贴并 Fire 后敌方 Alpha Zordon 消失、己方另一名 tester 仍在，没有友伤。第一次 Fire 点击只聚焦窗口，第二次才发射。这个回合没有触发兜底；浮窗“模型”选 MLP 时默认“MLP失败兜底GA”，候选表“来源”列区分 MLP/GA。

第三次实机（另一局平衡 1v1，GA 模式）：首选 `0.88829*(x + 21.91558) - 0.01363*(x + 21.91558)^2` exact 命中 index 3、友伤 0；粘贴后一次 Fire 发射，右上角 Multivac 消失，己方两名 tester 都还在。GA 约 1.09 s，MLP 上一发约 0.11 s。MLP 目前 1 发命中、1 回合全灭；GA 1 发命中；样本小，继续累积。

生成器可断点续跑：同一条命令再跑一次会按 state_id 跳过已有记录。分片名由 chunk 起点决定，所以中断后重跑不会打乱分片。改变 --budget-ms、--top-k、chunk-size 或种子基址相当于换数据集，必须换输出目录；manifest 会记录这些设置。

预算与成本

企划 9.8 的估算：2000 状态约 0.3 到 1 CPU 小时，20000 状态约 3 到 11 小时。实际耗时取决于 --budget-ms、机器和失败率。本机 6 状态、150 毫秒预算、2 进程的冒烟约 2 秒，30 个标签，没有失败；更大规模还没有跑。

质量检查现状

已做：表达式重放与命中集合一致；只保留有击杀的状态；按地图种子划分互不重叠的 split；manifest 统计家族、复杂度和失败原因；记录可重复编码（写入时调用 encode_record 验证维度）。

还没做：跨状态的重复局面删除（quality.py 会统计并报错，但生成阶段尚未自动过滤）；函数族和复杂度分层重采样（当前标签自然偏向 poly）；test_ood_perception 的真实截图集；标签成本和训练成本折算表。

seed 基址

train 11000、val 12000、test_id 13000、test_ood_density 21000、test_ood_teams 22000、test_ood_perception 23000，由 split_seed 展开为 base*1000003 + index*1009。三份分布内 split 用同一个 id 地图生成器，但种子范围互斥；分布外 split 改用 benchmark 的 ood_density / ood_teams 生成器。

已知边界

标签来自合成状态和 GA，不是人类数据；固定预算下 GA 的候选质量和失败率会随机器负载变化，所以正式数据集要在固定预算和同一台机器上生成，并在 manifest 记录。solve_shots 的候选是 exact 复核过的，但仿真器本身仍有 0.5 像素地形边距等近似。编码里的“遮挡”只按圆模型计算，没有考虑抗锯齿边缘和爆炸后的形状。

测试

    cd botmain
    py -3 -m pytest -q tests/test_learning_dataset.py tests/test_learning_mlp.py

数据集测试覆盖：输入维度、目标排序与掩码（含超过八个时优先前方目标）、TEAM2 镜像不变性、遮挡和最近地形特征、栅格位置、记录与上下文编码一致、标签 schema 和重放、错误命中集合检测、无击杀/空解失败状态、split 种子互斥、分片写入和断点续跑、manifest 统计、去重键、记录重建上下文后重放一致、损坏记录被检出、重复状态被统计。

MLP 测试覆盖：前向形状和概率归一、逐参数中心差分梯度校验（curve_weight=1.0 和 target_weight=1.0 时都校验；测试点选在 abs 家族 raw=0、曲线雅可比未被信赖域截断处）、WTA 训练损失下降和多头使用、曲线项使曲线误差下降、目标损失使敌人邻域误差下降、预测曲线与 Genome.evaluate 及解析雅可比一致、标签曲线在画布外的样本被忽略、离群参数标签不被裁剪、家族归一化边界、解码的边界裁剪、模型保存/加载一致、param_mask 的 poly 补零语义、标签数超过 K 时报错。全套 188 项通过，其中 test_learning_mlp.py 15 项，test_learning_infer.py 5 项。
