GRAPH WAR 求胜辅助器 交接文档

日期：2026-10-27（历史交接快照截至 2026-11-01；v1.0 最新进展与 E1 消融结果见 README.md）
本地目录：./（项目根目录）
GitHub：https://github.com/MMMMMphoenix/graphwar-assistant（公开）
规划版本：PROJECT_PLAN_V2.md 2.3 版
配套蓝图：PROJECT_BLUEPRINT.md 2.3 版

这份文档写给下一位接手的人：可能是几周后的自己，也可能是老师或同学。它只讲三件事：现在有什么、怎么跑起来、下一步做什么。研究动机和完整算法在企划书里，不在本文重复。

建议阅读顺序：README.md，本文的第二节、第四节、第三十四节（完成度与阻塞项），PROJECT_PLAN_V2.md 的第一、二章、第五章的 5.11 到 5.19 节、第九章和第十八节实现状态，PROJECT_BLUEPRINT.md 的第一到第三章；需要细节时再按本文第 24–34 节的快照查对应模块 README。

一、项目是什么

一个屏幕读取式的 Graphwar 求胜辅助器。它截取真实 Java 客户端的窗口，识别士兵和障碍，用校准过的仿真器预测弹道，用遗传算法或 MLP 生成候选函数，用威胁模型和决策层挑选动作，把函数表达式推荐给人，由人确认后开火。

它不是协议 bot，不修改游戏文件，不注入进程，不读取游戏内存，不使用公开服务器、真人排位或未经授权的环境。默认由人确认开火，自动输入可选且默认关闭。

项目要回答两个问题。第一，在同一个感知状态、同一个校准仿真器和同一个决策层下，遗传算法和多层感知机在射击生成上各自做到什么程度，什么时间预算下该用哪一个。第二，把“看到能杀就杀”换成“为最终胜率决策”，胜率能提高多少。屏幕读取的误差会吃掉多少胜率，则作为第三个问题用消融和 regret 分解回答。目前的所有代码和文档都在为这三组实验做准备。

二、当前进度

已经验证、可以相信的事实：

Java 客户端能启动，能创建房间、添加电脑玩家、进入实战画面。
PrintWindow 离屏截图在 Java 窗口上可用，窗口被遮挡也能拿到画面。
感知探针在一场真实四人对局中识别出 8 个士兵和 24 个障碍，与画面一致，没有把名字牌或爆炸标记误认成士兵。
测试 188 项全部通过：感知 11 项，GA 12 项，校准仿真 13 项，求解器第二版 42 项，折线路径 11 项，目标点精修 6 项，复合族 8 项，地形候选 17 项，场景推进 8 项，决策基线 7 项，MLP 数据管线 18 项，MLP 模型 15 项，MLP 推理 5 项，实机浮窗 13 项，名字牌颜色 2 项。
GA 求解器第二版已经能跑：四族函数、代数种子、锦标赛选择、精英保留、同族交叉、系数/项/族变异、约束修复、历代最优存档、anytime 停止；在它之上补齐了多目标子集、每子集聚焦搜索、候选池按弹道形状去重、客户端词法解析器与输出硬约束、fast 搜索加 exact 复核的两阶段选择、地形绕行种子、目标点精修和零命中过滤。对外入口是 solve_shots(ctx, SolveConfig(...))。真实适应度是 GameEvaluator，接 gwbot.sim；ToyEvaluator 只用于开发和单元测试。
合成基准验收已跑通：scripts/eval_ga.py --split all --count 20 --budget-ms 2000，60 个状态命中率 1.000、多杀率 0.583、友伤率 0.000、合法率 1.000、p95 延迟 1811 毫秒。这只说明求解器在保证有清空通道的合成状态上的表现，实机命中率仍需试射验证。
开火后的场景推进（写回）已实现：sim/engine.py 的 advance 把弹坑刻进权威地形位图 terrain_mask，删掉被弹道经过的士兵，后续仿真优先读位图而不是旧的障碍圆；旧圆列表只作为开火前的感知元数据保留。实机回合推进仍未验证。地形改造候选（企划 5.7）已实现并接入推荐面板：gwbot/sim/terrain.py 做坑掩码和平面/截图坐标换算，gwbot/solver/terrain_shot.py 在朝向射手的半圆弧上采样、用 GA 瞄准坑位、exact 复核后用反事实通道探针估值，recommend.py 单独打印“地形候选”一段并在叠图上用冷色绘制。合成厚墙场景 6 个目标、3 个合法候选，应用坑后从射手到敌人的直线仿真命中敌人；真实截图上的地形候选目前都是“只削不穿”的挖掘型（大障碍圆比一个 12 像素坑厚），价值很小，需要多回合或更薄的障碍才有意义。
正常函数模式的校准仿真器已经实现：世界 x 入参、TEAM2 朝向镜像、士兵边缘起点、切线角不动点、0.01 步长与减半、7 像素严格命中、地形位图、边界、半径 12 的爆炸坑、无溅射伤害；fast 和 exact 两种模式。
真实试射叠图复核已完成（2026-10-27，私人房间三人局，一发）：粘贴输入 0.005*(x-5)^2 后开火，截取绿色弹道与仿真折线比较。按世界 x 语义拟合，射手中心 (92.5,51.5)，平均偏差 0.29 像素，起始角 -13.78 度，与游戏显示的 -13.75 度一致；改成射手相对语义后最优也有 1.94 像素，起始角 -2.60 度，与显示角矛盾。所以表达式 x 是世界 x 由真实弹道确认，不只是源码结论。地形按客户端“非纯白像素即实体”的规则，仿真停在 (145.0,63.7)，坑心截图 (144,63)，与游戏画出的终点和实际被削掉的地形一致。
同一帧上，vendored 检测器给出的射手中心是 (92.2,55.8)，真实中心约 (92.5,51.5)，y 偏 +4.3 像素；直接拿检测中心进仿真，整条弹道平均偏 4.29 像素。原因是轮廓质心被饱和的黄色下半身拉低、把不饱和的白色高光排除在外。这是感知标定的首要项。
对局生命周期实测：本机客户端每场比赛在打完第一回合后就结束，聊天面板出现 Game start cancelled 和每个存活玩家的 won the game，但同一个房间可以立即再开一局，不需要重启客户端。采集试射数据时按一局一发安排即可。
真实光标点击和剪贴板粘贴可用。DPI 换算已修正：截图坐标是 AWT 逻辑坐标，物理屏幕位置等于客户区原点加上逻辑坐标乘 1.5。这个 Java 版本会忽略 PostMessage 投递的鼠标消息。中文输入法会吞字母，公式用 paste 命令，不要逐键 type。
规划已更新到 2.3 版：主线是 GA 与 MLP 的方法对比；感知模块直接复用，不再训练 CNN；全局决策与强化学习是第三方向；威胁按“对手发现概率”计算；表达式 x 是世界 x，求解器内部用射手相对参数化，输出时平移到世界坐标。
公开 GitHub 仓库已经建立，只包含文档、感知代码和说明，不含 jar、第三方源码和截图。
实机只读浮窗已实现：botmain/scripts/overlay.py 在游戏旁边显示 GA 推荐，自动检测红圈和公式框/Fire 状态，默认按名字牌边框颜色把同一操作者的同名士兵自动归组，队友 idx 只作额外/回退；没有击杀解时显示地形 fallback，不自动开火。复制/粘贴前会复核红圈是否仍在同一射手。

还没有做、下一步要做的（2026-11-01）：

感知基准集：工具链已完成（perception_benchmark.py 的 template/evaluate/synthetic，perception_stability.py 的偏差测量），但企划要求的 300 张真实截图、其中 100 张人工修正还没做；目前只有 6 张 verified=false 的模板。射手中心偏差已量到 dy=-4.76 px，并做了可选 centre_offset_px，正式标定仍待完成。
MLP 规模：当前是 2200 状态、10962 标签；企划的 2 万状态第一版数据和 test_ood_perception 还没生成。验证式推理在合成集 top-1 1.000 是上限，不是实机。
决策与对手：D0–D4 选择基线已完成，但 D3−D1 的 threat_ratio 只有 +0.025，低于企划 +0.030 闸门；按规则暂停深度决策。对手联赛、回合推进和胜率评估还没实现，这是 D4/D5 闸门的前置。
D5a MCTS / D5b 强化学习：被第九周闸门挡住，没有留出对手/地图的胜率前不启动。
实机验收：真实试射只有个位数，企划要求 100–200 次；完整对局、TEAM2 镜像、障碍命中、多杀、地形写回后的回合推进仍待验证。
发布：LICENSE 需要项目所有者选择（MIT 或 Apache-2.0）；git 仍未提交/推送，github.com:443 当前被阻断；干净环境复现未验。

一句话概括：工程主链路（感知、仿真、GA+折线、地形、MLP 验证式推理、浮窗、D0–D4 选择基线、感知基准工具、正式 hard E1）在 2026-11-01 已打通，188 项测试通过；合成集命中率被可解上限锁死，真实帧 MLP 单独 4/6、兜底 6/6；剩下的主要是人工感知标注、2 万状态数据、对手联赛/回合胜率、实机 100+ 试射和发布，按 12 周计划约完成 50%–55%。

三、目录和文件

项目根目录

README.md                    项目简介、运行方式、目录说明、许可证边界
PROJECT_PLAN_V2.md           企划书：问题定义、威胁模型、算法、数据、评估、路线图
PROJECT_BLUEPRINT.md         工程蓝图：分层、骨架、接口、流程图、十二周甘特图
OPEN_SOURCE_BOTS.md          11 个公开 bot 和内置机器人的调研与许可证结论
THIRD_PARTY_NOTICES.txt      MIT 第三方代码的完整声明
HANDOVER.md                  本文
.gitignore                   排除 jar、第三方源码、截图、日志、数据

game                         Java 游戏本体和启动脚本
game/graphwar.jar            真实 Java 客户端，大小 607525 字节，SHA-256 b44c5f9bc0a6885f6ff8eb7f315fe3913fa9e3482f3fb5ee9a4f2471c70a5111
game/run.sh                  启动脚本，会切到 game 目录再执行 java -jar
game/README.txt              本体来源、运行方式、画面假设、许可限制

botmain                     辅助器工程，所有代码都在这里
botmain/README.txt           工程说明和第一阶段任务清单
botmain/src/gwbot/perception 屏幕捕获、检测、状态适配、不确定度、名字牌颜色分组、左到右编号、中心偏差校正、benchmark.py 感知基准度量
botmain/src/gwbot/sim       正常函数模式的校准弹道、命中、地形和爆炸坑、场景推进
botmain/src/gwbot/solver    GA 第二版：函数族、代数/目标点/地形种子、多目标子集、候选池、词法解析与硬约束、solve_shots 门面、path.py 确定性折线候选、refine.py 精修、terrain_shot.py 地形通道
botmain/src/gwbot/eval      合成基准状态（id / ood_density / ood_teams）、hard 难度、指标汇总
botmain/src/gwbot/learning  MLP 编码/数据/张量/模型/曲线/推理/兜底/评估
botmain/src/gwbot/decision  D0–D4 选择策略、暴露和一步安全风险
botmain/scripts/perception_probe.py 感知探针
botmain/scripts/perception_stability.py 红圈参考的检测偏差测量
botmain/scripts/perception_benchmark.py 感知基准 template/evaluate/synthetic
botmain/scripts/ga_demo.py  GA 玩具场景演示
botmain/scripts/recommend.py 端到端实机推荐：感知 -> solve_shots -> 表达式文本，只推荐不开火
botmain/scripts/eval_ga.py  GA 合成基准验收，输出 JSONL 和 summary，按 95% 命中率给退出码
botmain/scripts/e1_compare.py  GA/GA+折线/MLP/MLP+GA 的同状态对比，--hard/--noise-px
botmain/scripts/decision_baseline.py D0–D4 选择基线，目标权重、多样候选池、暴露和一步安全
botmain/scripts/eval_real_frames.py 真实保存帧上的四方法回归
botmain/scripts/gen_mlp_data.py / check_mlp_data.py / spotcheck_mlp_data.py / train_mlp.py / eval_mlp.py / dagger_labels.py MLP 数据和模型链路
botmain/scripts/overlay.py  实机只读浮窗
botmain/tools/game_window.py 测试用窗口驱动：点击、剪贴板粘贴、截图
botmain/tests                感知/感知基准/GA/求解器第二版/折线路径/目标点精修/复合族/校准仿真/地形候选/场景推进/决策基线/MLP 数据管线/模型/推理/实机浮窗/名字牌颜色/真实样本回归（共 188 项）
botmain/data                 截图、校准语料、会话、回放、求解日志，默认不进版本库
botmain/pyproject.toml       包元数据
botmain/requirements-perception.txt  感知依赖

references                  只读参考资料
references/oss/README.txt    调研笔记，进版本库
references/oss/MANIFEST.txt  各仓库地址、提交号和许可证，进版本库
references/oss/*/            第三方源码，只保存在本地，被 .gitignore 排除

只存在于本地、不进入版本库的内容：game/graphwar.jar，references/oss 下的第三方源码，botmain/data 下的截图和日志，botmain/debug 下的调试图。公开仓库里没有这些。

四、怎么跑起来

环境：Windows 11，Java 1.8.0_503，Python 3.12.7。系统默认的 python 是 Python 2.7，所有命令必须用 py -3。

启动游戏本体，任选一种：

    从项目根目录：
    bash game/run.sh

    或者：
    cd game
    java -jar graphwar.jar

安装感知依赖（在 botmain 目录里）：

    cd botmain
    py -3 -m pip install -r requirements-perception.txt

Windows 上建议同时安装 pywin32，离屏截图会用到。没有它时会退回桌面截图，但桌面截图带边框，坐标检测会偏。

跑测试：

    cd botmain
    py -3 -m pytest -q

本机结果：188 passed（感知 11 项，GA 12 项，校准仿真 13 项，求解器第二版 42 项，折线路径 11 项，目标点精修 6 项，复合族 8 项，地形候选 17 项，场景推进 8 项，决策基线 7 项，MLP 数据管线 18 项，MLP 模型 15 项，MLP 推理 5 项，实机浮窗 13 项，名字牌颜色 2 项）。新克隆的仓库里没有 references/oss 的截图，真实样本回归会自动跳过，剩下合成测试、GA 测试和仿真测试应当全部通过。

查看窗口和截图：

    cd botmain
    py -3 tools/game_window.py info
    py -3 tools/game_window.py shot debug/menu

分析真实窗口：

    cd botmain
    py -3 scripts/perception_probe.py --window Graphwar --save-debug debug/probe

分析已有截图：

    py -3 scripts/perception_probe.py --image shot.png --shooter-index 0 --allies 1,2 --save-debug debug/probe --json debug/state.json

探针只读画面，不求解，不输入任何内容。调试图里的框要和肉眼看到的一致，否则不要相信输出的世界坐标。

跑 GA 玩具演示（不需要游戏窗口，也不产生可用的射击建议）：

    cd botmain
    py -3 scripts/ga_demo.py --simple
    py -3 scripts/ga_demo.py --top 5

演示用的是 sampled-curve 替代适应度，只验证搜索循环、种子、修复和 anytime 行为。真实适应度见 solver/game_evaluator.py，接 gwbot.sim。

跑合成基准验收（不需要游戏窗口，约两分钟）：

    cd botmain
    py -3 scripts/eval_ga.py --split all --count 20 --budget-ms 2000

输出每个状态一行（命中数、友伤、合法性、延迟、表达式），三份分裂和总体的汇总，写 debug/eval/ 下的 JSONL 和 summary JSON；分布内命中率达到 95% 时退出码为 0。注意基准状态保证至少一个敌人有清空的地形通道，所以这个数字是求解器上限的近似，不是实机命中率。

跑方法对比、决策基线和感知验收（都不需要游戏窗口）：

    cd botmain
    py -3 scripts/e1_compare.py --splits id,ood_density,ood_teams --count 10 --budgets 250,500,1000,2000 --hard
    py -3 scripts/e1_compare.py --splits id --count 30 --budgets 1000 --hard --noise-px 1.5
    py -3 scripts/decision_baseline.py --count 20 --budget-ms 1200 --top-k 4 --pool-runs 3 --hard --weight-pattern 1,2,3 --response-budget-ms 150
    py -3 scripts/perception_stability.py --frames debug/debug/live_check2.png,debug/debug/ga_battle1.png
    py -3 scripts/perception_benchmark.py synthetic --count 5
    py -3 scripts/perception_benchmark.py template --frames debug/debug/live_check2.png
    py -3 scripts/perception_benchmark.py evaluate --data data/perception_benchmark
    py -3 scripts/eval_real_frames.py --frames debug/debug/live_check2.png,debug/debug/ga_battle1.png --budget-ms 1000
    py -3 scripts/dagger_labels.py --states 150 --budget-ms 500 --hard --keep-partial --fast-label
    py -3 scripts/train_mlp.py --data data/mlp --extra-data data/mlp_dagger2 --init models/mlp_v1.npz --epochs 60 --lr 3e-4

e1_compare 的 `--hard` 去掉清空通道保证，`--noise-px` 给射手/目标/障碍加感知噪声。decision_baseline 的 D0–D4 共用同一候选池；`--weight-pattern` 和 `--pool-runs` 用来制造真正的取舍。perception_benchmark 的 template 生成 verified=false 的模板，人工改完坐标后把 verified 改成 true，evaluate 才会把它计入召回/误检/中心误差。dagger_labels 只保留 MLP 全灭或单杀劣于 solver 的 hard 状态。

跑实机推荐（游戏里轮到你时）：

    cd botmain
    py -3 scripts/recommend.py --solo
    py -3 scripts/recommend.py --allies 1,4 --budget-ms 3000 --top 5
    py -3 scripts/recommend.py --solo --paste    # 先点中公式输入框

它只推荐，不开火。终端打印前三名表达式、命中和瞄准子集，debug/recommend/latest.png 画出编号、队伍和候选弹道。建议先在私人房间或对内置电脑玩家的对局里用。

打开只读浮窗（推荐日常使用）：

    cd botmain
    py -3 scripts/overlay.py --team 1,2,3,4,6,7

`--team` 是可选额外/回退队友 idx（含当前射手）；默认按名字牌颜色分组。`--auto-sides` 才启用左右半场实验分组；`--solo` 表示无队友（检测到同色/同半场士兵时会拒绝求解）。出生位置随机时不要依赖左右分队。浮窗会贴在游戏窗口右侧，自动轮询红圈，只有公式框和 Fire 看起来可用时才求解；也可以点“立即刷新”。默认显示 5 个候选，最多 10 个，支持“深度模式”（100 种群、50 代、12000 评估）和“换种子”。方向默认按敌人多数推断，可手动改为向左/向右。面板可在 GA/MLP 之间切换；MLP 模式走“提案 + 目标点吸附 + 坐标精修 + exact 排序”，默认开启多杀兜底（0 命中或单杀多敌时触发 GA），候选表来源列区分 MLP/GA/RIPPLE。支持复制/粘贴选中、粘贴地形、打开叠加图和士兵列表，不会按 Fire。没有击杀解时会显示“地形候选（破地形，不是击杀）”；启用自动左右时才会出现“同侧”警告。复制/粘贴前会复核红圈是否仍在同一射手；0 命中候选禁止复制/粘贴。窗口可滚动，支持 150% DPI 布局。

驱动游戏界面做测试对局：

    py -3 tools/game_window.py click <x> <y>
    py -3 tools/game_window.py paste "0.5*(x - 3.2)"

click 的坐标是截图坐标，也就是 AWT 逻辑客户区像素。工具会按系统缩放 1.5 换算成物理屏幕坐标，再把光标移过去点击。当前 Java 版本会忽略 PostMessage 投递的鼠标消息，所以 postclick 只保留作诊断，不要用它摆局。点击后至少等 0.5 秒再截图，避免拿到旧帧。中文输入法会吞掉字母（尤其 x），公式用 paste：它把文本放进剪贴板，在目标输入框里全选粘贴，不经过输入法。逐键 type 只适合纯英文短词。

五、已经确认的几何和运行事实

窗口标题恰好是 Graphwar，内部是一块 800 乘 600 的游戏画布。

绘图区是白底黑框。本机实测黑框在左上角约 14,14，可见大小约 755 乘 451；右侧紧贴一条滚动条样式的控件，会遮掉少量像素。感知检测出来的矩形大约是 15,15 到 775,475，比真实黑框大几个像素。

绘图区里的黑色十字实测竖线在 x=400，横线在 y=240，正好是 770×450 平面的中心。源码确认十字固定画在平面中心，不随射手移动，所以它就是世界原点 (0,0)。世界坐标到截图像素：px = 400 + 15.4*x_world，py = 240 - 15.4*y_world。不要再用 755×451 的可见宽高或矩形居中反推比例。

真实试射复核（2026-10-27）：在私人房间用 0.005*(x-5)^2 从左上角士兵开火，逐帧截图取绿色轨迹（BGR 182,235,206，最大连通域，47 像素）。按世界 x 语义拟合，射手中心 (92.5,51.5)，平均偏差 0.29 像素，起始角 -13.78 度，与游戏显示的 -13.75 度一致；改成射手相对语义后最优也有 1.94 像素，起始角 -2.60 度，和显示角对不上。所以世界 x 语义由真实弹道确认。拟合出的中心也和红色光晕外接框中心一致，与鲜艳色块中心相差不到 1 像素。

地形碰撞的像素规则：客户端 Obstacle.collidePoint 判越界或 getRGB(x,y) != -1 即碰撞，也就是地形位图里任何非纯白像素都算实体，包括抗锯齿边缘。实测用这条规则（灰度 <254，并排除半径 18 的士兵图）仿真停在 (145.0,63.7)，坑心平面 (129,48) 即截图 (144,63)，与游戏画出的终点和真实被削掉的地形完全对齐；只取灰度 <60 的实心区域会晚停约 2 像素，坑心交并比 0.962。仿真器用感知圆加 obstacle_margin_px=0.5 近似这条抗锯齿边缘，方向正确，具体数值等更多试射再定。

感知的射手中心有系统性偏差：同一帧检测器给出 (92.2,55.8)，真实中心约 (92.5,51.5)，y 偏 +4.3 像素；直接用它构造 ShotContext，整条弹道平均偏 4.29 像素。原因是轮廓质心被饱和的黄色下半身拉低，不饱和的白色高光又被排除。接仿真前必须先修正。

Java 窗口是 DPI 非感知的，而感知进程开启了 DPI 感知。实测窗口矩形 1200 乘 945，客户区 1176 乘 886，截图也是 1176 乘 886；而 AWT 逻辑客户区是 784 乘 591，系统按 1.5 倍缩放显示。截图内容是未缩放地画在物理尺寸位图的左上角，右下是黑边，所以截图坐标是 AWT 逻辑坐标。输入时要换算成物理屏幕坐标：物理位置等于 ClientToScreen 得到的客户区原点加上逻辑坐标乘 1.5。这个 Java 版本会忽略 PostMessage 投递的鼠标消息，必须用真实光标。

截图有延迟。投递点击或输入后重新截图，至少等 1 秒，否则会截到旧帧，误以为操作失败。

六、已经定下的设计决定

第一，Java 客户端是唯一真值。本地 Rust 复刻版只是阅读材料，不参与标定、验收和运行链路。

第二，只做屏幕读取，不做协议模式。游戏没有公开 bot 接口，屏幕读取是唯一能保持游戏文件独立、又能服务真实游戏的方式。

第三，威胁不是“有没有解”，而是“对手发现并打出来的概率”。公式是

    威胁(i, u) = 发现概率(i, u) × 目标价值(u) × 回合紧迫度(i)
    发现概率(i, u) = 技能后验(i) × 易发现度(i, u)

易发现度由三样东西合成：击杀最简解的复杂度、解集体量、解对扰动的容差。理由是：在函数模式里几乎总能找到某个命中的表达式，二元有解性只会把弱对手高估成强对手。地形价值和暴露风险也按发现概率的差计算，并单独告警“复杂解被变成简单解”。

第四，函数语义已定案：表达式里的 x 是世界 x（TEAM2 镜像成朝向坐标），不是相对射手的距离。曲线从士兵圆边缘起步，游戏用竖直平移 offSet 让它穿过边缘点，所以加性常数被完全抵消。求解器内部仍用射手相对参数化 F(t)，但目标和障碍先平移到射手坐标系只是拟合手段；输出给玩家的文本必须写成 F(x - x_shooter_facing)，由 Genome.expression_at 生成。不再保留“世界坐标/射手坐标”双开关。

第五，人类对局不作为训练集。游戏门槛高、受众小，公开录像少且以娱乐试玩为主，而且缺少每一步的最优动作标签。决策学习的标签优先来自校准仿真器，其次来自多风格对手联赛。对手按分布处理：训练、调参、最终报告使用不同的对手集合，并留出没见过的打法。人类对局只用于验收、感知校正和界面改进。唯一真正依赖人类数据的是“发现概率”的校准，先用保守假设兜底，再用少量真实辅助对局拟合一条一维曲线。

第六，主对比放在射击生成层。GA 和 MLP 吃同一份结构化状态，输出同一类候选，用同一个校准仿真器、同一套约束修复和同一个决策层评估。MLP 不是辅助组件，而是方法二；但它不吃原始像素，不训练 CNN。对比必须同时报告固定单发预算和固定总成本两种口径，并把 GA 标注成本算进 MLP 的总成本。辅助学习只放在候选先验、排序剪枝、价值估计、对手建模和感知置信度校准上，每个组件都要能和去掉它的版本做消融。

第七，全局决策是第三方向，不替代 GA/MLP。形式上是在每回合的候选集上做选择，用一步安全、MCTS 或强化学习提高最终胜率。实施顺序排在 E1 和 D0 到 D3 基线之后，第九周有硬闸门：D5b 在留出对手和留出地图上相对 D4 提升不足三个百分点，就砍掉这条主线，不无限期调参。

第八，合规边界不可协商：只在自己创建的房间、离线模式或与内置机器人对战中运行；不修改游戏文件、不注入进程、不读内存；默认人工确认开火；不把 GPL 或无许可证代码复制进核心项目，jar 只留本地不发布；截图和日志可能含玩家名字，不进版本库。

七、下一步任务

按顺序做。正常函数模式的规则和仿真器已经完成，端到端试射复核也已完成，剩下的是感知坐标标定和方法对比。

第一步，端到端试射复核（已完成 2026-10-27）。

在私人房间或离线对局里，用剪贴板粘贴输入一条已知曲线，把 fired 的绿色轨迹截下来，和 gwbot.sim 的预测折线叠加。重点确认三件事：起点在士兵圆边缘；加性常数不改变弹道；非线性的峰和零点钉在世界坐标，而不是跟着射手走。原版客户端没有轨迹预览，只能看发射后的曲线。已用 0.005*(x-5)^2 完成第一发：世界 x 语义平均偏差 0.29 像素，射手相对语义 1.94 像素且起始角与游戏显示矛盾；地形“非纯白即实体”规则下终点和坑心与游戏一致。方法记录在 botmain/debug/validate_shot.py 和 validate_models.py（debug 目录不进版本库）。

产出：一份预测/实际叠加的校准记录，已写入本文第五、六节和 game/README.txt。剩余工作是补 TEAM2 镜像、障碍命中、多杀和不同地形的试射，再决定 obstacle_margin_px 的最终值；只调整感知坐标和该参数，不要改物理规则去凑。

第二步，感知坐标标定和基准集。

黑色十字已经确认是世界原点，像素比例也确认是 15.4 像素/单位；剩下的是把感知检测出的坐标区矩形、士兵中心和障碍半径标定到这套世界坐标，并把 uncertainty 从固定一个像素改成按检测置信度估计。至少采集三百张真实截图，覆盖不同分辨率、窗口缩放、士兵数量、地形密度和遮挡；其中一百张做逐像素人工修正。感知模块本身不重写，只做适配和验收。

第三步，状态编码和仿真器扩展。

把感知输出自动构造成 ShotContext（当前射手、朝向、目标、地形圆、爆炸后的地形更新）。脚本 botmain/scripts/recommend.py 已经打通感知到 GA 再到表达式文本的实机链路：用当前玩家的浅红圈定位射手并按圈心修正全帧 +4.3 像素的 y 偏差，障碍先转成世界坐标再由同一矩形换回像素，队标由 --allies/--solo 人工给出，只打印建议、不自动开火。还缺爆炸后的地形回写和回合状态推进。验收：校准集命中集合一致率不低于百分之九十九，死亡结算一致率不低于百分之九十八（爆炸没有伤害，死亡只来自 7 像素内的直接穿过），地形变化交并比不低于零点九五；同一局面重放结果一致。不要复制 GPL 源码，也不要直接移植 Rust 参考项目的实现。

第四步，GA 射击生成。

代码在 botmain/src/gwbot/solver 里：四族函数、相对参数化、代数种子、评估缓存、锦标赛选择、精英保留、同族交叉、系数/项/族变异、约束修复、历代最优存档和 anytime 输出；多目标子集（单/双/三目标，只保留射击方向前方）、逐子集聚焦搜索、候选池按表达式和弹道形状去重、客户端词法解析器与输出硬约束、exact 复核都已补齐，入口是 solve_shots(ctx, SolveConfig(...))。GameEvaluator 已接校准仿真器；实机推荐面板由 scripts/recommend.py 提供，终端打印前三名表达式、命中与瞄准子集，debug/recommend/latest.png 画编号、队伍和候选弹道。验收：两秒预算下单目标命中率在合成基准上达到 100%（60 个状态，p95 延迟 1811 毫秒），完整实机推荐连感知在内约一到两秒；固定种子在代数上限生效时可复现，时间预算生效时代数和延迟会随机器负载变化。实机命中率验收仍未完成。地形改造候选已实现并通过合成厚墙验收，推荐面板单独给出，不与击杀候选混排；地形写回已由 sim/engine.py 实现并通过单元测试（2026-10-31），实机回合推进仍未验证。

第五步，MLP 数据管线和第一版模型。

按企划 9.8 实现数据生成器，先生成两千状态调试，再生成两万状态第一版；实现状态编码、K 头网络、行为克隆、约束修复、仿真校验和 GA 兜底。验收：分布内 top-1 命中率不低于 GA 同预算的百分之九十，合法率不低于百分之九十九，推理中位数小于十毫秒；分布内、密度偏移、队伍偏移、感知偏移四份测试集都有数字。

实现状态（2026-10-31）：第一轮完成，见第十七节。2200 状态调试集、K 头 MLP、exact 评估都已有数字；test_id top-1 5.7%、top-5 33.0%、友伤 8.7%、前向约 1 毫秒。曲线级辅助损失 v4 已试（curves.py，curve_weight 0.1，150 epoch）：test_id top-1 5.3%、top-5 27.0%、友伤 9.7%，相对 v1 回退，见第十八节；默认关闭。合法率尚未正式统计（候选都经过 repair，仿真检查不通过即丢弃）。warm-start 曲线微调（v5，curve_weight 0.3）只到 test_id top-1 7.0%、top-5 36.0%，且 OOD density 回退，不推；v8 曲线权重 0.5 直接把家族准确率打到 0.48。随后加了验证式推理：v1 提案 → coordinate_refine（只接受评分变好的参数）→ exact 复核。v1 + refine 在 test_id 上 top-1 41.7%、top-5 93.3%、友伤 0%，val 43.3/93.3，OOD density 30.0/88.0，OOD teams 57.0/95.0；300 状态约 30.4 秒。感知偏移集仍是空位。下一步是 GA 兜底、目标点软命中损失、DAgger 和推荐面板接入，不要先扩到两万状态。

第六步，E1 和决策基线。

跑四档预算乘四份测试集，画出 GA 和 MLP 的预算曲线和交点，补齐 MLP 的标注加训练成本表。同时实现 D0 随机、D1 最近目标、D2 最高威胁、D3 威胁加暴露，建好对手联赛和留出组。第五周末的闸门：方法结论不明确，或 D3 相对 D1 提升不足三个百分点，都不进入深度决策，先查标签质量、状态编码、威胁模型和候选覆盖度。

第七步，一步安全和全局决策。

实现暴露风险、地形价值、友伤约束、多目标评分、一步安全 D4、D5a 的 MCTS 原型和感知安全边距。第九周再决定是否引入 D5b 的强化学习：只有它在留出对手和留出地图上都相对 D4 提升至少三个百分点，才纳入主线，否则保留 D4。

每一步要改的文档：进度写进 README 的“当前状态”，算法细节写进 PROJECT_PLAN_V2.md 对应章节，工程接口写进 PROJECT_BLUEPRINT.md，踩到的坑写进 botmain 或感知层的 README。

八、已知的坑

感知模块是从别人项目复用的，能稳定画出检测框，不代表世界坐标已经可用。十字和函数语义已经定案，但感知检测出的坐标区矩形、士兵中心和障碍半径还没有标定到这套世界坐标；不要因为检测框套得准就直接拿世界坐标去求解。

原版客户端没有轨迹预览。第三方修改版里的 preview 不是本体功能，所以校准只能看发射后的绿色轨迹，或者用源码和常数做离线比对。

射手中心检测有系统性偏差。vendored 检测器在实测帧上给出 (92.2,55.8)，真实中心约 (92.5,51.5)，y 偏 +4.3 像素，直接进仿真会让整条弹道平均偏 4.29 像素。轮廓质心被饱和的黄色下半身拉低，不饱和的白色高光又被排除。接 ShotContext 前必须先修正中心，或者在不确定度里显式反映，不能原样使用。

本机客户端每场比赛在第一回合完成后就结束，原因是名单里所有玩家都在 Team 1、Team 2 空着：开局倒计时结束后聊天栏出现 Game start cancelled，第一发打完就按存活方判胜。大厅每个玩家行右侧的箭头是换边按钮（PlayerBoard.switchSide），把至少一个电脑玩家换到 Team 2 就能打多回合；同一个房间也可以立即再开一局。需要多回合数据的实验先用这个办法，或者先查清客户端的结束判定。接推荐脚本前一定确认两队都有人，否则永远只能看到一发。

函数表达式里的 x 是世界 x，不是相对射手的距离。求解器的 Genome.expression() 是相对参数化的显示形式，直接输入游戏只有在射手位于世界原点时才碰巧对；必须用 expression_at 或 expression_for 生成 F(x - x_shooter_facing)。

爆炸只削地形，没有溅射伤害。不要按常见游戏直觉加“爆炸半径内士兵死亡”；士兵只死于弹道 7 像素内的直接穿过。

中文输入法会吞掉逐键输入的字母（尤其 x），公式输入用 tools/game_window.py 的 paste，不要用 type。

坐标区检测假设白底黑障碍。换主题、换分辨率、窗口被遮挡或缩放变化时要重新校准阈值。

士兵检测依赖鲜艳颜色和固定尺寸。名字牌、弹道轨迹、重叠士兵、死亡动画都可能造成漏检或误检，结果应当允许人工增删。

障碍检测只输出圆。地形被炸掉后要重新截图，不要沿用上一回合的地形。

感知误差目前按一个像素折算，实际误差没有标定，决策层应当把它当安全边距，而不是精确值。

感知层不识别回合、倒计时、模式和比分。第一版用热键触发，由人确认当前是自己的回合。

PrintWindow 在 Chromium 系窗口上可能返回全黑，本地 Rust 端口跑在浏览器里时就是如此；真实目标是 Java 窗口，这个回退只用于诊断。

本机默认 python 是 2.7，任何脚本都要用 py -3。

git 的 core.autocrlf 是 true，仓库里存的是 LF，工作区可能是 CRLF。任何绕过 git 直接读工作区文件上传或计算哈希的做法都会得到不同的字节，必须用 git cat-file 读对象。

这台机器访问 github.com:443 会被阻断，api.github.com 可以连通。正常 git push 目前不可用，更新远端要么等网络恢复，要么通过 GitHub REST API。详见下一节。

solve_shots 现在会返回 Family.PATH（确定性折线）。MLP 只有四族输出头，任何给 MLP 造标签的脚本都必须传 families=LEGACY_FAMILIES，或在写记录前过滤非 legacy 候选；否则 tensors 会报 unknown family 'path'。dagger_labels.py 已经这样做。

用外部工具截图/量窗口时必须先调用 SetProcessDpiAwareness(2)。否则 GetWindowRect/PrintWindow 看到的是 96 DPI 虚拟化后的尺寸（例如 720x700 变成 480x466），会误判浮窗被裁切。浮窗自己的启动日志会打印 screen/dpi/tk_scaling/geometry。

合成 benchmark 的 100% 命中率是“至少一条清空通道”的上限，hard split 只是去掉这个保证；formal hard E1 的命中率被可解上限锁死（id 0.70、density 0.30、teams 0.90）。不要把合成数字当实机命中率。

决策闸门：加权 + 多样候选池后 D3−D1 的 threat_ratio 只有 +0.025，低于企划 +0.030。按规则不能进入深度决策；先补有真实取舍的状态、威胁模型和候选池多样性，不要直接上 MCTS/RL。

感知基准模板默认 verified=false；检测和自己比一定是 1.000，没有人工修正的模板不能计入召回/误检/中心误差。evaluate 在没有 verified 帧时退出码为 2。

九、Git 和发布状态

本地仓库有两个提交：

    e77c298 Document opponent-league design and human-data boundary
    cf896ff Initial commit: plan v2.2, blueprint, and perception module

远端 main 目前只有第一个提交，SHA 是 27b6a887ea0ab0e885c09c088e47d247058fa812。第二份文档提交还没推上去，原因是 github.com:443 被阻断。

远端第一个提交和本地第一个提交内容完全一致（两边 tree 都是 f10b152d3d7ea725300900bbbb8487e8f8d354f9），但 SHA 不同，因为通过 API 创建提交时时间被规范成 UTC。因此本地和远端历史分叉，但同一时点的文件内容相同。

网络恢复后的同步方式，按顺序执行：

    git fetch origin
    git reset --soft origin/main
    git add -A
    git commit -m "Document opponent-league design and human-data boundary"

这样会在远端提交之上重建同一个改动，内容不变，历史线性。不要直接 git push 而不先对齐，否则会提示非快进。

如果用 API 上传，必须用 git cat-file 读对象字节，不能用工作区文件，否则 CRLF 会让 blob 哈希对不上，tree 也会不一致。上传完成后对比本地 HEAD^{tree} 和远端提交的 tree，一致才算成功。

2.3 版的企划、蓝图、README、交接文档和 DPI 点击修正都还没有提交；2026-10-31 的 sim、solver（含 refine.py）、eval、learning（含 curves.py、param_stats.py、infer.py）、perception/name_tags.py、scripts/overlay.py 和 MLP 数据/训练/评估脚本、测试也都还在工作区，以 git status 为准。提交前先确认没有把截图、jar、第三方源码、数据集、模型或 debug 输出带进来（.gitignore 已覆盖 game/graphwar.jar、references/oss/*/、botmain/data、botmain/debug、botmain/models）。

仓库目前没有 LICENSE 文件。README 写的是计划使用 MIT 或 Apache-2.0，需要项目所有者做最终选择。第三方 MIT 代码的声明已经在 THIRD_PARTY_NOTICES.txt 和 vendor 目录里，不要删。

2026-11-01 工作区状态：仍然没有新提交。相对两个历史提交，工作区新增了 botmain/src/gwbot/decision/、solver/path.py、perception/benchmark.py、learning/ 的大部分文件、sim/engine.py 和 terrain.py、scripts/ 下的训练/评估/浮窗/E1/决策/感知基准/DAgger 脚本，以及大量测试和文档；HANDOVER 第 13–34 节记录了每一轮改动。提交前确认 .gitignore 已覆盖 game/graphwar.jar、references/oss/*/、botmain/data、botmain/debug、botmain/models；LICENSE 仍未选择，远端推送仍受 github.com:443 阻断。

十、文档索引

README.md                    先看这个，了解项目定位和运行方式
HANDOVER.md                  本文，接手时看
PROJECT_PLAN_V2.md           研究问题、威胁模型、算法、数据、评估、路线图
PROJECT_BLUEPRINT.md         分层、模块、接口、流程图、甘特图、里程碑
OPEN_SOURCE_BOTS.md          公开 bot 调研，避免重复造轮子，也说明许可证边界
THIRD_PARTY_NOTICES.txt      第三方代码声明
game/README.txt              游戏本体来源、运行、画面假设
botmain/README.txt           工程结构、当前进度、命令、第一阶段任务清单
botmain/src/gwbot/perception/README.txt  感知层实现细节、中心偏差校正、基准工具和已知限制
botmain/src/gwbot/solver/README.txt      GA、精修、地形候选和 path.py 折线候选
botmain/src/gwbot/learning/README.txt    MLP 编码、数据、模型、验证式推理、兜底和损失实验
botmain/src/gwbot/decision/README.txt    D0–D4 选择基线、威胁/暴露/一步安全、闸门口径

十一、术语速查

本体：game/graphwar.jar，真正的 Java 游戏客户端，唯一真值。
坐标区：画面里白底黑框的绘图矩形，所有像素到世界坐标的换算都依赖它。
十字：绘图区里的横线和竖线，固定画在平面中心，是世界原点 (400,240)，不随射手移动。
朝向坐标：TEAM1 直接使用世界 x；TEAM2 把世界 x 镜像为 x_facing = -x_world，y 不镜像。弹道追踪在这个坐标里进行。
相对参数化：求解器内部用 F(t)、F(0)=0 表示曲线，只是拟合手段；输入游戏时必须写成 F(x - x_shooter_facing)。
易发现度：对手找到击杀解并打中的难易程度，由最简解复杂度、解集体量、容差合成，取值零到一。
发现概率：技能后验乘易发现度。
威胁：发现概率乘目标价值和回合紧迫度。
暴露：我方动作前后敌方对我方士兵发现概率的增量。
一步安全：对我方候选动作计算对手最佳回应或期望回应。
对手联赛：自建的一组多风格对手策略，用来代替不存在的人类对局分布。
留出对手组：训练和调参中没出现过的打法类型，只用于最终评估，用来量度过拟合。
P0、P1、P2：感知三档。P0 是人工理想状态，P1 是自动感知加人工修正，P2 是纯自动感知。
GA：遗传算法，方法一。基因组是函数族加参数，按适应度选择、交叉、变异。
MLP：多层感知机，方法二。输入是结构化状态，输出 K 组函数族加参数候选，不是端到端图像模型。
行为克隆：用 GA 的解当标签训练 MLP。
DAgger：用当前 MLP 跑出状态，再让 GA 给这些状态补标签。
top-K 标签：一个状态保留 K 个合法好解，处理多解问题。
分布内、分布外：测试集是否与训练集同分布。分布外按地图密度、队伍规模、感知噪声三个方向分开报告。
E1、E2、E3：方法对比、决策对比、感知消融三组实验。
D0 到 D5：决策策略六档。D0 随机，D1 最近目标，D2 最高威胁，D3 威胁加暴露，D4 一步安全，D5 全局决策。
方法 regret、感知 regret、选择 regret：分别衡量没找到解、看错了、选错了造成的损失。

十二、交接检查清单

第一，确认 game/graphwar.jar 存在，大小 607525 字节，SHA-256 与本文一致。
第二，确认 java -version 至少是 1.8。
第三，确认 py -3 -V 是 3.10 以上，感知依赖已安装。
第四，在 botmain 目录跑 py -3 -m pytest -q，确认测试通过。
第五，启动本体，跑一次感知探针，肉眼核对调试图。
第六，确认 git status 和本文第九节一致，知道哪些提交还没推。
第七，确认没有把 jar、第三方源码、截图、日志、密码或账号信息提交到远端。
第八，确认 LICENSE 是否已经补上。
第九，把仓库网址给老师之前，先确认 README 描述和当前进度没有过期。
第十，跑一次 `py -3 scripts/eval_mlp.py --model models/mlp_v1.npz --splits test_id --verified`，确认验证式 top-1 仍是 1.000（上限口径）；如果模型/数据被改过，以新报告为准。
第十一，跑一次 `py -3 scripts/e1_compare.py --splits id --count 5 --budgets 1000 --hard` 和 `py -3 scripts/decision_baseline.py --count 5 --budget-ms 600 --top-k 4 --hard --response-budget-ms 120`，确认 E1/决策脚本仍能工作。
第十二，跑一次 `py -3 scripts/perception_benchmark.py synthetic --count 3` 和 `py -3 scripts/perception_stability.py --frames <有红圈的帧>`；没有 verified 标签时不要引用任何感知基准指标。
第十三，确认 README、HANDOVER、PROJECT_PLAN、PROJECT_BLUEPRINT、botmain README 和模块 README 的测试数都是 188，且“未完成/阻塞项”与本文第 34 节一致。

十三、2026-10-27 晚收尾快照（历史）

这一节记录当晚会话结束时的确切状态，目标是让新的会话不读历史对话也能接着干。它是 10-27 的历史快照：其中“地形改造候选未实现”的描述已被第十四节取代，其余环境、命令和坑仍然有效。本文第四、七、八节已按当天的实现更新过；如果这一节和其他章节冲突，以第十四节和实际代码为准。

一、这次做完了什么

GA 第二版收尾完成，代码在 botmain/src/gwbot/solver：

families.py 四族函数和 Genome；seeds.py 代数种子加 poly_through（过 2 到 5 个目标的方阵插值）；subsets.py 敌人子集（单/双/三目标，只保留射击方向前方 dx 大于 0.5 的目标，双目标按 pair_cap 截断，三目标要求相邻 x 间隔至少 0.8，最后按单目标优先裁剪）；game_evaluator.py 增加 focus 参数，子集外的意外击杀在搜索时不加分、在精确复核时加分；pool.py 候选池按 Genome.key() 和 0 到 55 世界单位前向网格上的形状距离去重；legality.py 客户端词法解析器（数字、x、e/pi、sin/cos/tan/abs/exp/sqrt/log/ln、四则、右结合乘方、隐式乘法）和输出硬约束（240 字符、可解析、射击区间处处有限、非有限停止、20000 步上限、队友命中）；solve.py 的 solve_shots(ctx, SolveConfig(...)) 串起“子集 -> 逐子集聚焦 GA -> 候选池 -> exact 复核 -> 硬约束过滤”。

scripts/recommend.py 已改用 solve_shots，不再调用旧的 GAConfig/GeneticSolver 组合。终端输出每个候选的命中集合、瞄准子集、停止原因和起始角；debug/recommend/latest.png、latest.txt 和 --paste 都使用 SolutionCandidate.expression。离线截图复跑仍是射手 5、world_x=-19.97、前两名命中 3 和 4、零友伤。

新增 tests/test_solver_v2.py 共 38 项，覆盖解析器、硬约束、目标子集、poly_through、候选池去重、solve_shots、合成基准和指标。全套 69 项通过：感知 6、GA 12、校准仿真 13、求解器第二版 38。

二、测出来的数字

测试：cd botmain && py -3 -m pytest -q，69 passed。

合成基准：py -3 scripts/eval_ga.py --split all --count 20 --budget-ms 2000，60 个状态（id / ood_density / ood_teams 各 20）结果：命中率 1.000，多杀率 0.583，友伤率 0.000，合法率 1.000，p50 延迟 1495 毫秒，p95 延迟 1811 毫秒，退出码 0，判定 PASS。输出在 botmain/debug/eval/ga_all_accept-b2000.jsonl 和 .json（debug 不进版本库）。

端到端推荐：用离线截图跑 recommend.py（2 秒预算），从启动到写完叠加图实测 2.40 秒，其中求解 1.74 秒，在“完整推荐不超过五秒”的验收内。

必须记住的三条口径：合成基准保证至少一个敌人有清空的地形通道，所以 100% 是求解器上限的近似，不是实机命中率；固定种子只在各子集停在代数上限时可复现，时间预算生效时代数和延迟随机器负载变化；多杀只能靠直接命中，爆炸没有溅射伤害。

三、这次没做完、下次第一件事：地形改造候选（企划 5.7，已由第十四节完成）

没有写任何代码，只做了设计。当前地形只作为碰撞体，不是可攻击目标。下面是已经确认可用的现有件和设计草案。

现有件。gwbot/sim/trajectory.py 的 Trajectory 已经给出 crater_px，它是平面位图坐标（相对 plane_left/plane_top）；碰到障碍或边界时爆炸点在 points[-2]，因为客户端用“碰撞前的最后一个采样点”起爆，其他停止原因用 points[-1]。obstacle_mask(context) 把感知圆栅格化成 450x770 的 0/1 位图，客户端“非纯白即实体”的规则由 obstacle_margin_px 近似。simulate(..., mask=...) 接受外部位图，所以爆炸后的地形可以直接用“原掩码减去坑”的新掩码再仿真，不需要把地形重新变回圆。求解器侧的 GA、候选池、legality 检查都可以复用。

设计草案（未实现，名字可以改）。新增 gwbot/sim/terrain.py：apply_crater(mask, crater_px, radius_px=12) 返回新掩码；需要的话加一个沿线段采样的 line_of_fire 探针，但更可靠的判定是直接用 simulate 跑一条直线基因组并检查它是否命中目标。新增 gwbot/solver/terrain_shot.py：TerrainTarget 记录障碍下标、采样点像素和距离；terrain_targets(context) 在朝向射手的半圆弧上采样，只保留“该圆是射线上的第一个碰撞体”且坑会削掉实心像素的点，默认每圆 8 个采样、最多 6 个目标；TerrainEvaluator 按“碰撞点是否落在目标圆上、离采样点多远、是否友伤、是否先撞别的圆”打分，供 GA 搜索；terrain_value(context, crater_px) 做反事实评估：爆炸前后分别用 simulate 加直线基因组检查“我方士兵到敌人的通道”和“敌人到我方士兵的通道”，前者打开加分，后者打开扣更多分，友伤通道不算可用；solve_terrain_shots(context, config) 串起采样、GA、exact 复核和硬约束，返回带地形价值、削掉面积、爆炸点的候选。最后在 recommend.py 里单独打印一段“地形候选”，不要和击杀候选混排，由人决定要不要用。

关键风险。第一，坑之后的地形只能用位图表示，圆参数会失真，所以通道判定必须用 simulate(..., mask=post_mask)，不能直接改 ShotObstacle 列表。第二，爆炸点取 points[-2] 这条要再核对一次，尤其边界停止时。第三，被其他障碍挡住的圆这一回合打不到，采样时必须过滤。第四，地形价值在威胁模型做出来之前只是几何代理：企划 5.7 明确说“只数解的条件数不够，要把复杂解变成简单解”，第一版先用“通道开/闭加余隙”的二元代理，代码和文档里都要写清楚是代理。第五，不要为了评估地形价值引入太多次 exact 仿真，每个候选只对少数“我方射手乘敌人”的组合做，并复用掩码。

验收建议。造一个合成场景：射手在左，敌人在右，中间一堵厚墙把直线通道完全挡住；solve_terrain_shots 应返回一个落在墙面的候选，应用坑后从射手到敌人的直线仿真能命中敌人，terrain_value 为正，且候选通过 legality 和友伤检查。再补确定性测试（代数上限生效时两次结果一致）和“打不到的圆不出现在候选里”的测试。合成场景可以直接用 tests/test_solver_v2.py 里 make_context 的写法构造，不需要开游戏；实机彩排则找一回合有掩体的局面。

四、其他待办，按优先级

实机试射验证 GA 生成的表达式，包括 TEAM2 镜像。当前客户端是关闭的，需要 bash ../game/run.sh 重开并新建房间；记得把至少一个电脑玩家换到 Team 2（名单行右侧箭头是 switchSide），否则第一回合打完就结束。人来确认开火，默认不自动发。

MLP 数据管线可以用 solve_shots 的 top-K 直接打标签了，但还没开始；E1 对比和决策基线也没开始。

感知坐标标定仍是最大误差源：射手中心 y 偏 +4.3 像素已由 recommend.py 的浅红圈修正，但检测矩形、障碍半径和不确定度还没标定；感知基准集和 ood_perception 分裂都还没做。

五、环境状态和复现命令

游戏客户端已关闭；没有正在运行的后台任务。

常用命令（都在 botmain 目录）：

    py -3 -m pytest -q
    py -3 scripts/eval_ga.py --split all --count 20 --budget-ms 2000
    py -3 scripts/eval_ga.py --split id --count 5 --budget-ms 1000        # 快速冒烟
    py -3 scripts/recommend.py --image debug/debug/seq1-field-test.png --allies 1 --budget-ms 1500 --top 3
    py -3 scripts/recommend.py --solo                                     # 实机，轮到自己时
    bash ../game/run.sh                                                   # 重开游戏

机器默认 python 是 2.7，一律用 py -3。shell 命令按用户全局规范加 rtk 前缀；本机 rtk 的 grep 过滤器因为找不到 rg 会失败，搜索请改用工具自带的搜索或 rtk read，不要用 rtk grep。rtk 也提示 hook 未安装（rtk init -g 可装），不影响命令本身。

六、git 状态（截至当晚）

没有做任何提交。git status 里修改过的文件：PROJECT_BLUEPRINT.md、PROJECT_PLAN_V2.md、README.md、botmain/README.txt、botmain/src/gwbot/perception/README.txt、botmain/tools/game_window.py、game/README.txt。

未跟踪的文件：HANDOVER.md、botmain/scripts/eval_ga.py、botmain/scripts/ga_demo.py、botmain/scripts/recommend.py、botmain/src/gwbot/eval/、botmain/src/gwbot/sim/、botmain/src/gwbot/solver/、botmain/tests/test_sim_trajectory.py、botmain/tests/test_solver_ga.py、botmain/tests/test_solver_v2.py。

也就是说，整个 sim、solver、eval 和三个脚本都还没有进版本库，下一次提交会是一次比较大的新增。提交前确认没有把截图、jar、第三方源码、debug 输出或数据集带进来（.gitignore 已覆盖 game/graphwar.jar、references/oss/*/、botmain/data、botmain/debug）。远端同步的老问题（github.com:443 被阻断、本地与远端历史分叉）见第九节，没有变化。

七、文档和记忆

这次更新了 PROJECT_PLAN_V2.md（5.4 到 5.8 各加“实现状态”，5.7 明确写“未实现，推迟”）、PROJECT_BLUEPRINT.md（solver/eval 目录树、测试和脚本清单、当前进度）、botmain/README.txt（进度、第七步、基准命令、目录说明）、botmain/src/gwbot/solver/README.txt（新文件、solve_shots 用法、控制流第 6 和第 7 条、验收现状、下一步）、HANDOVER.md（本文）。自动记忆文件 graphwar-ml-bot-project.md 和 MEMORY.md 也已同步；即使新会话读不到对话上下文，这两处加上本文足够恢复状态。

八、交接检查清单补充

第一，跑一次 py -3 -m pytest -q，确认仍是 69 passed。
第二，跑一次 eval_ga.py 的 id 分裂小样本，确认退出码 0、延迟正常。
第三，用离线截图跑一次 recommend.py，确认三行候选、命中集合和叠加图都正常。
第四，决定地形改造候选的实现顺序：先做 gwbot/sim/terrain.py 的坑掩码和测试，再做 terrain_shot.py 的采样与评估，最后接 solve_terrain_shots 和 recommend.py。
第五，如果要做实机验证，先开游戏、确认两队都有人、轮到自己再跑 recommend.py，开火仍由人点。

十四、2026-10-31 快照：地形改造候选（企划 5.7）已实现

一、这次做完了什么

新增 botmain/src/gwbot/sim/terrain.py：crater_disc / apply_crater / crater_removed_px / plane_to_capture / capture_to_plane。坑是半径 12 的实心圆，只削地形，不修改输入掩码；坐标是 450x770 平面位图坐标（与 Trajectory.crater_px 一致），不是截图坐标。sim/__init__.py 已导出。

新增 botmain/src/gwbot/solver/terrain_shot.py：

TerrainConfig 保存采样、预算和价值参数；TerrainTarget(obstacle_index, point_px, priority, blocking)；TerrainValue(value, our_effect, exposure_effect, opened_our, opened_exposure, removed_px)；TerrainCandidate 和 TerrainSolution。对外入口是 solve_terrain_shots(ctx, TerrainConfig(...))，另有 terrain_targets / terrain_seeds / terrain_value / LaneBaseline / TerrainEvaluator 可单独调用。

target 采样：在半径 r+margin 的圆上取朝向射手的一侧，用解析线段-圆求交丢掉“不是射线第一个碰撞体”的点（被别的圆挡住的目标这一回合打不到），按阻挡敌人的数量和距离排序；每圆最多 8 个点、全局最多 6 个目标，带 ±75 度的散布。

搜索：每个目标用直线斜率加 6 个曲率/正弦变体做种子，GA 复用第二版的 GeneticSolver、候选池和 legality；适应度按坑心到采样点的距离、停止原因和友伤扣分，只做 fast 仿真，入围后 exact 复核。

估值：LaneBaseline 对每个（我方士兵, 敌人）对用 exact 直线仿真探测通道开闭和沿线实体比例；terrain_value 在预掩码加坑后只重算坑附近（半径 + margin + 1）的通道。新打开的通道按 our_lane_gain 计我方收益、按 exposure_penalty 计暴露；没有完全打开时按 partial_effect_weight=0.1 乘削掉的实体比例计“挖掘价值”，所以挖掘型候选永远排在真正打开通道的候选之后。

solve_terrain_shots 串起采样、基线、每目标一小段 GA、候选池、exact 复核（坑心到采样点容差 2 像素）、legality 和友伤过滤，按地形价值排序取 top_k，返回停止原因和统计。

scripts/recommend.py：新增 --no-terrain、--terrain-budget-ms（默认 1500）、--terrain-top（默认 3）。击杀候选和地形候选分段打印；latest.png 用冷色画地形弹道、坑圈和目标叉；新增 terrain.txt（表达式、value、our/exposure effect、打开通道数、削掉像素）。地形候选永远不参与 --paste，也不和击杀候选混排。

tests/test_terrain_shot.py 新增 17 项：坑复制/削除/裁边、近侧采样、被遮挡圆过滤、友军挡线、薄墙对称通道 +0.25、暴露惩罚翻转符号、无关坑为零、部分挖掘折价、无地形/无敌人、友伤过滤、确定性、配置校验。

二、验收口径（重要）

合成场景：射手 (246,240)，敌人 (554,240)，x=400 处一列半径 4 的圆组成约 72 像素高的薄墙。solve_terrain_shots 返回落在中间圆上的候选，应用坑后用直线 exact 仿真能从射手命中敌人；value=+0.25，our_effect=exposure_effect=1.0，removed_px=184。

通道是对称的：u 到 i 和 i 到 u 是同一条线段，同一次爆炸同时打开双方通道。默认 our_lane_gain=1.0、exposure_penalty=0.75，所以对称通道净 +0.25；把 exposure_penalty 调到 2.0 就变 -1.0。这是有意的保守/进取旋钮，不是 bug。企划 5.7 原草案只写了“通道打开加分、敌方通道扣更多分”，没有说明对称性；实现里把旋转暴露在 TerrainConfig 上并在面板打印 our/exposure 分解，由人决定。

真实截图（seq1-field-test.png，射手 5，地形圆半径约 40 像素）上，顶部地形候选 value 只有 +0.01，opened=0：一个 12 像素坑穿不透 40 像素的圆，模型只给部分挖掘价值。这正是“面板只给代理、人来决定”的场景。

terrain_value 是几何代理，不是胜率或威胁；发现概率、复杂解简化、回合顺序和爆炸对地形的多回合累计都没有建模。

三、下次优先做

1. 地形写回和回合推进：开火后重新截图，把新地形重新感知成圆或位图，替换 ShotContext。爆炸坑只能用位图表示；后续 simulate 传 mask，不要从圆参数反推。验收仍按企划：地形变化交并比不低于 0.95，同一局面重放一致。

2. 实机地形彩排：找一回合有薄掩体或已被削薄的地形，验证“坑心位置 + 下一发通道”与客户端一致；再核对边界停止时爆炸点是否仍取碰撞前最后一个采样点。

3. 实机命中率验证：TEAM2 镜像朝向、障碍命中、多杀、不同地形；感知基准集和射手中心 +4.3 像素偏差的正式标定。

4. MLP 数据管线、E1 方法对比、D0 到 D3 决策基线；一步安全和全局决策仍排在它们之后。

四、环境状态和复现命令

游戏客户端未启动，没有后台任务。常用命令（都在 botmain 目录）：

    py -3 -m pytest -q
    py -3 scripts/recommend.py --image debug/debug/seq1-field-test.png --allies 1 --budget-ms 800 --terrain-budget-ms 800
    py -3 scripts/recommend.py --image debug/debug/seq1-field-test.png --allies 1 --budget-ms 800 --no-terrain
    py -3 scripts/eval_ga.py --split id --count 5 --budget-ms 1000

本次实测：全套 86 passed；离线推荐击杀段 2 个候选（0.7 秒），地形段 6 个目标、2 个候选（0.65 秒），叠加图和 terrain.txt 正常写入。

五、git 状态

仍然没有提交。除第十三节列出的未跟踪文件外，这次新增了 botmain/src/gwbot/sim/terrain.py、botmain/src/gwbot/solver/terrain_shot.py、botmain/tests/test_terrain_shot.py。提交前照旧确认没有把 jar、第三方源码、截图、debug 输出或数据集带进来。远端同步问题（github.com:443 被阻断、本地与远端历史分叉）见第九节，没有变化。

十五、2026-10-31 快照：开火后场景推进（写回）已实现

一、这次做完了什么

ShotContext 新增 terrain_mask（450x770 uint8 位图，compare=False / repr=False），构造时校验形状。trajectory.obstacle_mask 优先返回 terrain_mask，没有位图才把障碍圆栅格化；位图一旦存在就是权威地形，圆列表只剩感知元数据。

新增 botmain/src/gwbot/sim/engine.py：ShotOutcome(context, killed, friendly_killed) 与 advance(context, trajectory, mask=None)。advance 用 radius-12 坑在 pre_mask 上调用 apply_crater，删掉弹道命中的士兵（包括友军），返回新的 ShotContext；输入对象和输入掩码都不被修改。没有爆炸点且原来没有位图时保持 None，避免把旧圆列表冻结成位图；已经有位图时原样保留。

terrain_targets 增加位图实体过滤：采样点周围 3x3 全是空像素时丢弃，避免对被自己上一发炸掉的圆继续给地形候选（目标排序仍按开火前的圆，文档已注明是近似）。

tests/test_engine.py 新增 8 项：位图权威、坑写入后直线通道打开、命中士兵移除、友伤上报、无坑时圆列表不被冻结、坑周围的采样点被跳过、solve_shots 读取推进后的位图、形状校验。

二、边界和没做的事

实机回合推进没有验证：live 推荐仍以新截图为准，因为客户端在两次截图之间可能改变任何东西；advance 只模拟地形和存活集合，不管理回合时钟、阵营归属和下一发由谁开。地形候选在爆炸后的 first-hit 排序仍是近似。

三、下次优先做

1. 实机地形彩排和回合推进验证：找一回合有薄掩体或已被削薄的地形，验证坑心位置与客户端一致，再核对边界停止时的爆炸点。
2. 实机命中率验证：TEAM2 镜像朝向、障碍命中、多杀、不同地形；感知基准集和射手中心 +4.3 像素偏差的正式标定。
3. MLP 数据管线（企划 9.8 / 5.13）：已由第十六节完成第一版；剩余 2000 状态调试集、人工抽查和第一版 MLP。
4. E1 方法对比、D0 到 D3 决策基线；一步安全和全局决策排在其后。

四、git 状态

仍未提交；新增未跟踪文件 botmain/src/gwbot/sim/engine.py 和 botmain/tests/test_engine.py。jar、第三方源码、截图、debug 输出和数据集继续不进版本库。

十六、2026-10-31 快照：MLP 数据管线第一版（企划 9.8 / 5.13）

一、这次做完了什么

新增 botmain/src/gwbot/learning/：

encoding.py 实现 relative-32x32-v1，输入正好 1082 维：8 目标乘 6 特征（dx、dy、存活、队伍、遮挡、最近地形距离，按 dx 升序并带 target_mask）、32x32 地形占据栅格、10 维全局特征（回合、双方存活数、目标数、函数模式、时间预算、射手世界坐标、障碍数、朝向）。位置全部用射手朝向坐标（dx 沿开火方向，TEAM2 已镜像），所以同一局面在两边编码相同。栅格窗口取射手到前方平面边缘的前向区域，而不是企划字面的“以射手为中心”，因为弹道只向前走；5.13 的“到最近地形边缘距离”栅格通道没有放进第一版，否则维度翻倍。encode_context 和 encode_record 两条入口，后者读 JSONL 记录并复用同一套常数。

dataset.py 实现 GA 标注：generate_state 生成合成状态（train/val/test_id 共用 id 分布但种子基址互斥，ood_density/ood_teams 用 benchmark 的对应分布），solve_shots 打标签，只保留有击杀的合法候选；每条标签用 exact 仿真重放（世界表达式 G(x) 还原成 F(t)=G(x_shooter+t)），比较敌人命中集合并确认无友伤。记录字段按 9.8，并补了 facing、function_mode、time_budget_s 和 shooter 的朝向世界坐标；targets/obstacles 的 dx/dy 是射手相对世界单位，team 1 为敌人、0 为友军。输出 train/val/test_id/test_ood_density/test_ood_teams 分片、failed/ 失败集和 manifest.json（编码版本、预算、top-k、种子基址、标签家族/复杂度统计、失败原因）。生成器支持多进程、确定性分片和按 state_id 断点续跑；test_ood_perception 预留但不合成。

scripts/gen_mlp_data.py 提供命令入口，默认 --states 2000，按 70/15/15 分给三份分布内 split；--ood-states 给两份分布外 split 各生成 N 条；--no-verify 仅供调试。

quality.py 和 scripts/check_mlp_data.py 实现数据复核：从记录里的射手朝向坐标重建 ShotContext（固定原点 400,240），exact 重放每条标签，检查 schema、hit_set 范围、参数长度、重复局面（dedupe_key）、标签/目标/障碍分布和失败原因；有问题时退出码为 1。

tests/test_learning_dataset.py 新增 17 项：维度与形状、目标排序和掩码（含超过八个时优先前方目标）、TEAM2 镜像不变性、遮挡/最近地形特征、栅格位置、记录与上下文编码一致、标签 schema 和重放、错误命中集合检测、无击杀和空解的失败状态、split 种子互斥、分片写入/断点续跑、manifest 统计、去重键、记录重建后重放一致、损坏记录检出、重复状态统计。

二、实测和边界

全套 111 passed。冒烟命令：

    py -3 scripts/gen_mlp_data.py --out data/mlp-smoke --states 6 --budget-ms 150 --workers 2

结果 6 状态、30 标签、0 失败，manifest 家族统计 poly 27、exp 3；再次运行全部跳过。这个输出只证明管线通，不是训练集，也不能引用命中率。

边界：标签是合成状态上的 GA 结果，不是人类数据；固定预算下机器负载会改变 GA 停止点，正式数据集必须在固定机器和预算上生成。重复局面全量去重和按家族/复杂度分层重采样还没做（dedupe_key 已提供）。test_ood_perception 仍需真实截图加人工修正和噪声注入。感知位图（terrain_mask）尚未进入编码。MLP 网络、行为克隆和 GA 兜底都还没开始。

三、下次优先做

1. 跑 2000 状态调试集（建议 --budget-ms 1000 --workers 4），人工抽查 100 条，核对状态编码、GA 标签、仿真重放和去重；同时补全量去重和家族/复杂度统计报告。
2. 实现第一版 K 头 MLP、WTA 训练循环、约束修复和仿真校验，先看分布内 top-1 命中率和合法率；用同一批状态和 GA 同预算对比。
3. 实机地形彩排和回合推进验证；实机命中率验证（TEAM2 镜像、障碍命中、多杀、地形）；感知基准集和射手中心 +4.3 像素标定。
4. E1 方法对比和 D0 到 D3 决策基线；一步安全和全局决策排在其后。

四、git 状态

仍未提交。新增未跟踪：botmain/src/gwbot/learning/（__init__.py、encoding.py、dataset.py、quality.py、README.txt）、botmain/scripts/gen_mlp_data.py、botmain/scripts/check_mlp_data.py、botmain/tests/test_learning_dataset.py。data/mlp-smoke 在 botmain/data 下，默认不进版本库；不要提交数据集、jar、第三方源码、截图或 debug 输出。


十七、2026-10-31 快照：2000 状态调试集和第一版 K 头 MLP（企划 9.8 / 9.10 第一、二步）

一、这次做完了什么

数据侧补上了三块。tensors.py 把 JSONL 记录堆成训练张量：1082 维输入、K 组家族下标、K 组归一化参数、标签掩码和参数掩码。poly 的阶数不单独预测，解码固定五阶，所以 poly 的五个参数维度全部参与训练，标签里不足五阶的系数以 0 为目标；sin/abs/exp 只训练该族固定参数个数。

mlp.py 实现第一版网络：两层 ReLU 隐藏层（默认 512）、K=5 个头，每个头同时输出四族 softmax 和五维参数。损失是 WTA：每条标签选“家族交叉熵 + 参数 Huber”最低的头，参数项只在头的预测家族等于标签家族时反向传播。反向传播是手写 numpy，没有 torch 依赖；tests/test_learning_mlp.py 用中心差分逐参数校验梯度（误差 1e-10 量级）。优化器 Adam，权重衰减只作用于权重矩阵。参数归一化用训练标签分布的中位数和 90 分位绝对偏差，不用合法边界：按 ±8 边界归一化的对照模型 test_id top-5 只有 24%，按分布归一是 33%。模型保存为 .npz（权重加 JSON 模型卡），卡里记录编码版本、家族顺序和全部归一化常数；候选解码时用预测家族的常数反归一化，再裁剪到 solver 合法边界并 repair。

evaluate.py 把 K 个候选全部送 exact 仿真器，统计 top-1 命中、top-K 命中、友伤率、平均最佳击杀、top-1 家族与 GA 标签家族的一致性和前向延迟。scripts/train_mlp.py 只读 train/val；scripts/eval_mlp.py 默认全量评估指定 split；scripts/spotcheck_mlp_data.py 输出人工可读的抽查表。

数据生成器改了一处语义：标签重放现在针对“舍入后的 JSONL 记录重建出来的 ShotContext”，不再是生成器内部的全精度上下文。这样只在全精度坐标下擦边成立的标签会在生成阶段被丢弃，而不是等到 check_mlp_data.py 才报错。用旧代码生成的 2200 条里有 3 条这种边缘标签，已按 state_id 删掉并用新代码重跑对应分块；现在全量检查干净。

二、实测

数据集 data/mlp：2200 状态、10962 标签、0 失败。train 1400、val 300、test_id 300、test_ood_density 100、test_ood_teams 100。标签家族 poly 8229、sin 2063、exp 583、abs 87；复杂度 2/3/4 为 2540/5555/2867；每个状态大多 5 条标签；目标数 1 到 9（队伍偏移集出现 9 人），障碍数 3 到 28。check_mlp_data.py 全量 0 问题、0 重复、0 失败；spotcheck_mlp_data.py 抽 100 条记录、495 条标签，exact 重放全部一致。

模型 models/mlp_v1.npz：hidden 512、heads 5、150 epoch、batch 64、lr 0.001、seed 0；训练 1400 状态、6981 条标签。train_loss 0.044、val_loss 0.123、家族准确率 1.000；整个训练约 3 分钟（CPU）。

评估（每状态 5 个候选，全部 exact 仿真）：

    split              top-1   top-5   友伤率   平均最佳击杀   家族一致   前向
    val                0.057   0.323   0.100    0.34          0.987      1.3 ms
    test_id            0.057   0.330   0.087    0.35          0.983      0.9 ms
    test_ood_density   0.030   0.310   0.110    0.31          0.970      1.0 ms
    test_ood_teams     0.120   0.520   0.190    0.57          0.990      1.4 ms

全套测试 120 passed（新增 9 项 MLP 测试：前向形状、逐参数梯度、WTA 训练下降、归一化、解码裁剪、保存/加载、参数掩码、超标签数报错）。

三、怎么理解这些数字

编码和标签管线没有暴露错误：家族分类几乎全对，模型能在训练状态上过拟合到命中，exact 重放和评估路径一致。真正的瓶颈是参数回归精度。命中要求曲线误差远小于 7 像素，而 Huber 直接回归函数系数时，验证集参数误差仍在标签分布标准差的同一量级；Top-5 有三成命中，说明候选里偶尔有对的解，但置信度排序不能把对的解排到第一，所以 top-1 只有 5% 左右。OOD 队伍集 top-5 更高是因为敌人更多、可命中面积更大，不是模型更强。

四、边界和没做的事

GA 兜底没有实现，也没有接到推荐面板或决策层；当前只有离线评估脚本。DAgger、分层重采样、候选先验/排序头/价值网络、曲线级辅助损失都没做。test_ood_perception 仍是空位，需要真实截图加噪声注入。友伤率 9% 到 19%，虽然候选在评估里被如实统计，但还没有把“友伤候选直接丢弃”写进统一推理路径。数据是合成状态上的 GA 标签，不是人类数据；换机器或改预算需要重新生成，否则 manifest 里的成本不成立。当前数字没有达到企划 9.10 第二阶段“top-1 接近 GA”的验收线，不能当作 MLP 路线的最终结论。

五、下次优先做

1. 改训练目标再扩数据：先加曲线级辅助损失（在若干 x 位置约束预测弹道经过标签轨迹），或让候选先做局部精修再仿真；这两件事任一能把 top-1 拉起来，再考虑生成两万状态。不要在目标没改之前直接扩到两万。
2. GA 兜底和统一推理路径：K 个候选全灭时调用 solve_shots，统计兜底比例；友伤候选直接丢弃；把这条路径接到 recommend.py 的只读建议面板，仍然默认人工确认开火。
3. 实机地形彩排和回合推进验证、实机命中率验证（TEAM2 镜像、障碍命中、多杀、地形）、感知基准和射手中心 +4.3 像素标定；这些和 MLP 并行。
4. E1 方法对比和 D0 到 D3 决策基线；等 top-1 有像样的数字后再跑四档预算曲线，并同时报告 GA 标注和训练成本。

六、git 状态

仍未提交。新增未跟踪：botmain/src/gwbot/learning/tensors.py、mlp.py、evaluate.py，botmain/scripts/train_mlp.py、eval_mlp.py、spotcheck_mlp_data.py，botmain/tests/test_learning_mlp.py。.gitignore 新增 botmain/data/mlp/、botmain/data/mlp-smoke/ 和 botmain/models/；数据集、模型、debug 输出继续不进版本库。提交前照旧检查没有把 jar、第三方源码、截图或玩家数据带进来。

注：本节第五节的第 1 条“先加曲线级辅助损失”已由第十八节执行；v4 回退，因此第 2、3 条（GA 兜底、统一推理）和新的 warm-start/目标点损失成为下一步。

十八、2026-10-31 快照：曲线级辅助损失 v4（负结果）

一、这次做完了什么

新增 botmain/src/gwbot/learning/curves.py：把基因组映射到固定 18 个前向距离（0.5 到 40 世界单位）上的竖直偏移，并提供四族曲线的解析雅可比。标签曲线不裁剪，只忽略离开画布（|y| <= 14.7）的采样点；预测曲线裁剪到 ±20，雅可比逐元素截断到 ±50，作为高次项/指数族的信赖域代理。新增 param_stats.py，把数据驱动的参数归一化常数从 mlp.py 拆出，供 mlp.py 和 curves.py 共用，避免循环导入。

mlp.py：MLPConfig 增加 curve_weight（默认 0）；loss_and_grads 在 WTA 参数 Huber 后加曲线 Huber（delta 0.5），只对预测家族正确的头、标签仍在画布内的采样点计损失；曲线梯度通过解析雅可比回传。训练统计新增 curve_mae 和 curve_coverage，模型卡和训练报告记录 curve_weight / val_curve_mae。train_mlp.py 新增 --param-weight、--curve-weight（默认 0）和 --init warm start（架构校验）。__init__.py 导出曲线常量和函数。

tests/test_learning_mlp.py 新增 4 项：曲线项训练使 curve_mae 下降、预测曲线与 Genome.evaluate 及数值雅可比一致（含裁剪）、标签曲线忽略画布外采样、离群参数标签不被裁剪；原梯度校验改为 curve_weight=1.0。全套 150 passed。

二、v4 实测（负结果）

训练：data/mlp 2200 状态/10962 标签，hidden 512、K=5、150 epoch、batch 64、lr 1e-3、seed 0、curve_weight 0.1，168.2 秒。final train_loss 0.446、家族准确率 0.999、train curve MAE 3.91；val_loss 0.579、val curve MAE 4.02。

评估（每状态 5 候选，全部 exact 仿真；对照 v1）：

    split              v1 top-1/top-5    v4 top-1/top-5    v4 友伤   v4 家族   v4 前向
    val                0.057 / 0.323     0.040 / 0.273     0.090     0.987     0.89 ms
    test_id            0.057 / 0.330     0.053 / 0.270     0.097     0.983     0.98 ms
    test_ood_density   0.030 / 0.310     0.020 / 0.290     0.100     0.970     0.86 ms
    test_ood_teams     0.120 / 0.520     0.100 / 0.440     0.170     0.990     0.86 ms

v1 数字由 2026-10-31 重跑确认：test_id top-1 5.7%、top-5 33.0%、友伤 8.7%、家族 98.3%、前向 1.00 ms；val top-1 5.7%、top-5 32.3%。v4 的 test_id top-5 比 v1 低 6.0 个百分点，top-1 低 0.4，友伤高 1.0，家族和延迟基本不变。

三、怎么理解

10% 权重的曲线项不足以改变 WTA 的选头：选头仍主要由参数 Huber 决定，曲线项只是让选中的头额外拟合轨迹，没有把“能命中的头”排到前面。曲线误差停在约 4 个世界单位（约 60 像素），远大于 7 像素命中半径；在 0.5 到 40 的整段前向距离上做 Huber，大部分样本在远处，和“敌人附近的命中”不一致。高次项在远距离的雅可比极大，必须逐元素截断到 ±50 才能避免共享隐层被淹没；实际反向传播的是截断后的代理梯度，不是精确目标。结论：v4 不作为主线模型，v1 仍是基线；曲线项默认关闭，保留为后续 warm-start 微调的工具。

四、边界和没做的事

没有做 warm-start 曲线主导微调、目标点软命中损失、局部精修、统一推理、GA 兜底、DAgger；没有扩到两万状态；没有感知偏移集。v4 只在同一 2200 状态调试集上训练和评估，不能当作 MLP 路线的最终结论。

五、下次优先做

1. warm-start：从 mlp_v1.npz 初始化，--curve-weight 0.3 到 1.0、低学习率、短 epoch，只小幅调整参数，先看曲线误差和 top-5 是否同时改善。
2. 目标点软命中损失：只在敌人 x 附近（或预测命中点附近）约束曲线，而不是整段 0.5 到 40；可加“到目标点距离小于命中半径”的软惩罚。
3. 局部精修：learning/refine.py 对 K 个候选做小范围参数搜索（复用 sim exact），再用 exact 仿真复核；统一推理 learning/infer.py 串 repair -> exact -> 丢弃失败 -> solve_shots GA 兜底，并统计兜底比例。
4. 上面任一能把 test_id top-5 拉过 v1 的 33.0%，再考虑扩数据/DAgger；否则先查标签多模态和候选排序。

六、环境、命令和 git

测试：cd botmain && py -3 -m pytest -q，150 passed。

复现 v1：

    py -3 scripts/train_mlp.py --data data/mlp --out models/mlp_v1.npz --epochs 150 --hidden 512 --curve-weight 0

复现 v4：

    py -3 scripts/train_mlp.py --data data/mlp --out models/mlp_v4.npz --epochs 150 --hidden 512 --curve-weight 0.1

评估 v4：

    py -3 scripts/eval_mlp.py --model models/mlp_v4.npz --splits val,test_id,test_ood_density,test_ood_teams --report debug/mlp_v4_eval.json

报告：models/mlp_v4.report.json；评估：debug/mlp_v4_eval.json、debug/mlp_v4_eval_fresh.json。模型、数据、debug 都不进版本库。git 仍未提交，新增未跟踪 learning/curves.py、learning/param_stats.py；train_mlp.py、mlp.py、__init__.py、test_learning_mlp.py 和文档有改动。

十九、2026-10-31 快照：实机只读浮窗 UI

一、做了什么

新增 botmain/scripts/overlay.py：一个 always-on-top 的深色面板，贴在游戏窗口右侧。

输入：模型（GA/MLP；MLP 模式默认“MLP失败兜底GA”，候选表来源列区分）、队友 idx（可选，用于额外友军或颜色识别失败时回退）、名字牌颜色（默认开）、方向（自动/向左/向右；“自动”按已填队友之外的敌人多数推断，打反了手动改）、自动左右分组（默认关，实验选项）、solo、GA 预算、候选数（默认 5、最大 10）、自动刷新。默认按名字牌边框颜色把同一操作者的士兵自动归组：同一个玩家的 1–4 个同名士兵共享颜色，所以不需要按名字、位置或静态 idx 猜。idx 是“士兵列表”的编号，按截图 x 从左到右从 0 递增，不是玩家名字，也不是大厅编号。勾 solo 表示无队友，但检测到同色/同半场士兵时会拒绝求解，除非再勾“忽略同侧警告（危险）”。另有“深度模式”（100 种群、50 代、12000 评估、5 秒预算、8 候选）和“换种子”。

震荡覆盖（第一版，已废弃）：overlay 对 GA/MLP 前两条候选附加固定 amp/freq/phase 的 sin 震荡。它标称“先 fast 过滤再 exact 复核”，但代码把 `compile_expression` 返回的标量函数直接传给了要求向量曲线的 `gwbot.sim.simulate`；numpy 报错被候选 guard 吞掉，所以实际上一发都没有仿真，之前的“没有产生更多击杀”是假阴性。第二十节改为按敌人位置对齐相位的构造，并用 `_vector_curve` 适配标量/向量两种调用。

如果手动勾选“自动左右（实验）”，同侧士兵会和编号框里的**额外队友**取并集；这只在确认两队确实分半场出生时使用。朝向默认按已填队友之外的敌人多数所在方向推断；实战中如果敌人分布在两侧，自动方向可能选错，必须手动改成向左/向右。红圈被地形遮住一部分时，`find_active_ring_fallback` 会统计每个士兵周围的红圈像素并取质心，避免自动刷新漏掉回合。

名字牌颜色识别的是**同一操作者**，不是游戏队伍。不同玩家即使同队也会不同颜色；需要把不同颜色的同队玩家也当友军时，把他们的 idx 填进“额外队友”。名字牌颜色理论上可能碰撞，UI 会在士兵列表里显示颜色 hex 供核对。

没有击杀解时会自动跑一次地形通道：如果存在可削的地形目标，面板显示“地形候选（破地形，不是击杀）”和表达式，提供“粘贴地形”按钮；这不会自动开火。如果连地形候选也没有，才显示无解。

地形绕行：solve_shots 的合法候选现在必须 `hit_set` 非空，不再把“只撞地形、没打到人”的直线当成候选；seeds.py 新增 terrain_clearance_seeds，对射手到敌人直线上的每个障碍生成上、下绕行的二次曲线种子，并额外生成过障碍两侧清障点的三次曲线种子，用于宽障碍。验收：x=5 处半径 2 的障碍、敌人 x=10，返回 `1.2*x - 0.12*x^2`（或对称解），命中且 obstacle_hits=0；全高墙返回空，stop_reason 为 no_hit_candidate 或 empty_pool。

目标点精修：新增 solver/refine.py 的 target_repairs 和 coordinate_refine。target_repairs 对候选池中每条基因组，按最近的 1–2 个未命中敌人重新拟合参数（poly 改线性项，sin/abs/exp 改幅度），让曲线精确穿过目标；coordinate_refine 再对候选前几名做小步坐标搜索，只接受评分严格变好的参数变化。两者都只产生候选，最后仍走 exact 复核，不替代 GA 搜索。`SolveConfig.target_repairs` / `refine_candidates` 控制是否启用及数量，深度模式分别为 3。实测被地形挡住的 test2_battle1.png 从“无击杀候选、只有地形 fallback”变为 1 个命中 index 2 的候选；facing_battle1.png 的候选从 3 个增加到 5 个。

早期实现曾把世界分成左右半场并按半场推断队友；反编译 GameServer.generateSoldier 里 Team 2 会加 385 的偏移，但实际对局中玩家报告站位是随机的，左右位置不能可靠代表队伍。因此自动半场分组现在默认关闭，只保留为“自动左右（实验）”；默认必须手动填自己所有士兵的 idx。朝向也不再按 x 判断，而是按已填队友之外的敌人多数方向推断。

自动模式：每约 0.9 秒用 PrintWindow 抓一帧，找浅红圈；只有公式框接近白色且 Fire 按钮带黄色时才当作自己的回合；同一红圈位置只求解一次；红圈消失超过 1 秒后重置，允许同一射手下一次回合重新求解。

面板操作：立即刷新；复制首选/选中；粘贴选中（先聚焦游戏并点击公式框，再粘贴，不按 Fire）；粘贴地形；打开叠加图；士兵列表（编号、像素坐标、位置和名字牌颜色 hex）。

友伤防护：

- 求解器的“声明友伤”只统计被标记为 friendly 的目标；如果同色队友漏检或额外队友没填，它会把队友当敌人，仍然显示 0。默认用名字牌颜色分组把同操作者的士兵全部标成 friendly；手动 idx 只作为额外友军/回退。只有启用“自动左右（实验）”时才做半场审计。
- 如果颜色分组只识别到射手一个同色士兵、但画面里总士兵数大于 1，浮窗标记“颜色分组只识别到射手”并拒绝粘贴。这覆盖同色队友被遮挡/漏检的情况；确认自己真的是单人时勾 solo，或补额外 idx。
- 粘贴前重新抓帧，确认红圈仍在同一射手；射手或回合变了就拒绝，避免同名士兵拿旧表达式开火。复制同样会复核，过期结果不能复制。
- 同名士兵不按名字处理：红圈决定当前射手，名字牌颜色决定同一操作者，idx/像素坐标用于辅助核对。
- 每次 result/copy/paste 写入 debug/recommend/overlay_log.jsonl，记录射手、红圈、检测到的士兵、名字牌颜色、同色组、队友、候选、命中和粘贴的表达式，方便复盘。
- 候选不足时显示 stop_reason、evaluations、exact、seed；可以开“深度模式”提高种群/代数/评估数和候选数，或“换种子”重试。

复用 recommend.py 的 find_active_ring、build_context、draw_overlay，GA 参数和 CLI 一致。浮窗默认先按名字牌颜色把同一操作者的士兵分组；没有击杀解时再跑一次地形 fallback。（历史快照：本节的“MLP 尚未接入”已被第二十节取代；当前浮窗支持 GA/MLP 切换和多杀兜底。）抓图和求解都在后台线程，Tk 主线程只通过队列接收结果；后台线程不读 Tk 变量，设置用普通变量加锁。

二、验证

py -3 -m pytest -q：160 passed（新增“士兵编号从左到右”的感知测试）。tests/test_overlay_ui.py 13 项：队友编号解析（含非法输入）、公式框/Fire 启发式、等待消息翻译、队友集合解析、“多士兵但未声明 solo”的拒绝、游戏关闭时启动不崩溃、左右半场分队、朝向按敌人多数推断、红圈被遮挡时的兜底检测、idx 从左到右重排，以及震荡增强把一条只命中近敌的直线补成双杀。tests/test_name_tags.py 2 项：白底/黑底名字牌检测、同色分组和不同玩家分离。tests/test_solver_refine.py 6 项：poly/sin 目标点重拟合、跳过背后目标、退化分母、水平线，以及坐标精修把近失解变成命中。求解器第二版 41 项里新增了三次绕行种子的存在性检查。tests/test_learning_infer.py 3 项：近失候选精修后命中、同击杀数按置信度排序、infer_context 跑通实时路径。

在保存的实机帧 debug/debug/live_check2.png 上，名字牌颜色检测到 10 个标签、10 个士兵全部关联：Multivac {8,9}、Wolfram {1,3}、“1” {2,6}、“12” {4,7}、Deep Thought {0,5}。射手 7 时同色队友为 4，GA 候选不再把 4 当目标。1500 ms 得到 5 个候选。另用半场实验模式验证：射手 7 自动队友 (1,2,3,4,6)，同侧友伤 0；x=390/450/200 的边界单测确认 x=390 归右半场。深度模式在同一帧 3000 ms 跑出 7225 次评估、24 个 exact 校验、8 个候选。

地形绕行单测：x=5 处半径 2 的障碍、目标 x=10，solve_shots 返回二次曲线并命中，obstacle_hits=0；全高墙场景返回空候选，不再返回撞地形的直线。目标点精修单测覆盖 poly/sin 穿过目标、背后目标跳过、退化和水平线；三次绕行种子单测确认存在 degree=3 的种子；合成基准 id 5 状态仍是命中率 1.000、合法率 1.000。

同一帧上故意只填队友 {1}：旧版会把候选命中的 index 6 当成敌人，因为队友列表只覆盖了一个 idx。新版默认名字牌颜色分组会把同色的 {2,6} 都标成“1”的士兵，即使不填 idx 也不会把它当目标；如果要关掉颜色分组，必须把你自己所有士兵的 idx 填全。

实机测试发现并修了三处：名字牌颜色在 7 士兵的实战帧上把同一玩家的两个 tester 正确归组；红圈被黑地形遮住一部分时主检测返回 None，新增的兜底检测用红圈像素质心找到 (382,240)；自动朝向在敌人分布在两侧时会选错，曾导致一发在射手附近爆炸，因此加了“方向：自动/向左/向右”手动覆盖。按约定，自己的人类玩家被淘汰后立即停止，不再观察内置人机的残局；完整实机命中率仍需更多对局。

三、边界

名字牌颜色识别的是“同一操作者”，不是游戏队伍；不同玩家即使同队也会显示不同颜色。自动左右只是实验选项，默认关闭，不要把它当队伍识别。只有启用自动左右时才会出现“同侧”警告，且该警告可能误报，必须勾“忽略同侧警告（危险）”才允许强制粘贴。

如果队友被遮挡、重叠或感知漏检，浮窗根本看不到他，任何算法都无法把他算进友伤过滤；这时“颜色分组只识别到射手”会阻止粘贴。开火前请确认所有队友在叠加图里都有编号圈，名字牌旁边没有圈的就是漏检士兵。

手动 idx 在士兵死亡或重排后会移位；优先依赖名字牌颜色分组。颜色识别失败时，先点“士兵列表”核对颜色和 idx，再把所有自己士兵的 idx 填全。同名士兵不要按名字判断队伍。

公式框/Fire 可用性是颜色启发式，没有在所有动画帧、主题和窗口尺寸上验证；自动模式漏检时用“立即刷新”。

UI 坐标常量按本机 1176x886 客户端写死（公式框约 y=486-503，Fire 约 y=520-552）；换 DPI、窗口大小或主题要重新测量。

红圈也可能出现在机器人回合，颜色启发式只降低误判概率，不保证。浮窗永远不按 Fire，开火仍由人确认。

（历史快照）本节写作时只支持 GA；当前已支持 GA/MLP 切换、MLP 提案 + 目标点吸附 + 精修、多杀兜底和地形 fallback，见第二十、二十四、三十三节。

四、命令

    cd botmain
    py -3 scripts/overlay.py                                  # 默认名字牌颜色分组
    py -3 scripts/overlay.py --team 1,2,3,4,6,7               # 额外/回退队友 idx
    py -3 scripts/overlay.py --auto-sides --team 1,2,3,4,6,7  # 实验半场分组
    py -3 scripts/overlay.py --solo
    py -3 scripts/overlay.py --no-auto

五、git

仍未提交；新增未跟踪 scripts/overlay.py、src/gwbot/perception/name_tags.py、src/gwbot/solver/refine.py、src/gwbot/learning/infer.py、tests/test_overlay_ui.py、tests/test_name_tags.py、tests/test_solver_refine.py、tests/test_learning_infer.py；solve.py/seeds.py 新增 max_evaluations 透传、terrain_clearance_seeds、target_repairs/coordinate_refine、零命中过滤和简单解优先排序。截图、叠加图、模型、数据集和 debug 输出继续不进版本库。

二十、2026-10-31 快照：MLP warm-start 与验证式推理

一、warm-start 实验

从 mlp_v1.npz 初始化，hidden 512、60 epoch、lr 3e-4、batch 64、seed 0，只改曲线项权重：

    variant  curve_weight   val top1/top5     test_id top1/top5
    v5       0.3            0.077 / 0.330     0.070 / 0.360
    v6       0.1            0.067 / 0.317     0.043 / 0.320
    v8       0.5            家族准确率崩到 0.48，弃用
    v9       0.2            0.053 / 0.303     0.037 / 0.337
    v7       从 v5 续训 0.1  0.060 / 0.320     0.063 / 0.313

v5 单独看有小幅提升（test_id top-1 7.0%、top-5 36.0%、友伤 7.0%），但 OOD density 从 31.0% 回退到 27.0%、OOD teams top-1 从 12.0% 回退到 6.0%，不稳定；v8 直接破坏家族分类。**v5 不作为主线模型**，v1 仍是基座。

二、v1 + 验证式推理（主要结果）

`eval_mlp.py --refine` 对每个 MLP 提案先做 solver.coordinate_refine（只接受评分严格变好的参数变化），再做 exact 仿真：

    split              top-1   top-5   友伤率   平均最佳击杀   家族一致   前向
    val                0.433   0.933   0.000    1.08           0.987      0.92 ms
    test_id            0.417   0.933   0.000    1.08           0.983      0.93 ms
    test_ood_density   0.300   0.880   0.000    0.98           0.970      0.92 ms
    test_ood_teams     0.570   0.950   0.010    1.30           0.990      0.89 ms

成本：test_id 300 状态约 30.4 秒（每状态约 100 ms，包含 5 个候选的精修和 exact 仿真）；纯前向仍是约 0.9 ms。这是“提案 + 精修 + 复核”的完整路径，不是网络单次前向。

对照：v5 + refine 的 test_id top-1 18.3%、top-5 94.0%，val 21.3/92.0，OOD density 9.0/90.0，OOD teams 25.0/94.0。v5 的曲线误差更低但局部可修复性更差，因此主推 v1 + refine，不推 v5。

三、实现

evaluate.py 新增 refine 参数；eval_mlp.py 新增 --refine；infer.py 新增 rank_genomes / infer_record，把“MLP 提案 → 坐标精修 → exact 重放 → 排序”封装成可复用路径，并预留 ga_fallback。精修不改变模型权重，只改变推理时候选；所有候选仍必须通过 exact 和友伤检查。

测试：新增 tests/test_learning_infer.py 3 项（近失候选精修后命中、同击杀数按置信度排序、infer_context 实时路径）；全套 150 passed。

四、浮窗接入和 GA 对比

overlay.py 增加“模型：GA / MLP”选择，CLI 是 `--model-mode mlp`。MLP 模式用 infer_context(refine=True)，候选仍带 trajectory/angle/hits 用于叠加图，粘贴前复核、友伤检查、地形 fallback 都沿用；模型在启动时从 models/mlp_v1.npz 加载，缺失时状态栏报错并留在 GA。

同一批 20 个 test_id 状态、同一 ShotContext 上对比：

    generator       top-1   top-5   总耗时（20 状态）
    MLP + refine    0.95    0.95    2.01 s
    GA 1 s 预算     1.00    1.00    16.46 s

MLP+精修在这批状态上接近 GA 的命中率，速度快约 8 倍；这是 20 个状态的抽样，不是完整 E1，且 GA 预算 1 秒、MLP 每状态约 100 ms。

实机同一回合对照（1v1，同一 ShotContext、同一射手，敌方在左侧）：

    generator      候选命中数   耗时
    MLP + refine    0            0.13 s
    GA 1.5 s 预算   5            1.46 s

这一回合 MLP 的 5 个提案全部没有命中，GA 找到 5 个命中候选。说明 MLP 在合成训练分布上的 93% top-5 没有直接迁移到真实感知状态；MLP 单独作为实机生成器还不可靠，必须接 GA 兜底或继续 DAgger/真实数据微调。不能把 test_id 的 93% 当成实机命中率。

随后做了第二次实机发射（平衡 1v1，MLP 模式 + 默认 GA 兜底）：MLP rank 1 是五次多项式，exact 预测命中 index 2、友伤 0；把表达式粘贴进公式框并点 Fire 后，敌方 Alpha Zordon（index 2）消失，己方另一名 tester 仍在，没有友伤。第一次 Fire 点击只把窗口聚焦，第二次才真正发射。这个回合兜底没有被触发，说明 MLP 提案在部分真实状态下可用，但上一回合的 0 命中说明不能保证；浮窗的“MLP失败兜底GA”默认开启，候选表“来源”列会显示 GA/MLP。

第三次实机发射（另一局平衡 1v1，GA 模式）：射手 index 1，首选 `0.88829*(x + 21.91558) - 0.01363*(x + 21.91558)^2`，exact 预测命中 index 3、友伤 0；粘贴后点一次 Fire 即发射，右上角 Multivac 消失，己方两名 tester 都还在。GA 这一发耗时约 1.09 s，MLP 上一发约 0.11 s；两发都没有友伤。到目前为止 MLP 1 发命中、1 回合全灭，GA 1 发命中；样本很小，继续按“粘贴 + 开火 + 看谁死”的方式累积。

五、结论和下一步

- v1 + refine 是当前 MLP 主路径：test_id top-1 41.7%、top-5 93.3%、友伤 0%；但实机单回合已出现全灭，不能单独上线。
- 不要用 v5/v8；曲线微调单独训练收益不稳定，且会降低可精修性。
- 浮窗已支持 GA/MLP 切换，MLP 模式默认不开启 GA 兜底，便于单独观察；实机对比显示必须尽快接 GA 兜底。
- 下一步：MLP 失败时自动 GA 兜底、目标点软命中损失、DAgger/真实感知数据微调、完整 E1 和更多实机对照。
- 模型、数据和 debug 输出不进版本库；本轮代码仍未提交。

二十一、2026-10-31 快照：复合族 ripple 与“震荡增强”修复

一、做了什么

1. solver 新增复合函数族 `Family.RIPPLE`，参数 `(c1, c2, a, w, phi)`，表达式 `c1*x + c2*x^2 + a*sin(w*x + phi)`，仍以射手为锚点（`offset = -a*sin(phi)`，游戏端加性常数被抵消）。边界：c1 ±8、c2 ±0.5、a 0–6、w 0.5–8、phi ±2π；复杂度 6，同分时排在简单族之后。`evaluate / evaluate_scalar / expression / expression_at / repair / random_genome / bounds` 全部支持，客户端词法解析器本来就能解析 sin 和多项式，无需改 legality。

2. `seeds.ripple_seeds(targets)` 生成两类种子：
   - 单目标：固定 c2 和震荡参数，反解 c1，使“趋势 + 震荡”整条曲线仍精确穿过该敌人；
   - 两目标：对最近 3 个敌人的两两组合解 2x2 方程，让二次趋势穿过两个敌人，震荡只改变中间的路径。
   `subset_seeds` 把 ripple 种子并入每个目标子集；`solve_shots` 用 `SolveConfig.families` 过滤种子和 GA 族，避免受限模式被无过滤的种子绕过。

3. `refine.target_repairs` 支持 ripple：保持 c2/振幅/频率/相位，重解 c1 让曲线穿过最近未命中的敌人。`coordinate_refine` 通过 `bounds()` 自然支持。

4. MLP 标签保持四族：`dataset.py` 生成标签时显式传 `LEGACY_FAMILIES`（poly/sin/abs/exp），因为 `tensors.FAMILY_INDEX` 和模型输出头都只认识四族。要原生输出 ripple 需要扩 FAMILY_NAMES、改 curves.py 的前向/雅可比、重生成含 ripple 标签的数据并重训；在 v1+refine 尚未稳定迁移到实机之前不做。

5. 浮窗“震荡增强”（默认开，可关）重写：不再用固定 amp/freq/phase，而是对 GA/MLP 前两条候选：
   - 以最近两个敌人为锚点，取另一敌人为目标；
   - 读取目标敌人处的基础曲线高度与敌人高度差 `needed`；
   - 构造 `A*sin(w*(x-x0)+phi)`，令其在锚点处为零、在目标处正好为 ±1，于是 `A = ±needed`，曲线在锚点保持原命中、在目标处补上高度差；
   - `w = (π/2 + 2πm)/|Δx|`（m=0/1），只接受 |A| ≤ 2.2；
   - 先 fast 仿真，再 exact 复核；只有命中数严格多于原候选、且无友伤才加入，来源标记 `GA+RIPPLE` / `MLP+RIPPLE`。

6. 修掉旧震荡实验的静默失败：`compile_expression` 返回标量函数，`gwbot.sim.simulate` 的 fast 路径要求向量曲线；旧代码把标量直接传进去，numpy 抛错后被 `except` 吞掉，实际一发都没仿真。新增 `overlay._vector_curve` 适配，并同时传 `scalar=` 给 exact 路径。新增单测用“平坦直线只命中近敌 + 两个高度不同的敌人”验证震荡增强确实能补成双杀。

二、数字

合成基准 A/B（同一批状态、同一 seed、1.5 s 预算，`scripts/eval_ga.py` 新增 `--no-ripple`）：

    split        配置        hit    multi   friendly  legal  mean hits  p50
    id(20)       ripple      1.000  0.550   0.000     1.000  1.60       901 ms
    id(20)       no-ripple   1.000  0.500   0.000     1.000  1.55       792 ms
    ood_density(15) ripple   1.000  0.400   0.000     1.000  1.67       864 ms
    ood_density(15) no-ripple 1.000 0.400   0.000     1.000  1.60       834 ms
    ood_teams(15) ripple     1.000  0.933   0.000     1.000  2.20      1414 ms
    ood_teams(15) no-ripple  1.000  0.933   0.000     1.000  2.07      1396 ms

结论：命中率和合法率不变（本来已接近 100%），平均击杀数小幅上升，代价是 p50 约 +10%。50 个状态里 ripple 家族拿下 6 个首选解，这 6 发合计 14 次击杀（平均 2.33），说明它主要在“多杀”而不是“从无到有”上起作用。

浮窗震荡增强在 18 个合成状态上多数不触发（敌人垂直差 >2.2 单位时跳过）；触发时开销 0–36 ms。单测里的构造场景能从 1 杀补成 2 杀。真实对局尚未重测：本轮游戏窗口未开。

三、文件

改动：solver/families.py、seeds.py、ga.py（FAMILIES + LEGACY_FAMILIES）、refine.py、solve.py、__init__.py、learning/dataset.py、scripts/eval_ga.py、scripts/overlay.py、tests/test_overlay_ui.py、docs。
新增：tests/test_solver_ripple.py（8 项）、HANDOVER 本节。

四、下一步

- 实机验证：开一局私人房，确认“震荡增强”在真实感知下能产生多杀，并且 Fire 点击用 `click_capture` 的截图坐标（Fire ~ (210,535)），不再按到 Win 键；至少打完整局直到所有人类士兵阵亡。
- 若实机确认 ripple 有用，再考虑把 MLP 扩到五族并重训；不要先付这笔成本。
- 感知射手中心 y 偏 +4.3 像素仍未修；震荡 A 值依赖曲线在目标 x 的高度，这个偏差会直接变成振幅误差。

五、当前现场（2026-10-31 晚，未收尾）

- 收尾时已关闭游戏（taskkill 掉服务端 java，客户端随 run.sh 退出），避免明天端口 6112 被占用；房间配置是 1v3：Team1 两个 tester（同色，浮窗 idx 0/1），Team2 Agent Smith / Multivac / HAL。浮窗进程也已退出，本轮没有点 Fire。
- 浮窗最后一次 result：射手 idx 1，同色队友 [0]，首选 `-0.02366*(x + 8.53896) + 0.005*(x + 8.53896)^2`，exact 预测命中 [3,5,9]、友伤 0；该表达式已用 `click 330 494` + `paste` 写进公式框，敌方出现红色准星，但 Fire 未按。
- 窗口驱动实测：本机这次 `cclick 400 440` 点“Create Game”没有反应，`click 400 440` 成功；大厅“Add Computer Player”默认加到 Team 1，要把电脑换到 Team 2 点每行 x≈142 的箭头。Fire 的可靠点击方式本轮仍未验证完（`click 210 535` 两次只让角度显示从 51.7 变到 21.2/16.5，没有发射），下一轮先用 `click` 和 `cclick` 各试一次并截图确认。
- 明天继续：先点 Fire 验证这一发，再打完整局（只在所有 tester 阵亡后退出）。文档和代码均未提交，新增 tests/test_solver_ripple.py 和上述改动都还在工作区。

二十二、2026-11-01 快照：士兵 idx 统一为“截图从左到右”

一、问题

上一轮只在浮窗里加了 `overlay.reindex_left_to_right()`，感知层 `_label_soldiers` 仍然按 vendored 检测器的 `cv2.findContours` 扫描顺序编号。真实样本 `sample_capture.png` 的原始顺序是 px 672.6、271.7、729.3、305.2，和画面从左到右完全不一致。后果：

- `perception_probe.py --shooter-index/--allies`、`recommend.py --shooter-index/--allies` 的编号不是从左到右，和浮窗“士兵列表”对不上。
- 浮窗 `_result_is_current()` 和 `_live_shooter()` 用原始顺序的列表位置，而结果里的 `shooter_index` 是重排后的编号；两者不一致时，复制/粘贴会被误判成“射手/回合已变化”。
- 自动轮询状态栏“正在为射手 N 计算”的 N 也可能是原始顺序。

二、修改

1. `perception/state.py::_label_soldiers` 在标注队伍之前先按 `(px, py)` 排序一次，`index` 按排序后的位置赋值；调用方传入的 `shooter_index` / `ally_indices` 也从这一刻起统一按从左到右解释。不传 shooter 时仍回退到最左士兵（排序后就是 `0`）。
2. `overlay.reindex_left_to_right()` 保留为防御性空操作，供手工构造士兵列表的调用方使用；`_live_shooter()` 和自动轮询也先调用它，保证过期校验和结果编号同源。
3. `recommend.py` 的士兵表头改为 `px (left→right)`；`perception_probe.py` 的 `--shooter-index/--allies` 帮助文本写明从左到右、0 是最左。
4. 测试：`tests/test_perception_synthetic.py` 新增“打乱的轮廓顺序被重排为从左到右，手动 shooter/ally 编号同源”；`tests/test_perception_real_sample.py` 改为 shooter_index=1、ally=(0,)，并断言 px 单调递增且 index 等于位置。全套 160 passed。

三、口径和行为变化

- 现在 perception、recommend、probe、浮窗四处共用同一套 idx：截图 x 从左到右，0 是最左；同一列再按 y 排。名字牌颜色分组仍是首选的队友识别方式，idx 只作额外/回退。
- 旧的截图复盘记录、旧日志里的 idx 是原始轮廓顺序，不能和新编号直接对照；重放旧帧时按“第几个从左数”重新填。
- 士兵不移动，只有死亡会让队列左移；跨回合保存的 idx 仍会失效，开火前看当前帧的士兵列表。
- 射手中心 y 偏 +4.3 像素的标定尚未做，与本轮编号无关。

四、下一步（沿用第二十、二十一节，顺序不变）

1. 实机验证：开私人房，先确认浮窗的 idx 与画面从左到右一致，再验证 Fire 点击和“震荡增强”；只在所有人类士兵阵亡后退出。
2. 实机地形彩排和回合推进验证；感知基准集和射手中心 +4.3 像素标定。
3. MLP：GA 兜底已接（默认开），继续目标点软命中损失、DAgger/真实感知微调；暂不扩到两万状态。
4. E1 方法对比和 D0 到 D3 决策基线；一步安全和全局决策排在其后。

五、git 状态

仍未提交。本轮改动：`botmain/src/gwbot/perception/state.py`、`botmain/scripts/overlay.py`、`botmain/scripts/recommend.py`、`botmain/scripts/perception_probe.py`、`botmain/tests/test_perception_synthetic.py`、`botmain/tests/test_perception_real_sample.py`、`botmain/src/gwbot/perception/README.txt`、`README.md`、`botmain/README.txt`、`HANDOVER.md`。提交前照旧确认没有把 jar、第三方源码、截图、模型、数据集或 debug 输出带进来。

二十三、2026-11-01 快照：浮窗滚动、零命中拦截、确定性折线路径、MLP 目标点吸附

一、这一轮解决的问题

用户实测反馈三件事：浮窗不能上下滚动，底部选项看不到；GA 在看起来很容易的局面也出现 no_hit_candidate；MLP 输出大量乱打的表达式。下面按这三项记录根因和修改。

二、浮窗滚动

overlay.py 的 _build_ui 原来把所有控件直接 pack 进一个 720x700 的 Frame，内容高于窗口时底部被裁掉，且没有滚动。现在外层是 Canvas + 纵向 Scrollbar，所有控件放进 Canvas 内的内容 Frame；内容高度变化时更新 scrollregion，窗口宽度变化时同步内容宽度，鼠标滚轮通过 _on_mousewheel 滚动，内容装得下时滚轮是空操作。窗口最小尺寸仍是 620x500，默认 720x700。

三、确定性折线路径（GA 的必中兜底）

根因：GA 的种子族（poly/sin/abs/exp/ripple）和地形绕行种子只覆盖有限的形状；当一堵厚地形挡住直线、而弧线种子又刚好擦到地形时，GA 会在预算内返回 no_hit_candidate。参考项目 graphwar-aim（MIT）给出了另一条路：在“前向 x 纵向”网格上做 DAG 动态规划，避开障碍，再把折线编码成 abs() 公式。本项目按这个思路净室实现，没有复制其代码。

新增 botmain/src/gwbot/solver/path.py：

- 网格：前向步长 0.5、纵向步长 0.5 世界单位，起点固定 (0,0)，纵向最大跳变 2.0 单位（斜率 4），平滑惩罚 0.4/单位。
- 障碍：有 terrain_mask 时直接采样位图（含 3x3 邻域）；否则用感知圆，半径按 obstacle_margin_px + 0.35 单位膨胀。边不仅检查两端格子，还做精确“线段到圆”距离判定；位图模式沿边采样 5 个点。
- 奖励：命中半径内每列给 HIT_REWARD=60 乘目标权重，另有弱距离引导；格子不可达记 -inf。DP 回传最优路径，RDP 简化，经过的敌人目标处插入精确节点，再用 abs 公式输出 L*u + ΣB_i*abs(u-t_i)，其中 u=x-射手朝向坐标；常数项故意省略，客户端锚定士兵圆边缘时会抵消。
- PathGenome 实现 Genome 的 evaluate/evaluate_scalar/expression/expression_at/key/complexity，family 为新增的 Family.PATH（value="path"）。GA 不会随机生成或变异 PATH；repair/bounds 对 PATH 是空操作。
- solve_shots 在枚举目标子集后、GA 之前生成 path_candidates，并和 GA 候选一起做 exact 复核、legality 和友伤过滤。MLP 标签生成传 LEGACY_FAMILIES 时自动禁用 PATH，保证四头模型不会遇到未知家族。

验收（tests/test_solver_path.py，10 项）：直线可命中；半径 60px 大圆挡路时折线绕行并命中；全高墙返回空；两个目标可被一条折线同时命中；输出公式与折线仅差一个常数；terrain_mask 是权威地形；solve_shots 仍返回命中候选；受限家族时不出现 PATH；TEAM2 向左朝向同样可命中；`use_path=False` 时完全不调用规划器。

**它不是 GA。** `solve_shots` 现在是“确定性路径候选 + GA 搜索 + exact 复核 + 排序”的混合管线；`Family.PATH` 不会被随机生成、交叉或变异，`use_path=False`（`eval_ga.py` 的 `--no-path`）可以关掉它，用于纯 GA 消融和 E1 方法对比。README 里的 GA/MLP 对比仍应以纯生成器为准，路径候选作为共享安全层单独报告。

四、MLP 目标点吸附

learning/infer.py 的 rank_genomes 现在对每个 MLP 提案同时生成“原始 + 经 target_repairs 穿过最近 1–2 个敌人”的变体，再统一做坐标精修和 exact 复核；修复变体的置信度乘 0.5，因此同分时原始提案仍优先。这和 GA 验证阶段用的是同一套 target_repairs，不是新的模型。在保存帧上的对照：live_check2 的第 2/3 名从 0 命中变成命中，mlp_battle1 的第 2–4 名也能命中；仍然有整帧全灭的情况（例如被地形挡住的 test2/ga_battle1），这时必须依赖 GA 兜底。浮窗的“MLP失败兜底GA”默认开启；如果关掉且全部候选 0 命中，现在会阻止复制/粘贴。

五、浮窗的其他改动

- MLP 模式只要有任一候选命中，就从列表里删掉 0 命中的候选；全灭时保留并标灰（miss 标签），复制/粘贴会被拒绝并提示开启兜底或提高预算。
- 候选表 family 列把 path 显示为“折线”、ripple 显示为“震荡”。
- 每次求解把当前帧写到 debug/recommend/last_turn.png；无击杀且无地形候选时另存 failed_turn.png 和 failed_state.json（射手、朝向、队友、detected、targets_px、obstacles_px、stop_reason），下次遇到“明明很简单却找不到解”可以直接离线重放。
- overlay_log.jsonl 的 result 事件新增 obstacles_px 和 targets_px，便于复盘。

六、官方内置机器人和参考项目的结论

官方内置 ComputerPlayer（references/oss/graphwar-aim-assist，GPLv3，只读参考，不复制代码）：它没有神经网络或学习权重。每个士兵维护 50 个波兰表达式树，5 个原样保留、25 个从高适应度个体变异、20 个两两交叉；每代用游戏自己的 Function.processFunctionRange 精确判定命中。适应度是每个敌方命中 +2,000,000、友方命中 -2,000,000，再对所有存活敌人加 1,000,000 - 曲线采样点到最近敌人的最小距离平方；代数等于机器人等级，剩余时间不足 3–5 秒时提前提交。它的“巧妙多杀”来自表达式树能生成任意嵌套的 sin/多项式形状，以及距离项把整个种群往敌人附近拉，而不是来自某个模型。

graphwar-aim（MIT）：按列 DAG 动态规划 + 精确线段圆盘相交 + 粗到细网格 + margin 放松 + RDP 简化和 abs() 公式。这一轮的 path.py 采纳的就是这条思路。

GraphBot（MIT）：符号表达式树 GA 和闭式多项式岭回归；closed-form 多项式可以直接在种子阶段使用，后续可考虑加入。

许可证边界不变：只借鉴思路，GPL 代码不进核心；jar 和 references/oss 下的源码不提交。

七、测试和已知边界

全套 173 passed（新增 test_solver_path.py 10 项，test_learning_infer.py 增 1 项，MLP 目标损失 2 项）。保存帧复跑 solve_shots 仍有命中（live_check2 3 个、test2_battle1 1 个、ga_battle1 3 个、mlp_battle1 3 个、seq1 3 个），路径规划增加约 5–50ms。

边界：path.py 在 terrain_mask 模式下按位图采样，圆列表模式下按圆膨胀，两者都还没有在真实爆炸后的多回合地形上验证；折线起点可能非常陡（大圆正前方挡路时约 -76 度），实机对感知误差更敏感；MLP 仍可能出现整帧全灭，本轮只加了吸附和兜底，没有重训模型；零命中拦截只影响浮窗，CLI 仍会打印 MLP 的未命中候选。

八、下一步

1. 实机复测：开游戏和浮窗，先用“士兵列表”确认从左到右编号，再在有多块地形的局面观察折线候选；找不到解时把 debug/recommend/failed_turn.png 留下，离线用 failed_state.json 重放。
2. MLP 目标点软命中损失：只在敌人 x 附近约束曲线，而不是整段 0.5 到 40；配合本轮的目标点吸附再看 top-1/top-5。
3. DAgger：用 solve_shots（含折线）给真实感知状态补标签，做小规模微调；在真实数据上验证后再考虑扩数据集。
4. 把 MLP 提案作为 GA 的初始种子（而不是全灭后冷启动 GA），并统计兜底比例。

九、git 状态

仍未提交。本轮新增 botmain/src/gwbot/solver/path.py、botmain/tests/test_solver_path.py；改动 solver/families.py、solver/solve.py、solver/__init__.py、learning/infer.py、scripts/overlay.py、tests/test_learning_infer.py 和文档。截图、模型、数据集、debug 输出继续不进版本库。

二十四、2026-11-01 第二轮：浮窗实测、目标点损失负结果、MLP 种子兜底

一、浮窗界面：实机截图验证

上一轮的 Canvas 滚动在真实窗口上重新截图验证过（debug/recommend/ui_fixed_before.png / ui_fixed_after.png，不进版本库）。发现并修掉两个问题：

- 右侧“忽略同侧警告（危险）”在 150% DPI、720 px 宽窗口下被裁掉。把它从工具行移到第二行按钮组，文字缩短为“忽略同侧警告”。
- Treeview 的“声明友伤”表头过窄。固定列宽改为 rank 26 / hits 48 / friendly 66 / side 38 / angle 52 / family 40 / source 44，表达式列 stretch，最小 110；状态、帮助、详情和页脚标签的 wraplength 随 Canvas 宽度动态调整。
- `_place_window` 现在打印 screen / dpi / tk scaling / geometry 到 stdout，方便下一轮遇到 DPI 问题时确认（本机 screen=1920x1080、dpi=144、tk_scaling=2.00、geometry=720x700）。

注意：外部工具用 GetWindowRect/PrintWindow 测窗口时必须先调用 SetProcessDpiAwareness(2)，否则看到的是 96 DPI 虚拟化后的 480x466，不是真实尺寸。这也是上一轮误以为窗口只有 495 px 宽的原因。

二、实机端到端

游戏客户端和浮窗都实际启动并测试：

- 在房间里点右下角绿色对勾开始对局（坐标约 680,545，Capture 逻辑坐标），倒计时后进入 2v2（自己“1”两名士兵，Wolfram 两名士兵）。
- 浮窗自动检测红圈并求解，`overlay_log.jsonl` 记录：2026-11-01T01:41:42Z，射手 idx 1 @(264.5,209.5)，队友 [0]，检测 4 名士兵（px 141.9 / 264.5 / 464.9 / 725.9，idx 从左到右），2044 次评估、42 次 exact、5 个候选，首选命中 idx 3。
- 更早一次 01:14:22Z 的结果里，首选就是一条 `Family.PATH` 的 abs 折线公式，预测命中 idx 2 和 3，说明确定性路径候选在真实对局里确实会进入推荐（不是只在单测里存在）。
- 浮窗尚未自动开火；复制/粘贴和 Fire 仍需人工确认。

三、MLP 目标点损失：两次实现和负结果

第一版（直接约束）：对每个标签的 hit_set，比较预测曲线在该敌人 x 处的高度与敌人高度，超出 7 px 半径才惩罚。结果：

- 标签自己的曲线在这项指标上 p90 误差 7.9 世界单位、均值 2.15，说明“曲线在敌人 x 处必须等于敌人高度”本身不成立：陡曲线可以在邻近 x 处命中敌人。
- 该辅助项按 family_correct 门控后，错误家族的头没有这项损失，反而看起来更便宜，WTA 选头被系统性带偏。target_weight=1.0 时家族准确率从 1.00 掉到 0.66。
- 修复：辅助损失不再参与 WTA 选头，先用 CE + 参数 Huber 选头，再把辅助项加到被选中的头上。

第二版（敌人邻域曲线损失，v10）：只在命中敌人 x 的 ±2.0 世界单位内的固定采样点比较预测曲线与标签曲线，目标是标签自身，所以有效标签零损失。训练 target_weight=0.5、150 epoch、hidden 512，家族准确率保持 1.000，但评估结果：

    split          v1 top-1/top-5    v10 top-1/top-5
    val            0.433 / 0.933     0.313 / 0.867
    test_id        0.417 / 0.933     0.277 / 0.890
    ood_density    0.300 / 0.880     0.200 / 0.860
    ood_teams      0.570 / 0.950     0.420 / 0.960

结论：v10 不作为主线，不替换 mlp_v1；曲线/目标级辅助损失在 2200 状态上仍没有把参数回归的精度拉起来。保留 `target_weight` 开关和实现，供以后 DAgger/更多数据时复测；models/mlp_v10_target.npz 只留在本地，不进版本库。

四、MLP 提案作为 GA 种子

`SolveConfig` 新增 `seeds`，`infer_context` 的 GA 兜底现在把 MLP 的 K 个提案作为初始种群，而不是冷启动：

- 20 个 id 合成状态、0.25 s / 0.5 s 预算：冷启动和种子都是 20/20 命中，平均耗时基本一致。
- 5 张保存实机帧：两者都全部命中。
- 当前没有证据表明种子带来提升，但也没有回退；保留为低风险改动，后续在更小预算和更难的真实状态上再统计“兜底比例/耗时”。

五、测试

全套 173 passed。新增：MLP 目标损失梯度校验（单头 abs 家族、raw=0 避免 Jacobian 信赖域裁剪）、目标损失使敌人邻域误差下降的对照训练、`use_path=False` 不调用规划器。测试里也记录了一个经验：曲线/目标损失的有限差分必须在 Jacobian 未被 CURVE_JAC_LIMIT 截断的参数点做，否则比较的是代理梯度而不是真实导数。

六、下一步

1. 继续实机：至少打完整局，验证折线候选真正开火后的命中；用浮窗日志和 last_turn.png 复盘。
2. DAgger：用 solve_shots（含折线）给当前 MLP 在真实感知状态上补标签；先小规模，不扩两万状态。
3. E1 方法对比和 D0–D3 决策基线；纯 GA 用 `--no-path`，MLP 单独评估时关闭 GA 兜底，路径候选作为共享安全层单独报告。
4. 目标点/曲线损失暂不再调参，除非 DAgger 后数据分布明显变化。

七、git 状态

仍未提交。本轮改动：solver/solve.py（seeds、use_path 已在前一节）、scripts/overlay.py（响应式布局、滚动、零命中拦截、诊断帧/几何日志、DPI 诊断）、learning/curves.py（curve_at、predicted_curve_at）、learning/tensors.py（hit_dx/dy/mask）、learning/mlp.py（target_weight/target_region_width、WTA 选头修复）、learning/infer.py（目标点吸附、MLP 种子）、scripts/train_mlp.py、scripts/eval_ga.py、tests/test_learning_mlp.py、tests/test_learning_infer.py、tests/test_solver_path.py 和文档。模型、数据集、截图、debug 输出不进版本库。

二十五、2026-11-01 第三轮：验证式推理评估口径、参数扫描、E1 pilot

一、发现：旧评估口径和浮窗实际路径不一致

`eval_mlp.py` 一直用 `evaluate.py::evaluate_record`：按网络置信度排序，只做坐标精修、不做目标点吸附，所以 v1 的 test_id 数字是 top-1 41.7% / top-5 93.3%。浮窗和 `infer_context` 实际走的是另一条路：每个 MLP 提案先生成 target_repairs 变体（穿过最近 1–2 个敌人），再做坐标精修，最后按 exact 命中数排序。两者不能混用。

新增 `eval_mlp.py --verified` 和 `evaluate_record_verified`，按浮窗路径评估。v1 实测：

    split              top-1   top-5   mean best kills   friendly   耗时
    val                1.000   1.000   1.35              0.000      248 ms
    test_id            1.000   1.000   1.33              0.000      254 ms
    test_ood_density   1.000   1.000   1.22              0.000      206 ms
    test_ood_teams     1.000   1.000   1.84              0.000      287 ms

重要口径：合成 benchmark 保证每个状态至少一条无遮挡通道，所以这组 100% 是上限，不是实机命中率；真实感知帧仍会出现 MLP 全灭，必须依赖 GA/折线兜底。旧的 41.7% 是“网络置信度排序”的指标，仍然保留，不要拿它和 --verified 比较。

二、推理参数扫描

在 test_id 前 100 条上扫描 `refine_rounds` 和 `target_fits`（目标点吸附的敌人数）：

    rounds=3 fits=0   top1 0.920   101 ms
    rounds=3 fits=2   top1 1.000   254 ms
    rounds=5 fits=2   top1 1.000   303 ms
    rounds=8 fits=2   top1 1.000   329 ms
    rounds=5 fits=3   top1 1.000   345 ms
    rounds=8 fits=3   top1 1.000   373 ms

结论：目标点吸附是关键（fits=0 明显下降），精修轮数 3 轮已经饱和，加到 5/8 只增加耗时。默认保持 `refine_rounds=3, target_fits=2`；`infer_record` / `infer_context` 已把这两个参数暴露出来，方便以后复测。全量四份 split 的结果见上一节表格。

三、v10 目标点损失在验证式口径下的复测

v10（target_weight=0.5、敌人邻域曲线损失）在旧置信度口径下退步（test_id top-1 27.7%、top-5 89.0%）。改用 --verified 后：val top-1 1.000、test_id 0.997、test_id 友伤 0.010、平均最佳击杀 1.39；v1 是 1.000 / 0.000 / 1.33。结论：v10 在最终输出上和 v1 基本持平，但没有收益且友伤略高，不替换 v1；target_weight 实现保留为实验开关。

四、E1 pilot

新增 `scripts/e1_compare.py`：在同一批合成 ShotContext 上对比四种生成器：

- ga：纯 GA，`use_path=False`；
- ga_path：GA + 确定性折线候选；
- mlp：浮窗验证式推理，无 GA 兜底；
- mlp_ga：MLP + 种子 GA 兜底。

命令：

    py -3 scripts/e1_compare.py --splits id,ood_density,ood_teams --count 8 --budgets 250,500,1000,2000

2026-11-01 pilot（每 split 8 状态，seed 0）的关键数字（平均最佳击杀 / p50 延迟）：

    split         budget   ga            ga_path        mlp            mlp_ga
    id            250      1.25/171ms    1.25/199ms     1.25/220ms     1.25/222ms
    id            2000     1.38/239ms    1.38/277ms     1.25/216ms     1.25/212ms
    ood_density   250      1.12/173ms    1.25/210ms     1.12/188ms     1.12/190ms
    ood_teams     250      1.75/266ms    2.38/340ms     1.75/274ms     1.75/276ms
    ood_teams     2000     2.12/1652ms   2.50/1691ms    1.75/284ms     1.75/278ms

所有方法、所有预算的 top-1 命中率都是 1.000，合成状态已经饱和，命中率无法区分方法。能看出的差异：

- MLP 延迟稳定在 180–290 ms，击杀数不随预算增长；GA 延迟随预算增长，ood_teams 的击杀数从 1.75 升到 2.12；
- 折线候选主要提升多杀：ood_density 稳定 +0.13，ood_teams 低预算就 +0.63；
- mlp_ga 在这批状态上和 mlp 完全一样，因为 MLP 每个状态都至少有一个命中，GA 兜底从不触发。

这些数字只能证明 pilot 管线正确，不能当作 E1 结论。下一步需要更难的 split（去掉保证清空通道的合成器，或真实感知帧），否则命中率会一直饱和。

五、其他改动

- MLP 提案全灭时，浮窗现在也会跑地形 fallback（以前只在候选列表为空时跑）；0 命中的击杀候选仍然禁止复制/粘贴。
- 新增 `test_extra_seeds_are_accepted_by_the_facade`，覆盖 SolveConfig.seeds；全套 174 passed。
- 文档：README、botmain/README.txt、learning/README.txt 同步了 --verified、参数扫描、v10 负结果和 E1 pilot。

六、下一步

1. 做“困难 E1 split”：合成器不再保证清空通道，或用真实感知帧 + 人工修正；先跑 30–50 个状态，确认命中率能拉开差距，再扩到正式 E1。
2. DAgger：用 solve_shots（含折线）给 MLP 在真实感知/困难状态上补标签，先小规模微调，再看 --verified 数字是否变化。
3. 实机继续打完整局，重点验证折线候选开火后的命中，以及多回合地形变化；保留 failed_turn.png / failed_state.json。
4. 暂时不再调 target/curve 损失；没有新数据之前，v1 + 目标点吸附 + GA 兜底就是当前主线。

七、git 状态

仍未提交。本轮新增 scripts/e1_compare.py、debug/e1_pilot 输出（debug 不进版本库）；改动 learning/evaluate.py、learning/infer.py、scripts/eval_mlp.py、scripts/overlay.py、src/gwbot/learning/README.txt、botmain/README.txt、README.md、HANDOVER.md、tests/test_solver_path.py。模型、数据集、截图继续不进版本库。

二十六、2026-11-01 第四轮：困难 E1 split 和可区分的方法对比

一、问题

标准合成 benchmark 保证每个状态至少一条清空通道，所以上一轮 E1 pilot 所有方法、所有预算命中率都是 1.000，无法比较。需要一个更难的 split。

二、实现

`gwbot/eval/benchmark.py` 的 `generate_state` / `generate_benchmark` 新增 `difficulty="normal" | "hard"`：

- hard 模式跳过 `_clear_corridor`，随机地形可以封死所有直线；
- 障碍数量变成 `round(count * 1.8) + 6`，半径用 dense 档（最大 5.5 世界单位）；
- state_id 加 `-hard-` 后缀，normal 的 id 和旧数据完全不变；
- 重新统计：id 的 30 个 hard 状态里，只有 16 个还能被一条直线命中（normal 是 30/30）。

`scripts/e1_compare.py` 新增 `--hard` 和 `--noise-px`。`--noise-px` 对射手、每个目标、每个障碍的截图坐标加高斯噪声（障碍半径也加小噪声），用来近似 P2 感知误差；同一 seed 可复现。

测试新增 `test_hard_benchmark_skips_the_corridor_guarantee`（hard 确定性、id 后缀、障碍布局确实不同）。全套 175 passed。

三、hard id pilot（30 状态，seed 0）

    method    budget   hit/top1   mean best kills   p50      p95
    ga        250      0.800      0.97              343 ms   695 ms
    ga_path   250      0.833      1.10              362 ms   727 ms
    mlp       250      0.667      0.83              169 ms   279 ms
    mlp_ga    250      0.833      1.00              236 ms   631 ms
    ga        1000     0.800      1.13              810 ms   1345 ms
    ga_path   1000     0.833      1.20              853 ms   1386 ms
    mlp       1000     0.667      0.83              164 ms   268 ms
    mlp_ga    1000     0.833      1.00              231 ms   974 ms

按状态核对 1000 ms 结果：30 个状态里 25 个至少被一种方法解开（另外 5 个所有方法都失败，视为地形封死）。在这 25 个可解状态上：

    ga_path  25/25   （达到上限）
    ga       24/25
    mlp      20/25   （漏掉的 5 个中有 5 个 GA 能解）
    mlp_ga   25/25

结论：

- 困难状态第一次把方法拉开：MLP 单独 0.667，GA 0.800，GA+折线 0.833；折线在可解上限上补齐了 GA 漏掉的那一个状态。
- MLP+GA 兜底恢复到 0.833（25/25），p50 231 ms，但触发兜底的少数状态把 p95 拉到 974 ms；这是“MLP 先跑、失败才 GA”的预期成本形状。
- GA 的命中率在 250→1000 ms 没有上升，但平均击杀上升（0.97→1.13，加折线 1.10→1.20）；更多预算主要换多杀，不是换“有无解”。
- 这组数字仍然只覆盖 hard id 合成状态，不能当实机；5 个全灭状态说明困难集里确实有不可解地图，比较时看相对值。

四、感知噪声

`--noise-px 1.5`（射手、目标、障碍坐标加高斯噪声，障碍半径加 0.1 倍小噪声）的 hard id 30 状态、1000 ms pilot：

    method    hit/top1   mean best kills   p50      p95
    ga        0.833      1.17              774 ms   1376 ms
    ga_path   0.867      1.23              788 ms   1425 ms
    mlp       0.667      0.77              171 ms   272 ms
    mlp_ga    0.933      1.03              236 ms   1072 ms

按状态核对：30 个状态里 28 个至少一种方法可解。ga 25/28、ga_path 26/28、mlp 20/28、mlp_ga 28/28。也就是说：

- 噪声把 GA/折线的可解率从 25/25 拉低到 26/28，MLP 仍然只解 20/28；
- MLP 漏掉的 6 个状态里，GA+折线能解全部 6 个；MLP+GA 兜底因此达到 28/28，也就是这批状态的并集上限；
- 兜底形状：p50 236 ms（多数状态只跑 MLP），p95 1072 ms（触发 GA 的状态）；
- 噪声下 MLP 的命中数没有继续下降（仍 20/30），但漏掉的具体状态变了；这说明 MLP 的失败主要是分布/形状问题，不是单纯对 1.5 px 噪声敏感。

五、下一步

1. 用 hard + noise 作为 E1 的正式难度档，再补 ood_density/ood_teams 的 hard 版本；正式 E1 至少 30–50 状态、四档预算，并把“并集上限”一起报告。
2. DAgger：用 solve_shots（含折线）给 MLP 在 hard 状态上补标签，先做 100–200 个状态的小规模 warm-start 微调，再用 --verified 评估。脚本已加 `scripts/dagger_labels.py`。
3. 实机继续验证折线候选的命中；目前实机仍未打完整局。

六、git 状态

仍未提交。本轮改动：gwbot/eval/benchmark.py、scripts/e1_compare.py、scripts/dagger_labels.py、tests/test_solver_v2.py、README、botmain/README.txt、HANDOVER.md；debug/e1_hard_dense、debug/e1_hard_noise 输出不进版本库。

五、下一步

1. 噪声 pilot 落地后，把 hard + noise 作为 E1 的正式难度档；再补 ood_density/ood_teams 的 hard 版本。
2. DAgger：用 solve_shots（含折线）给 MLP 在 hard 状态上补标签，先做 100–200 个状态的小规模 warm-start 微调，再用 --verified 评估。
3. 实机继续验证折线候选的命中；目前实机仍未打完整局。

六、git 状态

仍未提交。本轮改动：gwbot/eval/benchmark.py、scripts/e1_compare.py、tests/test_solver_v2.py、README、botmain/README.txt、HANDOVER.md；debug/e1_hard_dense 输出不进版本库。

二十七、2026-11-01 第五轮：DAgger pilot（负结果）

一、做法

新增 `scripts/dagger_labels.py`：

1. 生成 120 个 hard id 状态（difficulty="hard"，seed 9000，与 E1 的 seed 0 地图不重叠）；
2. 对每个状态跑当前 MLP 的验证式推理（无 GA 兜底）；
3. 只保留“所有 MLP 候选都 0 命中”的状态，用 `solve_shots`（GA + 折线，1 秒预算）打标签；
4. 标签经过 `record_from_state` 的 rounded-record 重放校验，按 80/20 分 train/val。

踩到一个必须记住的坑：`solve_shots` 默认会返回 `Family.PATH` 的折线候选，而 MLP 只有四族输出头。`record_from_state` 会把 path 标签写进 JSONL，`records_to_tensors` 随后报 `unknown family 'path'`。修法是在 dagger 脚本里把非 `LEGACY_FAMILIES` 的候选过滤掉；已有数据也做了同样的清洗（path 标签删除，记录保留其余四族标签）。以后任何给 MLP 造标签的地方都要显式限制四族。

二、数据

120 个 hard 状态：

    MLP 已解                92
    MLP 全灭、进入标签       28
    其中 GA 也找不到合法解   14（label_failed）
    最终记录                 14（train 11 / val 3）

信息量很低：hard 状态下 MLP 的失败率和 GA 的失败率都高，真正能提供新监督的只有 14 个状态。

三、训练和评估

从 `mlp_v1.npz` warm-start，60 epoch、lr 3e-4、batch 64，训练 3 秒，得到 `models/mlp_v11_dagger.npz`（只留本地，不进版本库）。

标准 split、--verified：

    split      top-1   mean best kills   v1 best kills
    val        1.000   1.33              1.35
    test_id    1.000   1.30              1.33

hard id、seed 0（训练没见过这些地图）、MLP 单独：

    model              hard MLP hit    mean kills   耗时
    v1                 20/30 (0.667)   0.83         约 170 ms
    v11_dagger         19/30 (0.633)   0.77         约 207 ms

结论：**DAgger 这一版没有带来提升，hard 上还略差**。原因不是管线错误，而是 14 条新监督太少，且 hard 状态里一半是 GA 也解不了的（不可解地图），真正的“可学失败”只有 14 个。不能把这次 fine-tune 当 DAgger 的最终结论，也不替换 v1。

四、第二版 DAgger（partial + 合并训练）

`dagger_labels.py` 新增：

- `--keep-partial`：除了 MLP 全灭，也保留“MLP 有命中但 solver 击杀更多”的状态；
- `--fast-label`：12 代、36 种群、1200 评估、少量 repair，用于大批量扫描；
- 标签生成直接 `families=LEGACY_FAMILIES, use_path=False`，从源头避免 path 标签。

`train_mlp.py` 新增 `--extra-data`，`tensors.load_split_many` 把 `data/mlp` 和 DAgger 目录的 train/val 合并，不需要复制 JSONL。

150 个 hard 状态、500 ms 预算的 partial 扫描：

    MLP 已解               116
    有效记录                41（train 33 / val 8）
    其中 partial 改进       约 27
    label_failed            0

合并原 train（1400 条）从 v1 warm-start 60 epoch、lr 3e-4，训练 61 秒，得到 `mlp_v12_dagger2.npz`。结果：

    split       top-1   best kills   friendly
    val         1.000   1.34         0.007
    test_id     1.000   1.37         0.007

hard id seed 0、MLP 单独：

    model          hard hit    mean kills   耗时
    v1             20/30       0.83         175 ms
    v11 (14 条)    19/30       0.77         161 ms
    v12 (41 条)    20/30       0.87         174 ms

结论：扩到 41 条 partial 标签后，hard 命中率仍与 v1 持平（20/30），平均击杀 +0.04，但分布内友伤从 0 升到 0.7%。**仍然不作为默认模型**。这说明当前 hard 失败不是单纯标签数量问题：要么需要更接近真实感知/地形的状态分布，要么需要 MLP 之外的路径/GA 兜底（E1 显示兜底能到可解上限）。v12 只留本地，供后续对比。

五、测试和 git

全套 176 passed（新增 `test_load_split_many_merges_extra_directories`）。本轮新增 `scripts/dagger_labels.py` 的 `--keep-partial`/`--fast-label`、`train_mlp.py --extra-data`、`tensors.load_split_many`；改动 README、botmain/README.txt、learning/README.txt、HANDOVER.md。数据目录 `data/mlp_dagger`、`data/mlp_dagger2`、模型 `models/mlp_v11_dagger.npz`、`models/mlp_v12_dagger2.npz` 都不进版本库。

二十八、2026-11-01 第六轮：真实感知帧对照

一、新增脚本

`scripts/eval_real_frames.py` 把真实保存帧的评估固化下来：PrintWindow 保存的 PNG → 感知 → 红圈定位射手 → 圈心修正 → ShotContext → 四种生成器（ga / ga_path / mlp / mlp_ga）。默认除射手外都当敌人（`--solo` 语义），可用 `--allies` 指定已知队友；没有红圈的帧直接跳过。输出 `debug/eval_real/real_frames.jsonl` 和 summary。

这不是合成状态：坐标来自真实检测，有 +4.3 px 中心偏差（圈心修正在脚本里同样应用）、真实地形和真实士兵布局。

二、结果（6 个有红圈的保存帧，1000 ms 预算）

    method    frames   hit/top1   mean best kills   friendly   p50      p95
    ga        6        1.000      1.50              0.000      1104 ms  1567 ms
    ga_path   6        1.000      1.50              0.000      1162 ms  1427 ms
    mlp       6        0.667      1.00              0.000      248 ms   356 ms
    mlp_ga    6        1.000      1.33              0.000      399 ms   1604 ms

逐帧：MLP 只在 `test2_battle1.png` 和 `ga_battle1.png` 全灭（都是射手在右侧、facing=-1、4 士兵）；这两帧 GA 和兜底都能命中。`fire_battle1.png` 上 GA 拿到 2 杀、MLP 只拿到 1 杀。折线候选在这 6 帧上没有增加命中（GA 本来就能解），说明它主要解决的是合成 hard 状态里被地形封死的情况。

三、解释

- 真实帧上 MLP 单独 **4/6**，明显低于合成 test_id 的 100%；这与之前实机 1v1 的观察一致。目标点吸附和 exact 排序能救回一些状态，但救不了全部。
- 兜底后 **6/6**，平均击杀 1.33，代价是命中兜底的两帧各多花约 1 秒（p95 1604 ms）；其余四帧仍是约 250–400 ms。
- GA/GA+path 稳定但慢（p50 约 1.1 秒），折线版没有额外收益。
- 样本只有 6 帧，且默认 solo（真实队友会被当敌人，目标数偏多）；这是回归检查，不是实机命中率结论。

四、下一步

1. 用真实对局持续积累帧，至少几十帧，并标注队友；把 `--allies` 用起来，否则命中率会偏乐观。
2. 用真实帧做 MLP 的验收集（不训练），看目标点吸附后的失败模式：是家族形状不对、地形挡死，还是编码里缺少地形细节。
3. 实机打完整局，验证“折线候选真正开火后命中”和地形 write-back。

五、git 状态

仍未提交。本轮新增 `scripts/eval_real_frames.py`；debug/eval_real 输出不进版本库。全套 177 passed。

二十九、2026-11-01 第七轮：感知中心偏差测量和可选校正

一、工具

新增 `scripts/perception_stability.py`：

- 输入 `--frames a.png,b.png` 或 `--window Graphwar --captures N`；
- 对每帧用红圈定位当前射手，计算 `ring_centre - detected_centre`，同时记录士兵/障碍数量、plot_rect；
- 输出 `debug/perception_stability/samples.jsonl` 和 `summary.json`，可 `--save-frames` 保存实时帧。

红圈是游戏画的局部真值，不需要人工标注；这是目前最便宜的真实感知偏差样本。

二、测量结果（6 张有红圈的保存帧）

    samples=6
    bias_dx_mean=-0.060   bias_dx_std=0.777
    bias_dy_mean=-4.763   bias_dy_std=0.207
    |bias| median=4.936   p95=4.966 px
    soldiers=4..10        obstacles=12..18
    plot_rect_unique=1

结论：检测中心在 y 方向系统性偏下约 4.76 px，x 方向基本无偏；与 2026-10-27 真实试射拟合的 +4.3 px 一致。6 帧的 |bias| 非常稳定（p95 4.97），说明这是检测器/轮廓质心的固定偏差，不是随机噪声。实时捕获测试时游戏不在战斗中（5 次都 no soldiers），所以这一轮只有保存帧数字。

三、代码改动

1. `perception/state.py` 新增常量 `MEASURED_CENTRE_BIAS_PX = (0.0, -4.76)`，并给 `build_state` / `capture_state` / `analyze_image` 增加 `centre_offset_px` 参数（默认 `(0,0)`，保持所有旧调用和测试不变）。偏移同时作用于 `px/py` 和世界坐标 `x/y`（世界坐标换算用 `world_scale_per_pixel`；这里踩过一次单位错误：它返回的是“世界单位/像素”，应乘而不是除）。
2. `perception_probe.py` 新增 `--centre-offset "0,-4.76"`，可在没有红圈参考的离线截图上手动校正。
3. 浮窗和 `recommend.py` 仍然用红圈做整帧校正（更好），不需要叠加这个偏移；如果调用方没有红圈，显式传 `MEASURED_CENTRE_BIAS_PX` 即可。
4. 新增 `test_centre_offset_shifts_pixels_and_world_coordinates`，覆盖像素和世界坐标的同步偏移；全套 177 passed。

四、边界

- 6 帧都来自同一会话/分辨率，偏差可能随窗口缩放、主题和士兵颜色略变；正式标定仍需要企划要求的 300 张基准集和 100 张人工修正。
- 红圈本身有 1–2 px 的绘制/抗锯齿误差，4.76 不是绝对真值，只能当默认先验。
- 障碍半径和坐标区的偏差还没有用同样方法测量；`plot_rect_unique=1` 只说明这批帧的检测矩形稳定。

五、下一步

1. 采集更多真实帧（不同分辨率、缩放、士兵数和遮挡），用 `perception_stability.py` 统计偏差分布，再决定是否把 `MEASURED_CENTRE_BIAS_PX` 设为默认。
2. 做基准集标注工具：每帧保存检测结果模板，人工修正后重放，计算召回率、误检率和中心误差；这是第 1–2 周剩下的验收项。
3. 把真实帧回归和感知偏差统计加入交接检查清单，每轮改动感知阈值后重跑。

六、git 状态

仍未提交。本轮新增 `scripts/perception_stability.py`；改动 `perception/state.py`、`perception_probe.py`、`tests/test_perception_synthetic.py` 和文档。debug 输出不进版本库。

三十、2026-11-01 第八轮：感知基准集工具链

一、做了什么

新增 `src/gwbot/perception/benchmark.py`（纯度量）和 `scripts/perception_benchmark.py`（IO/CLI）：

- `template --frames a.png,b.png --data data/perception_benchmark`：对保存帧跑检测，写出可编辑的 `labels/<frame>.json`，并把原图复制到 `frames/`。模板里是截图像素坐标：soldiers `[px,py]`、obstacles `[px,py,r_px]`、plot_rect，`verified=false`。
- `evaluate --data ...`：读 labels，重新跑检测，按最近邻贪心匹配（默认士兵 20 px、障碍 40 px）计算士兵/障碍的召回率、误检率、中心误差中位数/p95、半径误差、plot_rect 误差；只汇总 `verified=true` 的帧。低于默认阈值（召回/精确率 98%、中心中位数 2 px）退出码为 1；没有 verified 帧退出码为 2 并提示人工修正。
- `synthetic --count N`：生成带精确标签的合成帧，自测整条链路。
- 度量函数有 3 项单元测试（贪心一对一匹配、单帧指标、只汇总 verified）。

数据布局：

    data/perception_benchmark/
        frames/*.png
        labels/*.json
    debug/perception_benchmark/{rows.json,summary.json}

二、自测结果

`synthetic --count 3 --seed 0`：

    synthetic_000  soldiers r=1.000 p=1.000 err_med=0.85px  obstacles r=1.000 p=1.000 rect_err=1.0
    synthetic_001  soldiers r=1.000 p=1.000 err_med=0.56px  obstacles r=1.000 p=1.000 rect_err=1.0
    synthetic_002  soldiers r=1.000 p=1.000 err_med=0.72px  obstacles r=1.000 p=1.000 rect_err=1.0
    PASS

真实帧模板已为 6 张保存帧生成（live_check2、test2_battle1、ga_battle1、mlp_battle1、seq1-field-test、fire_battle1），全部是 `verified=false`。直接 evaluate 会显示 RAW 行（检测自己和自己比，必然 1.000），并退出码 2 提示“edit labels/*.json and set verified=true”。这是故意的：没有人工修正的数字不能当基准。

三、边界

- 工具链完成不等于基准集完成；企划要求 300 张真实截图、其中 100 张人工修正，目前只有 6 张模板。
- 障碍按圆匹配，真实地形被炸后不是圆；基准集应优先用未开火的地形，或把多回合地形单独建集。
- 士兵匹配容差 20 px 对漏检/误检的判定很宽松；正式报告应同时看未匹配列表，而不是只看召回率。
- plot_rect 误差只取四边最大绝对差，不反映宽高偏差方向。

四、下一步

1. 人工修正这 6 张模板（把 verified 改 true），跑一次 evaluate，确认真实帧上的召回/误检/中心误差。
2. 按企划扩到 300 张（不同分辨率、缩放、士兵数、地形密度和遮挡），其中 100 张人工修正；每轮改感知阈值后重跑。
3. 把 `perception_benchmark.py evaluate` 加进交接检查清单；没有 verified 帧时不要引用任何感知指标。

五、git 状态

仍未提交。本轮新增 `src/gwbot/perception/benchmark.py`、`scripts/perception_benchmark.py`、`tests/test_perception_benchmark.py`；改动 README、botmain/README.txt、HANDOVER.md。data/perception_benchmark 和 debug 输出不进版本库。全套 180 passed。

三十一、2026-11-01 第九轮：D0-D3 选择基线

一、做了什么

新增 `src/gwbot/decision/policies.py` 和 `scripts/decision_baseline.py`。所有策略共用同一个 `solve_shots` 候选池，只改变“选哪一个”，因此这是纯选择实验：

- D0 random：候选池均匀随机，固定 seed 可复现；
- D1 nearest：最近被击杀敌人的距离优先；
- D2 highest threat：最大化击杀目标的威胁值（当前 skill_prior=1、urgency=1，目标权重当价值）；
- D3 threat+exposure：D2 减去暴露惩罚。暴露用 `sim.engine.advance` 应用弹坑和死亡后，`terrain_shot.LaneBaseline` 统计仍然打开的敌人→我方通道数；这是几何代理，不是最终的发现概率增量。

脚本对每个状态只求解一次候选池，再让四个策略各选一次，记录击杀数、威胁值、暴露、友伤、距最近敌人距离；D0 另算候选池的均匀期望。输出 `debug/decision_baseline/selection.jsonl` 和 summary。

二、结果（20 状态、1000 ms、top-k 8、暴露惩罚 1.0）

id 分裂：

    policy  coverage  kills  threat  exposure  threat_ratio  friendly
    d0      1.000     1.50   1.50    0.65      0.958         0.000
    d1      1.000     1.60   1.60    0.50      1.000         0.000
    d2      1.000     1.60   1.60    0.50      1.000         0.000
    d3      1.000     1.60   1.60    0.30      1.000         0.000

hard 分裂：

    policy  coverage  kills  threat  exposure  threat_ratio  friendly
    d0      0.800     1.38   1.38    0.44      0.938         0.000
    d1      0.800     1.50   1.50    0.31      1.000         0.000
    d2      0.800     1.50   1.50    0.31      1.000         0.000
    d3      0.800     1.50   1.50    0.31      1.000         0.000

三、怎么读

- 这批合成状态的敌人权重都是 1，候选大多是单杀，D1/D2 的威胁值相同，`threat_ratio` 饱和到 1.000；“D3 相对 D1 提升 3 个百分点”的正式闸门**现在无法判定**，需要带权重/多杀更丰富的状态或真实对局。
- id 上 D3 在击杀和威胁不变的情况下把平均暴露从 0.50 降到 0.30（-40%），说明暴露项确实在起作用；hard 上 D1 已经选到低暴露候选，D3 没有额外收益。
- D0 与 D1 的差距（1.50→1.60 击杀、威胁 0.958→1.000）说明“选择”本身有价值；D2 在这批状态上没有超过 D1。
- 这些是选择基线，不是完整对局胜率；企划要求的 D3/D4 闸门还需要对手联赛、回合推进和胜率评估。

四、测试

新增 `tests/test_decision_policies.py` 5 项：D0 固定 seed 可复现、D1 最近优先、D2 威胁优先、D3 用暴露换威胁且惩罚为 0 时退回 D2、空池返回 None。全套 185 passed。

五、下一步

1. 给基准状态加目标权重（威胁价值），让 D2/D3 与 D1 可区分；再跑 30–50 状态确认 D3 的暴露收益是否稳定。
2. 实现对手联赛和回合推进，把选择基线升级成胜率评估；D3 相对 D1 的 3 个百分点闸门在那一层判定。
3. 把 D3 接到推荐面板前先保持只读：面板仍显示候选，人决定；不要在决策层未验证前自动开火。

六、git 状态

仍未提交。本轮新增 `src/gwbot/decision/`、`scripts/decision_baseline.py`、`tests/test_decision_policies.py`；改动 README、botmain/README.txt、HANDOVER.md。debug 输出不进版本库。

三十二、2026-11-01 第十轮：D4 一步安全、加权威胁、候选多样性；闸门未通过

一、D4 实现

`decision/policies.py` 新增 D4：

- 先 `advance` 应用我方这一发的弹坑和死亡，得到剩余敌人；
- 对每个剩余敌人构造“敌人为射手”的 ShotContext（目标是仍存活的我和队友，朝向指向我方质心），用 `solve_shots` 小预算（默认 150 ms）问“它有没有击杀”；
- 风险值 = Σ 每个敌人的最佳击杀数 × 该敌人权重（不是 0/1，能区分“能杀一个”和“能杀两个”）；
- D4 评分 = threat − exposure_penalty×exposure − risk_weight×response_risk。
- 风险探测失败返回 0，不影响选择；这是比我方求解器弱的对手假设的相反面：用我方求解器当对手是保守上界。

二、让候选池有真正的选择

最初 D1/D2/D3/D4 总是选同一条，原因是 `solve_shots` 的 top-8 经常是同一命中集合的近似重复。修了两处：

- `build_entries` 默认按 `hit_set` 去重，保留评分最高的那条；
- `decision_baseline.py --pool-runs N`：用不同 seed 跑 N 次 solve_shots 并合并候选，预算均分。`--weight-pattern 1,2,3` 给敌人循环赋不同价值。

三、结果

加权 id（20 状态、1000 ms、top-8、权重 1/2/3）：

    policy  kills  threat  exposure  risk
    d0      1.55   2.75    0.65      0.50
    d1      1.55   2.85    0.50      0.50
    d2/d3/d4 1.55  2.85    0.50      0.50

hard + 3 次候选池（20 状态、1200 ms 总分、每次 top-4、权重 1/2/3、响应 150 ms）：

    policy  kills  threat  exposure  risk   threat_ratio
    d0      1.12   2.12    0.88      1.56   0.934
    d1      1.31   2.31    0.69      1.25   0.975
    d2      1.31   2.44    0.69      1.12   1.000
    d3      1.31   2.44    0.69      1.12   1.000
    d4      1.31   2.44    0.69      1.12   1.000

逐状态核对：20 个 hard 状态里只有 1 个 D1 与 D2/D3/D4 选了不同的命中集合；其余状态候选池只有一个去重后的命中集合，策略无从区分。D3/D4 在这批状态上没有超过 D2：能被高威胁候选命中的目标恰好也是降低暴露/反击风险的候选。

闸门：D3 − D1 的 threat_ratio = **+0.025**，低于企划要求的 +0.030。按企划第五周末的闸门规则，**不进入深度决策**，先检查威胁模型、候选池覆盖和暴露估计：目前敌人权重是人为循环赋的，候选池仍以单集合为主，暴露和风险在多数状态上不随候选变化。这不是“D3 无效”的最终结论，而是当前状态集/候选池无法支撑该比较。

四、测试和下一步

新增 D4 单测（用风险换威胁、风险权重为 0 时退回 D2、空池），全套 **186 passed**。

下一步（按闸门要求）：
1. 构造真正有取舍的状态：近处低价值 vs 远处高价值、击杀会暴露 vs 不暴露、击杀威胁者 vs 不击杀；人工合成这些局面，验证 D2/D3/D4 确实能选出不同候选。
2. 把威胁模型从“目标权重”升级为企划 5.11 的发现概率（技能后验 × 易发现度），再重跑。
3. 候选池按“命中集合 + 暴露 + 风险”分层采样，而不是只取评分最高的近似重复解。
4. 对手联赛和回合推进之后，才能把选择指标升级成胜率闸门。

五、正式 E1

已启动 hard 的 3 个 split × 4 档预算（250/500/1000/2000 ms）E1，结果写入 `debug/e1_formal_hard`，下一节记录。

六、git 状态

仍未提交。本轮新增 decision D4、去重和候选池多样本；改动 scripts/decision_baseline.py、tests/test_decision_policies.py 和文档。

三十三、2026-11-01 第十一轮：正式 hard E1（3 split × 4 预算）与多杀兜底

一、正式 E1

命令：

    py -3 scripts/e1_compare.py --splits id,ood_density,ood_teams \
        --count 10 --budgets 250,500,1000,2000 --hard

每个 split 10 状态，结果（h=命中率，k=平均最佳击杀，p50 为毫秒）：

    split         budget   ga            ga_path       mlp           mlp_ga
    id            250      .70/.80/340   .70/.90/364   .60/.70/167   .70/.80/232
    id            500      .70/.80/453   .70/.90/473   .60/.70/170   .70/.80/232
    id            1000     .70/.80/590   .70/.90/635   .60/.70/166   .70/.80/247
    id            2000     .70/.80/585   .70/.90/638   .60/.70/172   .70/.80/246
    ood_density   250      .30/.30/367   .30/.40/372   .30/.30/114   .30/.30/370
    ood_density   500      .30/.40/501   .30/.50/508   .30/.30/112   .30/.30/433
    ood_density   1000     .30/.40/762   .30/.50/780   .30/.30/114   .30/.30/432
    ood_density   2000     .30/.40/767   .30/.50/777   .30/.30/115   .30/.30/436
    ood_teams     250      .90/1.50/360  .90/1.80/402  .90/1.40/195  .90/1.40/215
    ood_teams     500      .90/1.60/595  .90/1.90/628  .90/1.40/199  .90/1.40/229
    ood_teams     1000     .90/1.50/1038 .90/1.80/1086 .90/1.40/190  .90/1.40/238
    ood_teams     2000     .90/1.50/1824 .90/1.90/1859 .90/1.40/200  .90/1.40/214

可解上限（并集）：id 7/10、ood_density 3/10、ood_teams 9/10。命中率基本被上限锁死，预算主要换击杀数和延迟：

- MLP 在 id 比 GA 少 1 个可解状态（0.60 vs 0.70），GA 兜底把它补回 0.70；
- 折线候选在每个 split 都提升击杀（id +0.10、density +0.10、teams +0.30–0.40），GA 的命中率没有上升；
- MLP 延迟稳定在 114–200 ms，GA 从 340 ms 涨到 1.8 s；这就是“同命中率下 MLP 快、GA 多杀强”的预算曲线形状。

二、多杀兜底修复

旧兜底只在“MLP 全灭”时触发，导致 MLP 单杀、GA 能双杀的状态白白丢掉多杀。`infer.py` 现在在“最佳击杀 == 1 且仍有多个敌人”时也触发 GA 兜底（`fallback_on_single=True`，默认；传 False 恢复旧行为）。

同一批 hard 状态、1000 ms 的对照：

    split         mlp_ga 旧 kills/p50    mlp_ga 新 kills/p50    ga_path kills
    id            0.80 / 247 ms          1.00 / 602 ms          0.90
    ood_density   0.30 / 432 ms          0.50 / 899 ms          0.50
    ood_teams     1.40 / 238 ms          1.70 / 729 ms          1.80

命中率不变，多杀明显提升，代价是触发兜底的状态变多、p50 上升约 0.3–0.5 秒。这个改动已默认生效；`fallback_on_single=False` 可在需要纯 MLP 速度时关掉。新增单测覆盖“开关只在允许时调用 solve_shots”。

三、测试

全套 **188 passed**（新增 fallback_on_single 单测）。正式 E1 仍然缺 test_ood_perception；真实感知只有 6 张保存帧（见第二十八节），所以这不是企划要求的完整四份测试集矩阵。

四、git 状态

仍未提交。debug/e1_formal_hard、debug/e1_fallback_multi 不进版本库。

三十四、项目完成度与阻塞项（2026-11-01 收尾）

一、已完成、可复现

- 感知：MIT 检测器复用、坐标区/十字/比例确认、左到右 idx、红圈中心偏差测量（dy -4.76 px）和可选校正、稳定性/基准集工具链、合成帧自测。
- 仿真：世界 x、边缘起点、常数抵消、7 像素命中、地形位图、爆炸坑、边界、场景推进、fast/exact。
- 求解器：GA 四族 + ripple、多目标子集、候选池、词法/硬约束、exact 复核、目标点/坐标精修、地形绕行种子、确定性 abs 折线候选、地形改造独立通道、场景写回。
- 浮窗：滚动/DPI/响应式布局、GA/MLP 切换、名字牌颜色分组、左到右编号、零命中拦截、地形 fallback、复制/粘贴、诊断帧/几何日志；实机自动求解和一次真实开火已验证。
- MLP：数据管线 2200 状态、K 头模型、验证式推理（目标点吸附 + 精修 + exact 排序）、合成集 top-1 1.000（上限）、真实帧 MLP 4/6 + 兜底 6/6；DAgger 工具和负结果记录。
- 决策：D0–D4 选择基线、加权/多样候选池、D3−D1 = +0.025（低于 0.03 闸门）。
- 实验：hard E1 3 split × 4 预算、hard+noise pilot、真实帧对照、E1 pilot、DAgger pilot。
- 文档：README、企划/蓝图、HANDOVER（第 1–34 节）、感知/求解器/学习 README、记忆文件、188 项测试。

二、不能在一次会话内完成、必须有人/真实环境参与

1. **感知基准集**：企划要求 300 张真实截图、其中 100 张人工修正。工具链和 6 张模板已就绪，但“人工修正”和“扩到 300 张”需要真人看图和真实对局采集。
2. **2 万状态 MLP 数据集和 test_ood_perception**：需要数小时到十几小时的机器时间，且 perception OOD 需要真实标注帧；当前是 2200 状态。
3. **对手联赛、回合推进、胜率闸门**：D3−D1 只有 +0.025，按企划规则不能进入深度决策；要做 D4/D5 或 RL，先要实现对手模型和游戏回合同步。本机客户端每局只打一回合的旧问题也要用换边/多回合流程解决。
4. **D5a MCTS / D5b 强化学习**：被第九周闸门挡住；没有留出对手和留出地图的胜率数字之前，不能开始。
5. **实机命中率验收**：至少 100–200 次真实试射和完整对局，当前是个位数发射。
6. **发布**：LICENSE 需要项目所有者选择（MIT 或 Apache-2.0）；github.com:443 当前被阻断，提交/推送和干净环境复现要等网络和人工决定。

三、完成度估计

按企划 12 周完整研究计划，约 **50%–55%**：工程主链路（第 1–5 周可自动化部分）约 80%–85%，研究实验、感知数据、决策/RL 和发布仍占大头。剩余墙钟时间按原节奏约 6–9 周；如果砍掉 RL，约 4–6 周。

四、下一轮按顺序

1. 人工修正 6 张感知模板并扩帧；至少 100 次真实试射。
2. 生成 2 万状态数据集（先确认机器时间），补 test_ood_perception。
3. 实现对手联赛/回合推进，把选择基线升级成胜率；D3−D1 未过 0.03 前不做深度决策。
4. 正式 E1/E2/E3 和消融；第九周闸门后再决定 RL。
5. LICENSE、提交/推送、干净环境复现和演示材料。
