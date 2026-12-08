SOLVER：函数族遗传算法与真实弹道适应度

日期：2026-10-31
对应企划：PROJECT_PLAN_V2.md 的 5.1 到 5.8 节
对应蓝图：PROJECT_BLUEPRINT.md 的 solver 目录

这是什么

GA 第二版（多子集 + 候选池 + 硬约束）。它在射手中心的相对坐标里搜索曲线 F(t)，再把 F 平移到世界坐标后交给玩家输入。搜索循环不读画面；调用方用感知模块得到士兵和地形，构造 gwbot.sim.ShotContext，再交给 solve_shots。对外只需要记住一个入口：solve_shots(ctx, SolveConfig(...))，它返回已经过精确复核和硬约束过滤的候选。

搜索循环和适应度是分开的。真实决策用 GameEvaluator（校准仿真器）；ToyEvaluator 只用于开发和单元测试。

文件

families.py       函数族、变长基因 Genome、相对锚定、表达式格式化 expression_at、参数边界和修复
seeds.py          由目标位置解出的代数和随机种子；poly_through 解过全部子集目标的方阵；ripple_seeds 生成趋势+震荡种子
subsets.py        敌人目标子集（单/双/三目标），只保留射击方向前方的目标
objective.py      Evaluation/Evaluator 接口，Target/Obstacle 数据结构，开发用 ToyEvaluator
game_evaluator.py 真实弹道适应度 GameEvaluator 和 GameScoreConfig，focus 参数用于子集聚焦
ga.py             GAConfig、GAResult、GeneticSolver，选择、交叉、变异、精英、存档、anytime
pool.py           CandidatePool，按表达式和弹道形状去重
legality.py       客户端词法解析器、工作域硬约束、路径硬约束
solve.py          solve_shots 门面：子集枚举、逐子集 GA、候选池、精确复核、硬约束过滤
terrain_shot.py   地形改造候选：目标采样、地形 GA、通道反事实估值、solve_terrain_shots
__init__.py       对外导出

用法（真实游戏状态，推荐入口）

    from gwbot.sim import ShotContext, ShotTarget, ShotObstacle
    from gwbot.solver import SolveConfig, solve_shots

    ctx = ShotContext(
        shooter_px=(75.0, 240.0),
        origin_px=(400.0, 240.0),   # 黑色十字，世界原点
        facing=+1,                  # TEAM1 向右；TEAM2 用 -1
        targets=(ShotTarget(554.0, 240.0),),
        obstacles=(ShotObstacle(477.0, 240.0, 10.0),),
    )
    solution = solve_shots(ctx, SolveConfig(time_budget_s=2.0, seed=0))
    if solution.best is None:
        print("no legal shot:", solution.stop_reason)
    else:
        print(solution.best.evaluation.score, solution.best.evaluation.hit_set)
        print(solution.best.expression)   # 玩家要输入的文本

solve_shots 输出的表达式已经是世界坐标（F(x - x_shooter_facing)），例如 0.5*(x - 3.2)，可以直接粘贴。不要打印 Genome.expression() 去输入游戏：那是相对坐标的显示形式，游戏会把它当成世界坐标。

SolveConfig 的 max_evaluations 默认 4000，必须不小于 population_size；浮窗“深度模式”用 100 种群、50 代、12000 评估、5 秒预算。搜索仍受函数族（poly/sin/abs/exp/ripple）、地形和友伤过滤限制，加预算不能解决完全被地形挡住的局面。

复合族 ripple：F(t) = c1*t + c2*t^2 + a*sin(w*t + phi)，仍锚定在射手（加性常数被游戏抵消）。它表达“大趋势 + 小高频震荡”：二次趋势把弹道送进敌人所在的横向区间，小正弦在区间内上下扫，从而让一条曲线经过多个不同高度的敌人。参数边界：c1 ±8、c2 ±0.5、a 0–6、w 0.5–8、phi ±2π；复杂度 6，同分时排在简单家族之后。seeds.py 的 ripple_seeds 生成两类种子：一类用“趋势 + 震荡在目标点的值”反解 c1，使整条曲线仍精确穿过该敌人；另一类对最近 3 个敌人的两两组合解 2x2 方程，让二次趋势穿过两个敌人，震荡只负责中间和两端。refine.target_repairs 也支持 ripple（重解 c1），坐标精修沿用 bounds()。SolveConfig.families 可限制搜索族；默认含 ripple，MLP 标签生成传 LEGACY_FAMILIES（四族）以免破坏已有模型输出布局。

地形绕行：seeds.py 的 terrain_clearance_seeds 对射手到敌人直线上的每个障碍，分别生成从上、从下绕过的二次曲线种子（过射手、障碍上方/下方 1 个单位、敌人三点）。solve_shots 的合法候选现在必须 hit_set 非空，所以只撞地形、没有击杀的直线不会再被当成推荐；无命中时 stop_reason 为 no_hit_candidate（有合法但零命中）或 empty_pool。全高墙仍无解。

地形改造候选是独立通道，不和击杀候选混排：

    from gwbot.solver import TerrainConfig, solve_terrain_shots

    terrain = solve_terrain_shots(ctx, TerrainConfig(time_budget_s=1.5, seed=0))
    for candidate in terrain.candidates:
        print(candidate.expression, candidate.value.value)
        print(candidate.target.obstacle_index, candidate.target.point_px)

它返回的候选不是击杀：曲线要停在指定的地形圆上，value 是通道开闭的几何代理。调用方（scripts/recommend.py）必须单独展示，并由人决定用不用。terrain_value(ctx, crater_px, ...) 也可以单独调用，crater_px 是平面位图坐标，不是截图坐标；截图坐标用 gwbot.sim.plane_to_capture 换算。

只跑单个目标的旧用法仍然可用，适合调试和消融：

    evaluator = GameEvaluator(ctx)
    solver = GeneticSolver(
        evaluator,
        config=GAConfig(time_budget_s=2.0, seed=0),
        seeds=algebraic_seeds(evaluator.targets),
    )
    result = solver.run()
    print(evaluator.expression_for(result.best))

开发用玩具场景：

    from gwbot.solver import Target, ToyEvaluator

    evaluator = ToyEvaluator([Target(dx=12.0, dy=8.0)])
    ...

命令行演示：

    cd botmain
    py -3 scripts/ga_demo.py --simple
    py -3 scripts/ga_demo.py --top 5

已经定下的实现口径

第一，Genome 的基因是相对参数化 F(t)，F(0)=0，常数项由其他参数解析导出。这不是游戏的坐标系。游戏里表达式 x 是世界 x（TEAM2 取朝向镜像 x_facing = -x_world），曲线从士兵圆边缘起步，游戏用 offSet 把 f 竖直平移到边缘点，所以加性常数被完全抵消。输出到游戏时必须用 Genome.expression_at(x_shooter_facing) 把水平坐标平移到世界系，见企划 1.2 和 5.1。

第二，GameEvaluator 调用 gwbot.sim.simulate：世界 x、边缘起点、0.01 步长与减半、7 像素严格命中、地形位图、边界和爆炸坑都按客户端规则实现。默认 fast 模式；最终候选要用 exact=True 复核。fast 模式在陡峭段跳过减半采样，可能漏掉士兵或薄地形，并把 steep 标出来。

第三，GA 按 Genome.key() 缓存评估，重复个体不重复计数；GameEvaluator 自己不做缓存。

第四，历代评估过的个体都进存档，最终 top-K 从存档里取，不是只从最后一代取。

第五，top-K 按分数排序，先按表达式的五位数格式去重，再用固定前向网格上的形状距离过滤。两条曲线最大差小于 shape_tolerance（默认 1.0 个世界单位）时只保留分数高的那条。

第六，solve_shots 的搜索阶段用 GameEvaluator(exact=False, focus=子集)，只给聚焦目标计击杀价值；最终复核用 GameEvaluator(exact=True) 在完整上下文上重新计分，所以子集外的意外击杀仍然加分。返回的候选必须通过全部硬约束，否则整体返回空集，不做降级推荐。

第七，时间预算按子集大小分配：单目标占搜索时间的 0.5，双目标 0.35，三目标 0.15，同类子集均分。预算太小时先裁剪子集数量，每个子集至少 0.06 秒。精确复核单独预留 0.25 秒（且不超过总预算的 40%）。

第八，地形改造是独立通道。terrain_targets 在半径 r+margin 的圆上取朝向射手的一侧，用解析线段-圆求交丢掉被其他圆挡住的目标，按阻挡敌人数和距离排序，每圆最多 8 个点、全局最多 6 个目标。每个目标单独切一段 GA 时间，fast 搜索、exact 复核（坑心到采样点默认 2 像素容差），最后按 terrain value 排序。它不复用 solve_shots 的候选池、子集预算或排序。

当前函数族

多项式：c1 x + c2 x^2 + ... + cn x^n，n 从 1 到 5，系数限制在正负 8。
正弦：a sin(b x + c)，再减去 a sin(c) 使 f(0) = 0。
绝对值：a abs(x - b)，再减去 a abs(b)。
指数：a exp(b (x - c))，再减去 a exp(-b c)。

第一版只注册这四族。对数、根式、有理和组合族在企划里有设计，但还没实现：定义域、解析器兼容性和变长项列表的基因表示都还没定。

表达式语法（已核对客户端词法）

客户端先小写化；把减号展开成加负号；把 exp 换成 e^；把逗号换成点。token 只有数字、x、y、y'、括号、+ - * / ^、sqrt、log、ln、abs、sin、cos、tan、e、pi。支持隐式乘法（2x、2(x+1)、sin(x)cos(x)）。log 是常用对数，ln 是自然对数；e 是自然常数，pi 是圆周率。未知字符会被静默忽略，不会报错；数字不能用科学计数法。expression_at 只生成这些 token，测试里用同一套正则做了检查。

已知的坑

不要拿 ToyEvaluator 的分数选真实射击。它把曲线当采样点集，检查与圆的最短距离，不模拟穿透顺序、爆炸、地形削减或回合推进。

不要直接把 expression() 输入游戏；先用 expression_for 或 expression_at 平移到世界坐标，否则只有射手恰好在世界原点时才碰巧对。

fast 评估在陡峭段是近似。最终候选必须 exact 复核；如果 steep 为真而分数又接近阈值，要把它当不可靠候选。

GameEvaluator 的命中依赖感知坐标和地形圆半径。地形边缘有抗锯齿，obstacle_margin_px 只是近似，必要时按校准样例调整。

表达式格式已经按客户端词法核对，但真实输入框的粘贴路径仍要用一局游戏复核。中文输入法会吞掉字母（尤其是 x），测试工具应改用剪贴板粘贴，不要逐键输入。

修复器只保证参数有限、在边界内、正弦和指数频率不为零。它不检查极点、队友穿越和地形碰撞；这些由仿真器评分和 legality.py 的最终硬约束处理。legality.py 的检查只在最终候选上执行，搜索中穿越队友仍然只是扣分：过早拒绝会让搜索失去有用路径。

客户端解析器对未知字符是静默忽略的，我们的 legality.py 故意更严格，遇到未知字符直接报错并拒绝该候选。这个差异是有意的，避免“游戏里不报错但弹道悄悄变了”。

地形估值是几何代理，不是企划 5.7 的“反事实解复杂度”。LaneBaseline 对每个（我方士兵，敌人）对用 exact 直线仿真判断通道开闭；新开通道按 our_lane_gain 加分、按 exposure_penalty 扣暴露；没有完全打开时按 partial_effect_weight=0.1 乘削掉的实体比例计挖掘价值。u 到 i 和 i 到 u 是同一条线段，所以通道天然对称：默认 1.0/0.75 时对称通道净 +0.25，把 exposure_penalty 调到 2.0 就变 -1.0。这是有意暴露的保守/进取旋钮，不要当成 bug 去“修”。

坑只能用位图表达。apply_crater 返回的是新掩码，后续射击必须把这张掩码传给 simulate(..., mask=...)；不要拿坑心去改 ShotObstacle 的半径或位置，圆参数表达不了缺口。crater_px 和采样点是平面位图坐标（相对 plane_left/plane_top），叠图和打印前要换算成截图坐标。

真实地图的障碍圆通常有几十像素厚，一个 12 像素的坑穿不透，solve_terrain_shots 会返回 opened=0 的挖掘型候选，value 很小。这是当前模型的真实边界，不是搜索失败；多回合累计和地形写回还没做。

随机种子固定时结果可复现，但前提是 Python 和 numpy 版本一致、评估器确定性。真实仿真器如果引入多线程或浮点归约顺序变化，要单独做确定性测试。

验收现状（2026-10-31）

scripts/eval_ga.py 在合成基准上跑 solve_shots，2 秒预算，60 个状态（id / ood_density / ood_teams 各 20）：命中率 1.000，多杀率 0.583，友伤率 0.000，合法率 1.000，p50 1495 毫秒，p95 1811 毫秒。合成状态保证至少一个敌人有清空的地形通道，所以在分布内 95% 命中率这条验收上通过。这个数字只说明求解器在这批合成状态上的表现，不等于实机命中率；实机还受感知误差、地形半径近似和客户端版本影响。

固定种子可复现的前提是各子集停在代数上限而不是墙钟。eval_ga.py 的完整输出里有 stop_reason，时间预算生效时每次运行的代数和延迟会不同，比较实验时要固定 --generations 或报多次运行的中位数。

地形候选：tests/test_terrain_shot.py 共 17 项，覆盖坑掩码、近侧采样、遮挡过滤、友军挡线、薄墙对称通道 +0.25、暴露惩罚翻转符号、部分挖掘折价、无地形/无敌人、确定性、配置校验。合成厚墙场景（x=400 一列半径 4 的圆）返回 3 个合法候选，应用坑后直线 exact 仿真命中敌人，removed_px=184。真实截图上大障碍圆只能给出 opened=0、value≈+0.01 的挖掘候选。地形候选还没有实机验证，也没有地形写回。

目标点精修：refine.py 的 target_repairs 不重新跑 GA，而是把候选池里的基因组按最近的 1–2 个未命中敌人重新拟合参数（poly 改线性项，sin/abs/exp 改幅度），让曲线精确穿过目标，再做 exact 复核。coordinate_refine 再对前几名候选做小步坐标搜索，只接受评分严格变好的变化。SolveConfig.target_repairs / refine_candidates 控制是否启用及数量（默认 2/2，深度模式 3/3，0 关闭）。地形绕行种子还包含过障碍两侧清障点的三次曲线，专门处理单峰二次曲线会削到肩部的宽障碍。它专门处理“GA 已经找到接近目标的形状，但差几像素”的情况。实机保存帧 test2_battle1.png 在加入精修前只有地形 fallback，加入后得到 1 个命中 index 2 的击杀候选；facing_battle1.png 的候选从 3 个增至 5 个。精修不能凭空创造被完整高墙挡死的解，也不替代 GA 搜索。

下一步

真实试射验证 GA 生成的表达式（含 TEAM2 镜像）。
地形候选的实机验证和地形写回：开火后重新截图，把新地形重新感知成圆或位图，后续仿真是位图加 mask。
批量向量化仿真评估，降低单位时间的评估次数瓶颈。
极点主动移出区间、路径长度上限等更细的硬约束修复。
把 MLP 提案接进同一个候选池，复用精确复核和硬约束。
用感知基准集测 ood_perception 分裂，看感知误差吃掉多少命中率。

2026-11-01 更新

path.py 新增确定性网格 DP 折线候选：在前向/纵向 0.5 世界单位网格上做 DP，障碍按感知圆或 terrain_mask 处理，边用精确线段-圆判定，RDP 简化后编码成 abs() 公式（Family.PATH）。它和 GA 候选一起做 exact 复核、legality 和友伤过滤；GA 不会随机生成或变异 PATH，repair/bounds 对它是空操作。SolveConfig.use_path=False 关闭它（纯 GA 消融），eval_ga.py --no-path 透传；MLP 标签生成传 LEGACY_FAMILIES 时自动禁用，避免 tensors 报 unknown family 'path'。路径候选在 2026-11-01 的实机日志里曾作为首选命中两个敌人。

精修已稳定：target_repairs + coordinate_refine 默认启用（target_repairs=2、refine_candidates=2），深度模式 3/3。地形写回已经由 sim/engine.py 的 advance 实现（坑刻进 terrain_mask、命中士兵移除），solver README 旧的“地形写回还没做”说法作废；实机回合推进和多回合累计仍未验证。

hard E1（2026-11-01，3 split × 4 预算 × 10 状态）：命中率被可解上限锁死（id 0.70、ood_density 0.30、ood_teams 0.90）；折线候选把平均击杀提高 0.10–0.40，GA 命中率没有上升。合成基准 60 状态两秒预算仍是命中率 1.000、合法率 1.000、p95 1811 ms。全套测试 188 项。

D0–D4 选择基线在 gwbot.decision（不是 solver）：见 src/gwbot/decision/README.txt。
