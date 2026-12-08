BOTMAIN：Graphwar 求胜辅助器的工程目录

这里是真正要写代码的地方。决策、求解、感知、评估全部在本目录内完成。游戏本体不在这里，它在上一级的 game 目录；参考资料在上一级的 references 目录；企划书和工程蓝图也在上一级。

当前阶段的目标有两个：第一，把真实 Java 客户端的画面和坐标标定准；第二，把遗传算法和 MLP 两条射击生成路线搭起来，并给出可比较的结果。

当前进度（2026-11-01）

已完成：PrintWindow 离屏捕获、坐标区/士兵/障碍检测、名字牌颜色分组、左到右 idx、真实截图回归、实机四人局验证；红圈参考测得检测中心 dy=-4.76 px，state 提供可选 centre_offset_px（默认 0）；校准仿真 gwbot.sim（世界 x、TEAM2 镜像、边缘起点、常数抵消、7 px 命中、地形位图、爆炸坑、边界）和真实适应度 GameEvaluator；开火后 advance 写回 terrain_mask 并移除被击中士兵；GA 第二版 + 地形绕行种子 + 目标点/坐标精修 + 确定性 abs 折线候选（solver/path.py）+ 地形改造通道；MLP 数据管线（2200 状态、10962 标签、0 失败）、K 头模型、验证式推理（目标点吸附 + 精修 + exact 排序）、MLP 提案给 GA 做种子、多杀兜底（0 命中或单杀多敌）；只读浮窗（滚动/DPI 响应式、GA/MLP 切换、名字牌颜色、左到右编号、0 命中拦截、地形 fallback、复制/粘贴、不按 Fire）；决策 D0–D4 选择基线；hard split、正式 hard E1、hard+noise、真实帧对照、DAgger 两版；感知基准工具链和稳定性测量。

当前数字：188 项测试通过。合成标准集 GA 和验证式 MLP 的 top-1 都是 1.000，但这是清空通道保证下的上限。正式 hard E1（3 split × 4 预算 × 10 状态）：可解上限 id 0.70、ood_density 0.30、ood_teams 0.90；折线把平均击杀提高 0.10–0.40；MLP 114–200 ms，GA 340–1859 ms。多杀兜底让 mlp_ga 在 1000 ms 的平均击杀从 0.80/0.30/1.40 提到 1.00/0.50/1.70。真实保存帧 GA/GA+折线 6/6、MLP 4/6、MLP+GA 6/6。决策加权/多样候选池下 D3−D1 = +0.025，低于 +0.030 闸门。

未完成/阻塞：300 张感知基准截图和 100 张人工修正（工具已就绪，模板未 verified）；2 万状态数据集和 test_ood_perception；对手联赛/回合推进/胜率闸门；D5a/D5b（被闸门挡住）；100–200 次真实试射和完整对局；LICENSE/git 提交推送/干净环境复现。DAgger 两版都未提升 hard 命中，不替换 v1；曲线/目标点损失均未成为主线。合成基准命中率不等于实机命中率。

第一阶段任务清单

第一步，启动本体，进入一场自己和电脑的对局。

    bash ../game/run.sh

第二步，用窗口工具确认窗口和截图正常。

    py -3 tools/game_window.py info
    py -3 tools/game_window.py shot debug/menu

第三步，跑感知探针，肉眼核对调试图。

    py -3 scripts/perception_probe.py --window Graphwar --save-debug debug/probe

第四步，做坐标标定。已完成：黑色十字固定在世界原点（平面中心）；函数语义、边缘起点、常数抵消、追踪和命中规则已由客户端源码和 jar 常量核对一致，并写成 gwbot.sim；像素比例 15.4 已确认；2026-10-27 完成第一发真实试射叠图，世界 x 假设平均偏差 0.29 像素、起始角与游戏显示一致，地形终点和坑心也与游戏一致。同一帧发现感知射手中心 y 偏 +4.3 像素，直接进仿真会让弹道平均偏 4.29 像素。2026-11-01 用红圈作参考在 6 张真实帧上测到 dx=-0.06、dy=-4.76 像素（|bias| 中位数 4.94）；state.py 提供 MEASURED_CENTRE_BIAS_PX 和可选 centre_offset_px（默认 0），浮窗/recommend 仍用红圈整帧校正。剩余：正式基准集、人工修正和更多试射记录。

第五步，采集校准语料。每次截图存原图、检测结果和人工修正，放进 data/calibration 和 data/perception_benchmark。

    py -3 scripts/perception_stability.py --frames a.png,b.png          # 红圈参考的检测偏差
    py -3 scripts/perception_benchmark.py template --frames a.png,b.png
    py -3 scripts/perception_benchmark.py evaluate --data data/perception_benchmark
    py -3 scripts/perception_benchmark.py synthetic --count 5            # 工具链自测

template 写出的 labels/*.json 默认 verified=false；人工改完士兵/障碍坐标后把 verified 改成 true，evaluate 才会把它计入召回率、误检率和中心误差。

第六步，实现状态编码和校准仿真器。正常函数模式的仿真器已经完成，见 src/gwbot/sim：世界 x、朝向镜像、边缘起点、切线角、步长减半、7 像素命中、地形位图、边界、爆炸坑、fast/exact 两种模式；开火后的地形写回和士兵移除在 sim/engine.py。还缺微分方程模式和从感知自动构造 ShotContext（实机推荐脚本已经手工做这一步）。

第七步，实现 GA 射击生成。第二版已经完成：多目标子集（单/双/三目标，只保留射击方向前方）、逐子集聚焦搜索、候选池按表达式和弹道形状去重、客户端词法解析器与输出硬约束、fast 搜索加 exact 复核的两阶段选择；入口是 solver.solve_shots(ctx, SolveConfig(...))。真实适应度是 solver/game_evaluator.py 的 GameEvaluator，接 gwbot.sim；objective.py 里的 ToyEvaluator 只用于开发和单元测试。地形改造候选已作为独立通道实现：solve_terrain_shots(ctx, TerrainConfig(...))，估值是通道开闭的几何代理而不是击杀分。还缺实机命中率验证和实机地形写回验证。

第八步，实现 MLP 数据管线和第一版模型。数据侧和第一版网络已完成：gwbot.learning 的 relative-32x32-v1 编码、GA 标签生成器（JSONL、manifest、failed 集）、tensors.py、两层 ReLU 的 K 头 MLP、WTA 损失和手写反向传播、模型卡保存/加载，以及 evaluate.py 的 exact 仿真评估。入口是 scripts/gen_mlp_data.py、train_mlp.py、eval_mlp.py 和 spotcheck_mlp_data.py。2200 状态调试集质量检查为 0 问题；v1 单次前向 test_id top-1 5.7%、top-5 33.0%、友伤 8.7%、约 1 毫秒。曲线级辅助损失已试 v4（回退）和 warm-start v5（top-5 36.0%，OOD 不稳），不作为主线。新增验证式推理 learning/infer.py 和 eval_mlp.py --refine：v1 提案 + solver 坐标精修 + exact 复核，test_id top-1 41.7%、top-5 93.3%、友伤 0%，每状态约 100 ms。还缺 GA 兜底、目标点软命中损失、DAgger 和推荐面板接入。

第九步，跑 E1 方法对比和决策基线。D0–D4 选择基线已实现，正式 hard E1（3 split × 4 预算）已跑；D3−D1 = +0.025，低于 +0.030，按闸门暂停深度决策。完整四份测试集矩阵、对手联赛/回合胜率和成本表仍待做，第五周末闸门尚未正式关闭。

常用命令

安装依赖：

    py -3 -m pip install -r requirements-perception.txt

跑测试：

    py -3 -m pytest -q

跑 GA 玩具演示：

    py -3 scripts/ga_demo.py --simple
    py -3 scripts/ga_demo.py --top 5

跑合成基准验收（不需要游戏窗口，约两分钟；分布内命中率低于 95% 时退出码为 1）：

    py -3 scripts/eval_ga.py --split all --count 20 --budget-ms 2000

结果写到 debug/eval/ 下的 JSONL 和 summary JSON；每个状态记录命中集合、友伤、合法性、延迟、表达式和 stop_reason。基准状态保证至少一个敌人有清空的地形通道，所以这是求解器上限的近似，不是实机命中率。

生成 MLP 监督数据（先用小规模冒烟，正式调试集 2000 状态）：

    py -3 scripts/gen_mlp_data.py --out data/mlp-smoke --states 6 --budget-ms 150 --workers 2
    py -3 scripts/gen_mlp_data.py --states 2000 --budget-ms 1000 --workers 4

输出在 data/mlp（默认），包括 manifest.json、按 split 分片的 JSONL 和 failed。每条标签都用 exact 仿真重放过；同一条命令重跑会按 state_id 跳过已有记录。换预算、top-k 或输出目录会得到新数据集，不能混用。

检查数据、训练和评估第一版 MLP：

    py -3 scripts/check_mlp_data.py --data data/mlp --report debug/mlp_quality.json
    py -3 scripts/spotcheck_mlp_data.py --data data/mlp --count 100
    py -3 scripts/train_mlp.py --data data/mlp --out models/mlp_v1.npz --epochs 150 --hidden 512
    py -3 scripts/train_mlp.py --data data/mlp --out models/mlp_v4.npz --epochs 150 --hidden 512 --curve-weight 0.1
    py -3 scripts/eval_mlp.py --model models/mlp_v1.npz --splits test_id,val,test_ood_density,test_ood_teams --report debug/mlp_eval.json
    py -3 scripts/eval_mlp.py --model models/mlp_v1.npz --splits test_id --verified   # 浮窗实际推理路径：目标点吸附 + 精修 + exact 排序
    py -3 scripts/eval_mlp.py --model models/mlp_v4.npz --splits val,test_id,test_ood_density,test_ood_teams --report debug/mlp_v4_eval.json
    py -3 scripts/e1_compare.py --splits id,ood_density,ood_teams --count 8 --budgets 250,500,1000,2000
    py -3 scripts/e1_compare.py --splits id --count 30 --budgets 250,1000 --hard   # 不保证清空通道
    py -3 scripts/eval_real_frames.py --frames debug/debug/live_check2.png,debug/debug/ga_battle1.png --budget-ms 1000
    py -3 scripts/decision_baseline.py --count 20 --budget-ms 1000 --top-k 8
    py -3 scripts/decision_baseline.py --count 20 --budget-ms 1200 --top-k 4 --pool-runs 3 --hard --weight-pattern 1,2,3 --response-budget-ms 150
    py -3 scripts/dagger_labels.py --states 120 --budget-ms 1000 --hard            # 只保留 MLP 全灭、GA 能解的困难状态
    py -3 scripts/train_mlp.py --data data/mlp_dagger --init models/mlp_v1.npz --epochs 60 --lr 3e-4 --out models/mlp_v11_dagger.npz

--curve-weight 默认 0（旧目标）；正数打开曲线级辅助损失，--init 可从已有 .npz warm start。eval_mlp 不带 --verified 时是旧的“按网络置信度排序”指标；带 --verified 时跑浮窗实际路径（每个提案做目标点吸附、坐标精修，再按 exact 命中排序），两者不能混用。e1_compare.py 在同一批合成状态上对比纯 GA、GA+折线、MLP、MLP+GA 兜底，输出 JSONL 和 summary；--hard 去掉清空通道保证，--noise-px 给感知坐标加噪声。hard id 30 状态、1000 ms 的 pilot：25 个状态至少一种方法可解，ga_path 25/25、ga 24/25、mlp 20/25、mlp_ga 25/25；MLP p50 约 164 ms，触发兜底的状态把 p95 拉到约 974 ms。数据集、模型和 debug 输出都不进版本库。当前数字和解释见 src/gwbot/learning/README.txt。

跑实机推荐（只推荐，不开火；轮到自己、公式框留空时再跑）：

    py -3 scripts/recommend.py --solo
    py -3 scripts/recommend.py --allies 1,4 --budget-ms 3000 --top 5
    py -3 scripts/recommend.py --solo --paste

脚本用当前玩家脚下的浅红圈定位射手，并把圈心与检测中心的差补到整帧，抵消 +4.3 像素的 y 偏差。终端打印士兵编号、GA 统计和前三个表达式；debug/recommend/latest.png 是带编号、队伍和候选弹道的叠加图，latest.txt 是表达式列表。--paste 只把第 1 名写进已经点亮的公式框，开火仍由人点。

地形改造候选默认也会跑，单独打印一段，用冷色画在叠图上，写入 terrain.txt；它玩的是“把坑打在障碍朝向射手的一侧”，value 是通道开闭的几何代理（我方新开通道减敌方开通道），不是击杀分。不想要这段就加 --no-terrain，也可以用 --terrain-budget-ms 和 --terrain-top 单独控制。真实地图上的障碍圆通常比一个坑厚，候选会显示 opened=0、value 很小，表示只削不穿。

实机只读浮窗（日常推荐用这个）：

    py -3 scripts/overlay.py                                  # 默认名字牌颜色分组
    py -3 scripts/overlay.py --team 1,2,3,4,6,7               # 额外/回退队友
    py -3 scripts/overlay.py --auto-sides --team 1,2,3,4,6,7  # 实验半场分组
    py -3 scripts/overlay.py --solo
    py -3 scripts/overlay.py --model-mode mlp                # MLP + 坐标精修
    py -3 scripts/overlay.py --no-auto

默认按名字牌边框颜色把同一操作者的同名士兵自动归组；队友 idx 是额外友军/颜色识别失败时的回退，按截图 x 从左到右从 0 递增，不是玩家名字或大厅编号。--auto-sides 才启用左右半场实验分组；出生位置随机时不保证正确。方向默认按已填队友之外的敌人多数推断，打反了可在面板里改向左/向右。没有击杀解时会跑地形通道，显示“破地形，不是击杀”的候选和“粘贴地形”按钮。勾 solo 时如果检测到同色/同半场士兵，会拒绝求解，除非勾“忽略同侧警告”。面板“模型”可切换 GA / MLP；MLP 模式是“网络提案 + 坐标精修 + exact 复核”，默认“MLP失败兜底GA”，候选表“来源”列区分 MLP/GA。“震荡增强”（默认开）在 GA/MLP 前两条候选上按敌人 x 对齐相位叠加小正弦：正弦在锚点敌人处为零、在另一个敌人处正好补上高度差，exact 复核后只保留多杀且无友伤的变体，来源显示 `GA+RIPPLE` 或 `MLP+RIPPLE`。同批 20 个 test_id 状态 MLP top-5 95%、约 2 秒，GA 1 秒预算 top-5 100%、约 16 秒；实机 MLP 一发命中敌方、友伤 0，另一回合全灭后由 GA 兜底；GA 一发也命中且友伤 0。它贴在游戏窗口右侧，每约 0.9 秒抓一帧，检测浅红圈和“公式框白色 + Fire 黄色”，只有看起来是你的回合才求解；也可以点“立即刷新”。默认显示 5 个候选（最多 10），支持“深度模式”（100 种群、50 代、12000 评估、5 秒）和“换种子”；候选不足时会显示 stop_reason、evaluations、exact 和 seed。面板支持复制首选/选中、粘贴选中（点击公式框后粘贴，不按 Fire）、粘贴地形、打开叠加图和查看士兵列表（含颜色 hex）。

友伤防护：求解器报的“声明友伤”只在目标被标记为 friendly 时计数。默认名字牌颜色分组把同一玩家的士兵全部标成 friendly；只有启用“自动左右（实验）”时才额外审计同侧命中并标红、拒绝复制/粘贴。粘贴和复制前都会重新抓帧确认红圈仍在同一射手，避免同名士兵用旧表达式开火。每次结果、复制和粘贴写入 debug/recommend/overlay_log.jsonl，含检测到的士兵、名字牌颜色、同色组和候选命中。如果队友被遮挡、重叠或感知漏检，浮窗看不到他，任何算法都无法把他算进友伤过滤；开火前确认所有队友在叠加图里都有编号圈。GA 击杀无解时会跑地形 fallback；MLP 已接入，默认在 0 命中或单杀多敌时触发 GA 兜底。

开局前确认两队都有人。大厅里每个名字右边的箭头是换边按钮（switchSide）；Team 2 空着时，回合结束会立刻出现 "Game start cancelled" 并以存活方获胜结束，看起来就像每局只能打一发。

注意本机默认的 python 是 Python 2.7，所有命令都要用 py -3。

目录说明

src/gwbot/perception    屏幕捕获、检测、坐标区、状态适配、不确定度、名字牌颜色分组（已有代码）
src/gwbot/state         状态对象、信念状态、回放格式（第二阶段）
src/gwbot/sim           正常函数模式的校准弹道、命中、地形和爆炸坑；terrain.py 提供坑掩码和坐标换算；微分方程模式待做；说明见该目录 README.txt
src/gwbot/solver        函数族、代数种子、多目标子集、遗传算法、GameEvaluator 真实适应度、候选池、词法解析与硬约束、solve_shots 门面，以及地形改造候选 solve_terrain_shots；说明见该目录 README.txt
src/gwbot/eval          合成基准状态（id / ood_density / ood_teams）、指标汇总；对局跑批、E1、E2、E3、消融后续补齐
src/gwbot/learning      MLP 状态编码、GA 标签数据、质量检查、训练张量、K 头 MLP、曲线辅助损失、exact 评估已实现；DAgger、局部精修、统一推理、候选排序和价值网络待做，说明见该目录 README.txt
src/gwbot/rl            自对弈、联赛、奖励、策略价值网络、PPO 或 MCTS 策略（第九周后，过闸门才启用）
src/gwbot/threat        敌方易发现度、发现概率、士兵价值、暴露增量、技能后验（第四阶段）
src/gwbot/decision      行动评分、一步安全、推荐生成（第四阶段）
src/gwbot/search        一步 expectimax、beam search、MCTS 接口（第五阶段）
src/gwbot/opponent      技能后验、风格统计、变化点检测（第八阶段）
src/gwbot/output        剪贴板、粘贴、热键、候选面板、人工确认记录
src/gwbot/ui            覆盖层、人工修正界面、设置
src/gwbot/cli           命令行入口，包括 gen-data、train-mlp、eval-methods、gen-rl、train-rl
scripts                 探针和一次性工具
tools                   测试用窗口驱动（点击、输入、截图），不是辅助器功能
tests                   合成感知测试、真实样本回归、校准仿真、GA 求解器、复合族、地形候选、场景推进、MLP 数据管线/模型和浮窗辅助函数（共 188 项）
data                    截图和校准语料，默认不进版本库
debug                   调试图和探针输出，默认不进版本库

边界

不修改游戏文件，不注入进程，不读游戏内存，不使用公开服务器和排位。默认由人确认开火。辅助器只截屏和粘贴文本。
