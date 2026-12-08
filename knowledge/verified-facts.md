# 已确认事实台账

> 状态：canonical · 负责人：technical_writer · 最近复核：2026-12-07
> 维护契约：kb/CONTRACT.md

本台账只收源文档声明已确认、可复现的内容；合成基准数字、实机验证数字、上限口径和负结果在条目内显式标注，数字保留源文档原始精度。

## 一、几何与坐标（2026-10-27 实测）

- 窗口标题恰好是 Graphwar，内部是 800×600 的游戏画布，绘图区白底黑框。（来源：`HANDOVER.md` 第五节；`README.md`「游戏本体」）
- 绘图区平面 770×450 像素，宽代表 50 个世界单位，两轴比例都是 15.4 像素/单位，世界 y 可见范围约 ±14.61。（来源：`game/README.txt`「坐标几何」；`HANDOVER.md` 第五节）
- 黑色十字实测竖线在 x=400、横线在 y=240，正好是 770×450 平面的中心；源码确认十字固定画在平面中心、不随射手移动，所以它就是世界原点 (0,0)。（来源：`HANDOVER.md` 第五节）
- 截图像素与世界坐标互换：px = 400 + 15.4*x_world，py = 240 - 15.4*y_world；换算必须用这个固定映射，不能用可见黑框 755×451 或矩形居中反推比例。（来源：`HANDOVER.md` 第五节；`game/README.txt`「坐标几何」）
- 本机实测黑框左上角约 (14,14)、可见大小约 755×451；右侧紧贴一条滚动条样式控件会遮掉少量像素，感知检测矩形比真实黑框大几个像素。（来源：`HANDOVER.md` 第五节）
- 真实试射复核（2026-10-27，私人房间，输入 0.005*(x-5)^2）：按世界 x 语义拟合，射手中心 (92.5,51.5)，平均偏差 0.29 像素，起始角 -13.78°，与游戏显示 -13.75° 一致。（来源：`HANDOVER.md` 第五节；`game/README.txt`「真实试射复核」）
- 同一发改用射手相对语义：最优平均偏差 1.94 像素、起始角 -2.60°，与游戏显示角矛盾；因此“表达式 x 是世界 x”由真实弹道确认，不只是源码结论。（来源：`HANDOVER.md` 第五节）
- DPI 实测：窗口矩形 1200×945、客户区 1176×886、截图 1176×886，而 AWT 逻辑客户区 784×591，系统按 1.5 倍缩放；截图坐标是 AWT 逻辑坐标，右下是黑边。（来源：`HANDOVER.md` 第五节）
- 输入换算：物理屏幕位置 = ClientToScreen 得到的客户区原点 + 逻辑坐标 × 1.5；这个 Java 版本会忽略 PostMessage 投递的鼠标消息，必须用真实光标。（来源：`HANDOVER.md` 第五节）
- 截图有延迟：投递点击或输入后要等待再截图；`HANDOVER.md` 第四节记至少等 0.5 秒、第五节记至少等 1 秒，两处数值不一致（`README.md` 未写等待时长），引用时注明出处。（来源：`HANDOVER.md` 第四、五节）

## 二、函数语义与仿真规则（源码 + 2026-10-27 试射）

- 表达式 y=f(x) 里的 x 是世界 x，不是相对射手的距离；TEAM2 在内部把世界 x 镜像成朝向坐标 x_facing = -x_world，y 不镜像。（来源：`game/README.txt`「函数语义」；`HANDOVER.md` 第六节第四）
- 曲线从士兵圆边缘起步，不在中心：游戏先对士兵中心求边缘切线角（不动点迭代，容差 π/360，最多 100 轮），再从 center + radius*(cosθ, sinθ) 起步，radius = 7/15.4 = 0.4545 世界单位。（来源：`botmain/src/gwbot/sim/README.txt`「坐标系与规则」）
- 加性常数被完全抵消：实际画的是 y = f(x) + offSet，offSet = y_edge - f(x_edge)，所以 f(x) 和 f(x)+5 是同一条弹道。（来源：`botmain/src/gwbot/sim/README.txt`「坐标系与规则」；`game/README.txt`「函数语义」）
- 追踪在朝向坐标里只朝前方：x 每次加 0.01 世界单位，单步欧氏长度平方超过 0.001 时步长反复减半，x 步长低于 1e-5 结束，最多 20000 步。（来源：`botmain/src/gwbot/sim/README.txt`「坐标系与规则」；`game/README.txt`「函数语义」）
- 命中判定：弹道采样点与除当前射手外所有存活士兵中心的平面像素欧氏距离严格小于 7；不终止路径，可以多杀，也可以误伤队友。（来源：`botmain/src/gwbot/sim/README.txt`；`game/README.txt`「函数语义」）
- 撞到地形或边界就停；每发都在最后有效采样点爆炸，只削掉半径 12 像素的圆形地形，没有溅射伤害；士兵死亡只来自曲线 7 像素内的直接穿过。（来源：`botmain/src/gwbot/sim/README.txt`「坐标系与规则」；`HANDOVER.md` 第八节）
- 地形碰撞像素规则：客户端 Obstacle.collidePoint 判越界或 getRGB(x,y) != -1，即地形位图里任何非纯白像素都算实体，包括抗锯齿边缘。（来源：`HANDOVER.md` 第五节；`game/README.txt`「真实试射复核」）
- 实测用“非纯白即实体”规则（灰度 <254，并排除半径 18 的士兵图）：仿真停在 (145.0,63.7)，坑心平面 (129,48) 即截图 (144,63)，与游戏画出的终点和实际被削地形一致；只取灰度 <60 的实心区域会晚停约 2 像素，坑心交并比 0.962。（来源：`HANDOVER.md` 第五节）
- 仿真器地形只用感知到的圆光栅化，圆半径加 obstacle_margin_px=0.5 像素来近似抗锯齿轮廓；方向已确认，0.5 这个数值仅由一发试射验证。（来源：`botmain/src/gwbot/sim/README.txt`「已知近似」）
- 求解器内部用射手相对参数化 F(t)、F(0)=0，这只是拟合手段；输出给玩家的文本必须写成 F(x - x_shooter_facing)，由 Genome.expression_at 生成，不再保留世界坐标/射手坐标双开关。（来源：`HANDOVER.md` 第六节第四；`botmain/src/gwbot/solver/README.txt`「已经定下的实现口径」第一条）
- fast 模式一次向量化算出整条基础网格，陡峭段跳过减半采样并把 steep 标出来，可能漏士兵或很薄的地形边；exact 逐点重放减半逻辑、命中顺序和终止条件，慢约一个数量级，用于最终候选和校准测试。（来源：`botmain/src/gwbot/sim/README.txt`「fast 与 exact」）
- 场景推进：sim/engine.py 的 advance 把弹坑刻进权威地形位图 terrain_mask、删掉被弹道经过的士兵，后续仿真优先读位图；旧障碍圆只作为开火前的感知元数据保留。（来源：`HANDOVER.md` 第二节；`botmain/src/gwbot/sim/engine.py`）
- 地形改造是独立通道：曲线要停在指定的地形圆上，value 是通道开闭的几何代理，不与击杀候选混排，由人决定是否使用。（来源：`botmain/src/gwbot/solver/README.txt`「地形改造候选是独立通道」；`HANDOVER.md` 第二节）
- 合成厚墙场景（x=400 一列半径 4 的圆）返回 3 个合法候选，应用坑后直线 exact 仿真命中敌人，removed_px=184；真实截图上大障碍圆只给出 opened=0、value≈+0.01 的挖掘型候选，12 像素的坑穿不透几十像素厚的障碍。（来源：`botmain/src/gwbot/solver/README.txt`「验收现状」；`HANDOVER.md` 第二节）

## 三、感知（真实帧实测与工具）

- 检测器复用 MIT 代码：graphwar-aim（Copyright (c) 2026 RE22GDV）的 capture/vision/geometry/config；PrintWindow 离屏截图逻辑来自 GraphBot（MIT，Copyright (c) 2024 KroSheChKa）。（来源：`botmain/src/gwbot/perception/README.txt`「来源与许可证」；`THIRD_PARTY_NOTICES.txt`）
- 真实四人对局验证：探针用 PrintWindow 抓到一帧，识别出 8 个士兵和 24 个障碍，与画面一致，没有把名字牌或爆炸标记误认成士兵。（来源：`HANDOVER.md` 第二节；`botmain/src/gwbot/perception/README.txt`「已知限制」第十一条）
- 士兵 idx 统一按截图 x 从左到右（同一列再按 y）从 0 递增；探针、recommend 和浮窗共用这套编号，士兵不移动，死亡会让后面的编号左移。（来源：`botmain/src/gwbot/perception/README.txt`「队伍标注」；`HANDOVER.md` 第二十二节）
- 红圈参考测量（6 张真实战斗帧，2026-11-01）：ring_centre - detected_centre 为 dx=-0.060、dy=-4.763 px，|bias| 中位数 4.936、p95 4.966；检测中心在 y 方向系统性偏下约 4.8 px，x 方向基本无偏。（来源：`HANDOVER.md` 第二十九节；`botmain/src/gwbot/perception/README.txt`「中心偏差与校正」）
- 两处偏差口径不同但指向同一偏差：红圈法记 dy=-4.763（ring 减 detected），试射法记检测中心相对真实中心 y 偏 +4.3 px（detected 减 true）；直接拿检测中心进仿真，整条弹道平均偏 4.29 像素。（来源：`HANDOVER.md` 第五节；`botmain/src/gwbot/perception/README.txt`「已知限制」第十二条）
- 偏差原因是轮廓质心被饱和的黄色下半身拉低、不饱和的白色高光又被排除；接仿真前必须先修正中心，或把这段偏差显式放进不确定度。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/perception/README.txt`「已知限制」第十二条）
- state.py 提供常量 MEASURED_CENTRE_BIAS_PX=(0.0,-4.76)，build_state/capture_state/analyze_image 都有 centre_offset_px 参数（默认 (0,0)，不改变旧调用）；偏移同时作用像素和世界坐标，像素偏移换算用 world_scale_per_pixel 相乘而不是相除。（来源：`botmain/src/gwbot/perception/README.txt`「中心偏差与校正」；`HANDOVER.md` 第二十九节）
- 名字牌颜色分组：检测白底或半透明灰底、深色文字、1 像素彩色边框；框色是客户端给每个玩家随机分配的 Player.color，同一玩家控制的 1–4 个士兵共享颜色；group_by_color 用 BGR 欧氏距离、tolerance=30。（来源：`botmain/src/gwbot/perception/README.txt`「名字牌颜色分组」）
- 颜色分组表示“同一操作者”，不是游戏队伍；不同玩家即使在同一队也会不同颜色，颜色可能偶然接近，标签被遮挡、重叠或跑到坐标区外时会漏检，需要回退到手动 idx。（来源：`botmain/src/gwbot/perception/README.txt`「名字牌颜色分组」；`README.md`「打开实机只读浮窗」）
- 感知层不识别回合、倒计时、模式和比分；第一版用热键触发，由人确认当前是自己的回合。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/perception/README.txt`「已知限制」第五条）
- uncertainty 目前按一个像素折算，实际误差没有标定；决策层应把它当安全边距或概率，而不是精确值。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/perception/README.txt`「已知限制」第四条）

## 四、GA 与求解器

- 对外唯一入口是 solve_shots(ctx, SolveConfig(...))，内部串起子集枚举 → 逐子集聚焦 GA → 候选池 → exact 复核 → 硬约束过滤，返回已经精确复核和过滤的候选。（来源：`botmain/src/gwbot/solver/README.txt`；`HANDOVER.md` 第二节）
- 真实决策用 GameEvaluator，接 gwbot.sim；ToyEvaluator 只用于开发和单元测试，不能拿它的分数选真实射击。（来源：`botmain/src/gwbot/solver/README.txt`「这是什么」；`HANDOVER.md` 第二节）
- 函数族：poly（1–5 阶，系数限制在 ±8）、sin、abs、exp 四族，外加复合族 ripple；对数、根式、有理和组合族在企划里有设计但尚未实现。（来源：`botmain/src/gwbot/solver/README.txt`「当前函数族」「第一版只注册这四族」）
- ripple 形如 F(t) = c1*t + c2*t^2 + a*sin(w*t + phi)，参数边界 c1 ±8、c2 ±0.5、a 0–6、w 0.5–8、phi ±2π，复杂度 6；MLP 标签生成传 LEGACY_FAMILIES，避免写出四族输出头不认识的 ripple/path 标签。（来源：`botmain/src/gwbot/solver/README.txt`「复合族 ripple」；`botmain/src/gwbot/learning/README.txt`「注意函数族」）
- path.py 生成确定性网格 DP 折线候选（Family.PATH）：前向/纵向 0.5 世界单位网格，障碍按感知圆或 terrain_mask 处理，边用精确线段-圆判定，RDP 简化后编码成 abs() 公式；GA 不生成也不变异 PATH，SolveConfig.use_path=False 可以关闭。（来源：`botmain/src/gwbot/solver/README.txt`「2026-11-01 更新」）
- 候选池先按表达式的五位数格式去重，再用固定前向网格上的形状距离过滤：两条曲线最大差小于 shape_tolerance（默认 1.0 个世界单位）时只保留分数高的那条。（来源：`botmain/src/gwbot/solver/README.txt`「已经定下的实现口径」第五条）
- 搜索阶段用 GameEvaluator(exact=False, focus=子集) 只给聚焦目标计击杀价值；最终复核用 exact=True 在完整上下文重新计分，所以子集外的意外击杀仍然加分；候选必须通过全部硬约束，否则整体返回空集，不做降级推荐。（来源：`botmain/src/gwbot/solver/README.txt`「已经定下的实现口径」第六条）
- 时间预算按子集大小分配：单目标 0.5、双目标 0.35、三目标 0.15，同类子集均分；每个子集至少 0.06 秒；exact 复核单独预留 0.25 秒且不超过总预算 40%。（来源：`botmain/src/gwbot/solver/README.txt`「已经定下的实现口径」第七条）
- 精修默认 target_repairs=2、refine_candidates=2，深度模式 3/3；target_repairs 不重跑 GA，而是按最近 1–2 个未命中敌人重拟合参数，coordinate_refine 只接受评分严格变好的变化。（来源：`botmain/src/gwbot/solver/README.txt`「目标点精修」「2026-11-01 更新」）
- 合成基准验收（2026-10-27，eval_ga.py --split all --count 20 --budget-ms 2000）：60 个状态命中率 1.000、多杀率 0.583、友伤率 0.000、合法率 1.000、p50 延迟 1495 ms、p95 延迟 1811 ms、退出码 0；口径是“至少一条清空通道”的求解器上限近似，不是实机命中率。（来源：`HANDOVER.md` 第二节、第十三节；`botmain/src/gwbot/solver/README.txt`「验收现状」）
- 可复现口径：固定种子只在各子集停在代数上限时结果可复现；时间预算生效时，代数和延迟随机器负载变化，比较实验应固定代数或报多次运行的中位数。（来源：`botmain/src/gwbot/solver/README.txt`「验收现状」）
- 端到端推荐链路（离线截图，2 秒预算）：从启动到写完叠加图实测 2.40 秒，其中求解 1.74 秒，在“完整推荐不超过五秒”的验收内（2026-10-27 单次）。（来源：`HANDOVER.md` 第十三节）
- 客户端表达式语法已核对：先小写化、减号展开成加负号、exp 换成 e^、逗号换成点；token 只有数字、x、y、y'、括号、+ - * / ^、sqrt、log、ln、abs、sin、cos、tan、e、pi；支持隐式乘法，未知字符静默忽略，数字不能用科学计数法。（来源：`botmain/src/gwbot/solver/README.txt`「表达式语法」）
- legality.py 故意比客户端严格：遇到未知字符直接报错并拒绝该候选，避免“游戏里不报错但弹道悄悄变了”。（来源：`botmain/src/gwbot/solver/README.txt`「已知的坑」）

## 五、MLP 与 GA 标签数据（含负结果）

- 数据集（2026-10-31）：data/mlp 共 2200 个状态、10962 条标签、0 失败；train 1400、val 300、test_id 300、test_ood_density 100、test_ood_teams 100。（来源：`botmain/src/gwbot/learning/README.txt`「当前结果」；`HANDOVER.md` 第二节）
- 标签分布：家族 poly 8229、sin 2063、exp 583、abs 87；复杂度 2/3/4 分别为 2540/5555/2867；每个状态大多 5 条标签；目标数 1–9、障碍数 3–28。（来源：`botmain/src/gwbot/learning/README.txt`「当前结果」）
- 标签规则：只保留至少击杀一个敌人的合法候选，按 (-kill_count, complexity, 文本长度, 文本) 排序取前 K；每条标签写入前用 exact 仿真重放，命中集合不一致就丢弃并计入 mismatch，整条状态没有剩余标签则写入 failed。（来源：`botmain/src/gwbot/learning/README.txt`「JSONL 记录格式」）
- 输入编码 relative-32x32-v1 共 1082 维：目标特征 8×6=48 + 地形栅格 32×32=1024 + 全局特征 10；所有位置用射手朝向坐标，不是屏幕像素或全局世界坐标。（来源：`botmain/src/gwbot/learning/README.txt`「输入编码 relative-32x32-v1」）
- 推理必须复用生成 manifest 时的同一套归一化常数（CANVAS），不能按当前局面重新归一化。（来源：`botmain/src/gwbot/learning/README.txt`「输入编码」）
- K 头 MLP：两层 ReLU 隐藏层（默认 256，v1 基线 hidden=512），K 默认 5；每个头输出 poly/sin/abs/exp 四族 softmax 和五个归一化参数；反向传播是手写 numpy 实现，优化器 Adam，没有 torch 依赖。（来源：`botmain/src/gwbot/learning/README.txt`「K 头 MLP（mlp.py）」「v1 基线模型」）
- MLP 不原生输出 ripple：输出布局固定为四族，浮窗“震荡增强”是在推理后做小正弦变体并 exact 复核；要原生支持 ripple 需扩 FAMILY_NAMES、重写 curves 前向/雅可比并重训。（来源：`botmain/src/gwbot/learning/README.txt`「注意函数族」）
- 验证式推理 = MLP 提案 + 目标点吸附（默认 2 个敌人）+ 坐标精修（默认 3 轮）+ exact 复核排序；300 个 test_id 状态总耗时约 30.4 秒（每状态约 100 ms），纯前向约 0.9 ms。（来源：`botmain/src/gwbot/learning/README.txt`「验证式推理」；`HANDOVER.md` 第二十节）
- 合成集口径（2026-11-01）：v1+验证式推理在 val/test_id/ood_density/ood_teams 的 top-1 和 top-5 都是 1.000，平均最佳击杀 1.35/1.33/1.22/1.84；这是“每个状态至少一条无遮挡通道”的上限，不是实机命中率。（来源：`botmain/src/gwbot/learning/README.txt`「验证式推理的实测」；`README.md`「当前数字」）
- 网络置信度口径对照：v1 不带 --verified 时 test_id top-1 0.057、top-5 0.330、友伤 0.087；val 0.057/0.323、ood_density 0.030/0.310、ood_teams 0.120/0.520；这个数字衡量置信度排序，不能和浮窗最终输出混用。（来源：`botmain/src/gwbot/learning/README.txt`「v1 基线评估」）
- 消融：关掉目标点吸附（target_fits=0）时 test_id top-1/top-5 是 0.933/0.933、val 0.933、ood_density 0.880、ood_teams 0.950；精修轮数从 3 加到 5/8 没有额外收益，只增加耗时（254→303→329 ms）。（来源：`botmain/src/gwbot/learning/README.txt`「验证式推理的实测」）
- 多杀兜底（1000 ms，hard 状态新旧对照）：mlp_ga 平均击杀 id 0.80→1.00、ood_density 0.30→0.50、ood_teams 1.40→1.70，p50 上升约 0.3–0.5 秒；默认触发条件是“0 命中，或只有 1 杀且仍有多个敌人”，fallback_on_single=False 恢复仅全灭兜底。（来源：`HANDOVER.md` 第三十三节；`README.md`「当前数字」）
- 负结果 v4（curve_weight=0.1，2026-10-31）：test_id top-5 从 0.330 降到 0.270、top-1 从 0.057 降到 0.053，val curve MAE 4.02 世界单位（约 60 像素）远大于 7 像素命中半径；不作为主线，曲线项默认关闭。（来源：`botmain/src/gwbot/learning/README.txt`「v4 曲线项实验」）
- 负结果 warm-start：v5（curve_weight 0.3）test_id top-1 0.070、top-5 0.360，但不稳定且 OOD density 回退；v8（0.5）家族准确率崩到 0.48；均不作主线，v1 仍是推理精修基座。（来源：`botmain/src/gwbot/learning/README.txt`「warm-start 实验」）
- 负结果 v10（target_weight=0.5，2026-11-01）：验证式推理下 val top-1 1.000、test_id 0.997、test_id 友伤 0.010，与 v1 基本持平且无收益，友伤略高；target_weight 代码和开关保留，不作主线。（来源：`botmain/src/gwbot/learning/README.txt`「v10 目标点/敌人邻域损失实验」）
- 负结果 DAgger（2026-11-01，两版）：第一版只收 MLP 全灭，120 个状态得 14 条；第二版 --keep-partial 在 150 个状态得 41 条；v12 的 hard 仍是 20/30、平均击杀 0.87（v1 0.83），分布内友伤 0→0.7%；两版都没有提升 hard 命中率，不作默认模型。（来源：`botmain/src/gwbot/learning/README.txt`「DAgger」；`HANDOVER.md` 第二十七节）

## 六、决策基线（D0–D4）

- D0 随机、D1 最近目标、D2 最高威胁、D3 威胁+暴露、D4 一步安全；所有策略共用同一个 solve_shots 候选池，只决定“选哪一个”，不是射击生成，也不是完整对局 AI。（来源：`botmain/src/gwbot/decision/README.txt`「用途」；`README.md`「当前状态」）
- D4 的风险 = 对我方候选动作 advance 后，每个剩余敌人用 response_budget_s（默认 150 ms）求解器探测最佳击杀数 × 该敌人价值的总和；它假设敌人朝我方质心开火，是保守上界，不建模对手风格。（来源：`botmain/src/gwbot/decision/README.txt`「用途」）
- 实测（2026-11-01，20 个 id 状态、1000 ms、top-8）：D1 为 1.60 击杀 / 暴露 0.50；D3 保持 1.60 击杀、暴露降到 0.30。（来源：`botmain/src/gwbot/decision/README.txt`「实测」）
- 加权 1/2/3 并 3 次求解合并候选池后（hard 20 个状态、1200 ms、每次 top-4）：D1 threat_ratio 0.975、D2/D3/D4 1.000，D3-D1 = +0.025，低于企划 +0.030 闸门；D4 未超过 D2，因为高威胁候选同时降低了暴露和反击风险。（来源：`botmain/src/gwbot/decision/README.txt`「实测」；`README.md`「当前数字」）
- 闸门结论：D3-D1 未过 0.03，按企划第五周闸门暂停深度决策，不直接上 D5a/D5b；威胁模型尚未校准，这些是选择指标，不是对局胜率。（来源：`botmain/src/gwbot/decision/README.txt`「边界」；`HANDOVER.md` 第八节）

## 七、实机与浮窗（实机口径，样本很小）

- 实机只读浮窗已实现并完成实机自动求解验证：默认按名字牌边框颜色把同一操作者的同名士兵归组，自动轮询红圈，只有公式框和 Fire 看起来可用时才求解，不自动开火。（来源：`HANDOVER.md` 第二节、第三十四节；`README.md`「打开实机只读浮窗」）
- 浮窗能力：默认显示 5 个候选、最多 10 个；深度模式 100 种群/50 代/12000 评估；GA/MLP 切换；MLP 失败兜底 GA 默认开启；0 命中候选灰显并禁止复制/粘贴；复制/粘贴前复核红圈是否仍在同一射手。（来源：`README.md`「打开实机只读浮窗」；`botmain/src/gwbot/learning/README.txt`「验证式推理」段）
- 实机 1v1 同一回合对照：MLP 的 5 个提案全部没有命中（0.13 秒），GA 用 1.46 秒找到 5 个命中候选；合成 test_id 的 93% top-5 没有直接迁移到真实感知状态。（来源：`botmain/src/gwbot/learning/README.txt`「验证式推理的实测」末段）
- 实机开火记录：MLP 路径 rank 1 五次多项式 exact 命中 index 2、友伤 0；GA 路径首选 0.88829*(x + 21.91558) - 0.01363*(x + 21.91558)^2 exact 命中 index 3、友伤 0；累计样本很小（MLP 1 发命中、1 回合全灭；GA 1 发命中），不能当命中率。（来源：`botmain/src/gwbot/learning/README.txt`「实机」段）
- 真实保存帧回归（6 张有红圈帧、默认 solo、1000 ms，不是实机命中率）：GA 与 GA+折线命中 6/6、平均击杀 1.50；MLP 单独 4/6、平均击杀 1.00（失败两帧都是射手在右侧、facing=-1）；MLP+GA 兜底 6/6、平均击杀 1.33。（来源：`botmain/src/gwbot/learning/README.txt`「真实保存帧」；`HANDOVER.md` 第二十八节）
- 真实帧口径：6 帧且默认 solo，真实队友会被当成敌人，目标数偏多，只能当回归检查；参考延迟 p50 为 GA 1104 ms、MLP 248 ms、MLP+GA 399 ms。（来源：`HANDOVER.md` 第二十八节）

## 八、测试、仓库与发布状态（2026-11-01）

- 测试：188 passed；构成是感知 11、GA 12、校准仿真 13、求解器第二版 42、折线路径 11、目标点精修 6、复合族 8、地形候选 17、场景推进 8、决策基线 7、MLP 数据管线 18、MLP 模型 15、MLP 推理 5、实机浮窗 13、名字牌颜色 2。（来源：`HANDOVER.md` 第二节、第四节；`README.md`「当前数字」）
- 测试数随日期变化：第二十八节快照 177 passed、第三十节 180 passed、第三十三/三十四节收尾 188 passed；引用测试数要带日期。（来源：`HANDOVER.md` 第二十八、三十、三十三节）
- 环境：Windows 11、Java 1.8.0_503、Python 3.12.7；系统默认 python 是 2.7，所有命令用 py -3；要求 Java 8+、Python 3.10+。（来源：`HANDOVER.md` 第四节；`botmain/src/gwbot/perception/README.txt`「安装」）
- 本体：`game/graphwar.jar` 大小 607525 字节，SHA-256 为 b44c5f9bc0a6885f6ff8eb7f315fe3913fa9e3482f3fb5ee9a4f2471c70a5111，来自 references/oss/zielmicha-graphwar-bot；源仓库没有 LICENSE 文件，jar 内客户端按上游 GPL-3.0-or-later 理解，只留本地、不提交不分发。（来源：`game/README.txt`「文件」「来源」；`README.md`「游戏本体」）
- Git：本地两个提交 e77c298（Document opponent-league design and human-data boundary）、cf896ff（Initial commit: plan v2.2, blueprint, and perception module）；远端 main 只有第一个提交 27b6a887ea0ab0e885c09c088e47d247058fa812，tree 与本地第一个提交相同 f10b152d3d7ea725300900bbbb8487e8f8d354f9；历史分叉但同一时点的文件内容相同。（来源：`HANDOVER.md` 第九节）
- 网络：github.com:443 被阻断，api.github.com 可连通，正常 git push 不可用；同步顺序是先 git fetch origin、再 git reset --soft origin/main、再重建提交，避免非快进。（来源：`HANDOVER.md` 第八节、第九节）
- 工作区：2026-11-01 仍未提交，2.3 版企划/蓝图/README/交接文档和 sim、solver、eval、learning、decision、浮窗等大量文件只在工作区，以 git status 为准；仓库没有 LICENSE 文件，需项目所有者选 MIT 或 Apache-2.0。（来源：`HANDOVER.md` 第九节；`README.md`「许可证」）
- 忽略规则：.gitignore 覆盖 game/graphwar.jar、references/oss/*/、botmain/data、botmain/debug、botmain/models；截图和会话日志可能含玩家名字，不进版本库，示例图要先脱敏。（来源：`HANDOVER.md` 第九节；`README.md`「数据与隐私」）
- 完成度口径：按企划 12 周计划约 50%–55%，工程主链路约 80%–85%，剩余墙钟时间约 6–9 周（砍掉 RL 约 4–6 周）；这是估算，不是测量值（2026-11-01）。（来源：`HANDOVER.md` 第三十四节「三、完成度估计」）

## 九、未验证/待验收清单

以下条目均为（未验证）或待验收事项，不能当作现状数字或已验收结论引用。

- 感知基准集：企划要求 300 张真实截图、其中 100 张人工修正；工具链和 6 张 verified=false 模板已就绪，人工修正和扩帧未完成；没有 verified 标签时 evaluate 退出码为 2，不要引用任何感知基准指标。（未验证）（来源：`HANDOVER.md` 第二节、第四节、第八节、第三十节）
- 感知中心偏差正式标定未完成：4.76 px 来自 6 张同一会话/分辨率的帧，红圈本身有 1–2 px 绘制/抗锯齿误差，只是默认先验、不是绝对真值；障碍半径和坐标区的偏差还没有用同样方法测量。（来源：`HANDOVER.md` 第二十九节「边界」；`botmain/src/gwbot/perception/README.txt`「中心偏差与校正」末段）
- MLP 规模：企划 2 万状态第一版数据和 test_ood_perception 未生成，当前是 2200 状态；GA 标注/训练成本折算是未做项。（来源：`HANDOVER.md` 第二节、第三十四节；`botmain/src/gwbot/learning/README.txt`「质量检查现状」）
- 决策与对手：D3-D1 +0.025 未过 +0.030 闸门；对手联赛、回合推进、胜率评估未实现，这是 D4/D5 闸门的前置；D5a MCTS / D5b RL 被第九周闸门挡住。（来源：`HANDOVER.md` 第二节、第三十四节；`botmain/src/gwbot/decision/README.txt`「边界」）
- 实机验收：真实试射只有个位数，企划要求 100–200 次；完整对局、TEAM2 镜像、障碍命中、多杀、地形写回后的回合推进仍未验证；实机命中率未验收。（来源：`HANDOVER.md` 第二节、第三十四节；`botmain/src/gwbot/solver/README.txt`「下一步」）
- 地形改造候选：实机未验证；真实截图上的大障碍圆只能给出“只削不穿”的挖掘型候选（12 像素坑穿不透几十像素厚的障碍），价值很小，需要多回合或更薄的障碍；多回合累计未做。（来源：`HANDOVER.md` 第二节；`botmain/src/gwbot/solver/README.txt`「已知的坑」）
- 感知不确定度：uncertainty 仍按一个像素折算，实际误差未标定，决策层只能当安全边距。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/perception/README.txt`「已知限制」第四条）
- 发布：LICENSE 未选择（MIT 或 Apache-2.0）；git 仍未提交/推送；干净环境复现未验证；github.com:443 恢复前正常 push 不可用。（来源：`HANDOVER.md` 第二节、第三十四节）

## 证据

- `HANDOVER.md`：第二、四、五、六、八、九、十三、二十、二十二、二十七、二十八、二十九、三十、三十三、三十四节
- `README.md`
- `game/README.txt`
- `botmain/src/gwbot/perception/README.txt`
- `botmain/src/gwbot/sim/README.txt`
- `botmain/src/gwbot/solver/README.txt`
- `botmain/src/gwbot/learning/README.txt`
- `botmain/src/gwbot/decision/README.txt`
- `botmain/src/gwbot/sim/engine.py`、`botmain/src/gwbot/solver/path.py`
- `THIRD_PARTY_NOTICES.txt`
