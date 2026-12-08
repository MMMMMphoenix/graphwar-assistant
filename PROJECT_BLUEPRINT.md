GRAPH WAR 求胜辅助器 工程蓝图

版本：2.3（GA 与 MLP 对比版）
日期：2026-10-27
依据：PROJECT_PLAN_V2.md 2.3
定位：企划回答为什么做、做什么；本文件回答怎么做、代码怎么组织、流程怎么走、十二周怎么排。

游戏本体：game，说明见 game/README.txt
工程目录：botmain，说明见 botmain/README.txt
开源参考：OPEN_SOURCE_BOTS.md
参考源码：references/oss
许可证声明：THIRD_PARTY_NOTICES.txt
感知层说明：botmain/src/gwbot/perception/README.txt

阅读说明

本文件是纯文本，不使用 Markdown 语法。所有路径相对于项目根目录 graphwar_bot，代码路径前缀 botmain。图中的方块、圆点只表示开发进度和里程碑。


一、大体思路

1.1 一句话

从真实游戏窗口读取画面，用校准过的仿真器当裁判，用遗传算法或 MLP 生成候选，用决策层选择动作，最后把推荐交给人类确认。先保证看得见，再保证算得准，然后比出哪种生成方法更好，最后才追求选得好和学得快。

1.2 三个基本判断

判断一：屏幕方案的第一不确定性来自感知，不是来自物理。

游戏的物理是确定的，同一表达式在同一状态下结果固定。但辅助器拿到的状态是近似的：士兵中心可能偏一两个像素，障碍半径可能差一点，偶尔还会漏检一个敌人。决策层必须把这种误差当成风险来源，而不是假装状态精确。

判断二：射击生成决定能力边界，决策决定胜率，两者要分开验证。

射击生成回答这一回合有哪些动作在物理上可行，每个动作会带来什么结果。遗传算法靠搜索，MLP 靠学习，两条路线输出同一类候选，所以可以放在同一把尺子下比较。没有候选，决策层无牌可打，所以生成是能力下限。

决策层回答在这些动作里哪一个最有利于最终胜利。同一个候选池，换一种选择策略，胜率可以差出十几个百分点。这是 E2 要测量的东西，不能和 E1 的方法差异混在一起。

判断三：外部辅助器比协议 bot 更适合当前目标。

本地拉取的游戏项目不是官方源码，直接按它的协议做会绑在一个非官方端口上。真实游戏没有公开 bot 接口，屏幕读取是唯一能保持游戏文件独立、又能直接服务真实游戏的方式。

代价是状态近似、需要人工确认、需要校准。收益是版本相对独立、不修改游戏、不读内存、可以合法地做成一个桌面辅助工具。

1.3 三个闭环

在线决策闭环，周期是一回合。

热键触发，截图，检测，置信度检查，必要时人工修正，构建感知状态，校准仿真，生成候选，威胁评估，决策选择，显示推荐，人类确认并开火，观察结果，写日志。预算二到四秒，最长不超过十秒，任何时刻保留一个可用的保守推荐。

校准闭环，周期是一周或每次游戏更新。

真实试射，记录前后截图，比较预测和真实弹道、命中集合、爆炸、地形变化，修正仿真参数，重跑一致性测试。校准不达标就不进入决策实验。2026-10-27 已跑通第一发闭环：世界 x 语义平均偏差 0.29 像素，地形终点和坑心 (截图 144,63) 与游戏一致；同一帧暴露出感知射手中心 y 偏 +4.3 像素，已列为下一项修正。

离线学习闭环，周期是一天到一周。

感知日志、校准日志、仿真与联赛日志，特征和标签，训练 MLP 候选生成器、候选先验、排序器和价值网络，接入在线，固定对局集、留出对手组和感知基准集回归测试。两项都不退化才上线。MLP 的标签来自 GA，DAgger 的新样本也由 GA 补标；这条闭环的产出必须带数据集版本和标注成本记录。

对手模型不在这个闭环里。它完全在线，按对手逐局更新，不做群体训练。人类对局数据也不在训练管线里：这款游戏对人类太难，能收集到的多数是乱玩，少量认真局只作验收和感知校正。训练标签优先来自校准仿真器，其次来自多风格联赛，不来自和单一内置机器人的批量对局。

1.4 建设顺序

第一步，看得见，第一周。复用感知模块，标定十字原点和像素比例，跑通真实窗口截图、士兵和障碍检测、人工修正。十字和像素比例已经完成：十字固定在平面中心 (400,240)，比例 15.4 像素/单位。剩下的感知坐标标定和人工修正还在做。

第二步，算得准，第二周。状态编码、校准仿真器，真实试射对齐，命中集合和地形变化一致。正常函数模式的仿真器已经完成，规则和 jar 常量核对一致；端到端试射复核也已完成（2026-10-27，世界 x 假设 0.29 像素，射手相对假设 1.94 像素且起始角不符；地形终点和坑心与游戏一致）。还剩从感知自动构造 ShotContext 和微分方程模式；地形变化后的状态推进已在 sim/engine.py 实现，实机验证待做。

第三步，打得中，第三周。遗传算法、单目标和多目标求解、推荐面板、复制粘贴、人类确认开火。

第四步，学得快，第四周。MLP 数据管线、第一版模型、约束修复、GA 兜底、推理延迟测量。

第五步，比得清，第五周。E1 第一轮、方法成本表、D0 到 D3 决策基线，过闸门一。

第六步，选得好，第六到第七周。一步安全、地形价值、多目标评分、D4、D5a 原型。

第七步，学得深，第八到第九周。对手联赛、自对弈、策略价值网络、D5b，过闸门二。

第八步，说得响，第十到第十一周。完整 E1、E2、E3 和消融，regret 分解，真实游戏抽检。

第九步，发布，第十二周。文档、演示、基准表、合规说明。

第一周不重写检测，只做标定和验收。第二周校准不达标，不进入第三周。第五周 E1 没跑出结论，不进入强化学习。

当前进度，2026-11-01：正常函数模式的规则已定案，gwbot.sim 和 GameEvaluator 已落地；真实试射复核完成第一发（世界 x 0.29 像素，地形终点/坑心一致），并用红圈参考在 6 张真实帧上测到检测中心 dy=-4.76 像素（提供可选 centre_offset_px）。GA 第二版、地形绕行种子、目标点/坐标精修、确定性 abs 折线候选（solver/path.py）和地形改造通道都已实现，入口是 solve_shots / solve_terrain_shots。合成基准（60 状态，2 s）命中率 1.000、合法率 1.000、p95 1811 ms；hard split 去掉清空通道保证后，正式 E1（3 split × 4 预算 × 10 状态）的命中率被可解上限锁死（id 0.70、ood_density 0.30、ood_teams 0.90），折线候选把平均击杀提高 0.10–0.40。MLP 数据管线和 K 头模型已完成：2200 状态、10962 标签、0 失败；验证式推理（提案 + 目标点吸附 + 坐标精修 + exact 排序）在合成四份 split 的 top-1 都是 1.000（上限，不是实机），每状态约 200–290 ms；真实保存帧 MLP 单独 4/6、MLP+GA 兜底 6/6。兜底已扩为“0 命中或单杀多敌”，并用 MLP 提案给 GA 做种子；DAgger 两版（14/41 条标签）都不替换 v1。决策层 D0–D4 已实现为同候选池上的选择基线，D3−D1 的 threat_ratio 只有 +0.025，低于 +0.030 闸门，按规则暂停深度决策。感知基准工具链（template/evaluate/synthetic）和稳定性测量已完成，但 300 张真实截图/100 张人工修正、2 万状态数据、对手联赛/回合胜率、实机 100+ 试射和发布仍未完成。不要因为求解器能跑就跳过感知标定，也不要把合成基准的命中率当成实机命中率。

1.5 工程原则

原则一，Java 客户端是唯一游戏本体和唯一真值。game 目录下的 graphwar.jar 是真正的游戏程序，几何、爆炸、地形规则都以它的实际表现为准。本地 Rust 项目只是逆向复刻的阅读材料，不参与运行，也不作为任何规则的依据。

原则二，感知与决策分离。感知层只输出带置信度的状态，不猜敌人意图；决策层只消费状态，不直接读像素。

原则三，不确定度显式化。每个士兵和障碍都带 uncertainty，碰撞检测用保守膨胀半径，推荐面板标出低置信度检测。

原则四，人工确认开火。默认只显示推荐和复制表达式，由人粘贴并发射。自动输入是可选功能，默认关闭。

原则五，精确优先。能用仿真算清楚的，不用模型猜。模型的输出必须能追溯到仿真标签或真实试射标签。

原则六，接口分离。求解器只生成候选，不做选择；决策层只选择，不生成表达式；仿真器只判定，不学习。

原则七，anytime 与兜底。先给一个可用推荐，再逐步精修。时间到就给当前最优，永远不给非法表达式。

原则八，许可边界。只复用 MIT 代码并保留声明，GPL 和无许可证代码只作阅读参考，不复制进核心项目。

原则九，先证明再优化。每个模块上线前先回答它相对基线多赢了多少，没有增益就删掉。

1.6 成功标准

能用：真实窗口连续捕获十分钟不崩溃，探针能稳定输出状态。

看得准：基准集士兵召回率不低于百分之九十八，误检率不高于百分之二，中心误差中位数不超过两个像素。

算得准：真实试射的命中集合一致率不低于百分之九十九，爆炸死亡一致率不低于百分之九十八，地形交并比不低于零点九五。

打得中：GA 单目标命中率不低于百分之九十五，完整推荐不超过五秒。

学得快：MLP 分布内 top-1 命中率不低于 GA 同预算的百分之九十，合法率不低于百分之九十九，推理中位数小于十毫秒。

比得清：第五周闸门能画出 GA 和 MLP 的预算曲线和交点，并给出包含标注成本的方法成本表。

会选：第五周 D3 相对 D1 胜率提升至少三个百分点，第九周 D5b 在留出组上相对 D4 提升至少三个百分点。

站得稳：仿真中对内置机器人八级胜率不低于百分之五十，推荐不出现自毁掩体。

能解释：regret 分解、感知消融、失败案例都能写清楚原因。

可复现：新环境按 README 一条命令跑起来，基准表能重跑出同样结论。

1.7 明确不做

不做协议内自动 bot 作为主路径。

不修改游戏文件，不注入进程，不读取游戏内存。

不默认自动开火，不绕过人类确认。

不在公开服务器、真人排位或未经授权的环境中使用。

不复制 GPL 或无许可证代码进核心项目。

不做端到端 CNN 直接输出函数；MLP 只吃结构化状态，不吃原始像素。

不把强化学习当主线；它是第三方向，排在 E1、E2 之后。

不因为感知模块是现成的就跳过标定和基准集。

不在校准不达标时继续做决策实验。

不为了数字好看而牺牲仿真一致性。


二、项目骨架

2.1 分层与依赖

系统分为十层。

第 1 层，捕获层。窗口枚举、客户区定位、PrintWindow 离屏截图、桌面截图回退、空白帧和重复帧检查。

第 2 层，感知层。坐标区检测、障碍检测、士兵检测、置信度估计、调试图、人工修正接口。

第 3 层，状态层。像素到世界坐标、队伍标注、感知状态对象、不确定度、快照、回放。

第 4 层，仿真层。表达式解析、弹道、碰撞、爆炸、地形变化、死亡结算、校准参数、一致性测试。

第 5 层，求解层。函数族、代数种子、遗传算法、MLP 候选生成、约束修复、多目标、地形改造、候选池。GA 和 MLP 输出同一类候选，共用同一个候选池接口。

第 6 层，威胁层。敌方易发现度（最小复杂度、解集体量、函数族、容差）、技能后验、士兵价值、暴露计算。输入是带不确定度的状态。威胁不是“有没有解”，而是对手发现并打出来的概率。

第 7 层，决策层。行动评分、一步安全、搜索、风险偏好、动作选择、推荐生成。强化学习策略只在这一层工作，作用在候选集上。

第 8 层，输出与交互层。候选面板、热键、剪贴板、粘贴、可选自动输入、人工确认记录。

第 9 层，学习层。MLP 训练与数据管线、候选先验、排序剪枝、价值网络、策略价值网络、对手模型、感知置信度校准。

第 10 层，评估层。真实对局日志、仿真跑批、E1 方法对比、E2 决策对比、E3 感知消融、消融、regret 分解、报告。

开发参考不属于任何一层。本地 Rust 复刻项目只用来读别人的实现思路，不接入主链路，也不能作为感知或规则的验收环境。

依赖方向如下。

Java 本体窗口 → 捕获层 → 感知层 → 状态层 → 仿真层与威胁层 → 决策层 → 输出层 → 人类确认 → 回到 Java 本体

求解层依赖仿真层，向威胁层和决策层提供候选。GA 的标签同时流向学习层的 MLP 训练管线。

威胁层内部调用求解器从简到繁搜索，取敌人每个最简单解和它的复杂度统计，合成易发现度；它不把“有没有解”直接当成威胁。

学习层为决策层提供先验、排序和估值，不直接提交动作。

评估层只读日志和公开接口，不进入在线路径。

开发适配层只向状态层输出，不绕过状态层直接控制决策。

2.2 目录结构

graphwar_bot
  README.md
  LICENSE
  THIRD_PARTY_NOTICES.txt
  PROJECT_PLAN_V2.md
  PROJECT_BLUEPRINT.md
  OPEN_SOURCE_BOTS.md
  game
    README.txt
    run.sh
    graphwar.jar（仅本地，不提交）
  botmain
    README.txt
    pyproject.toml
    requirements-perception.txt
    configs
      default.yaml
      perception.yaml
      solver_fast.yaml
      solver_deep.yaml
      factor_sd.yaml
    src
      gwbot
        __init__.py
        config.py
        perception
          __init__.py
          window_capture.py
          state.py
          confidence.py
          correction.py
          calibration.py
          name_tags.py     名字牌颜色分组（已实现）
          benchmark.py     感知基准匹配/召回/中心误差度量（已实现）
          README.txt
          vendor
            graphwar_aim
              capture.py
              vision.py
              geometry.py
              config.py
              LICENSE
              NOTICE.txt
      state
        __init__.py
        model.py
        belief.py
        replay.py
      sim
        __init__.py
        rules.py        客户端常量与校准参数
        context.py      射手、目标、障碍、朝向
        trajectory.py   正常函数模式的弹道、命中、地形、爆炸坑
        terrain.py      坑掩码、削除计数、平面/截图坐标换算
        expression.py   (待做) 表达式语法自检和微分方程模式
        engine.py       开火后回合推进：坑写入权威地形位图、命中士兵移除
      solver
        __init__.py
        families.py
        seeds.py
        subsets.py      敌人目标子集（单/双/三目标）
        objective.py
        game_evaluator.py 真实弹道适应度，fast/exact
        ga.py
        optimize.py    (待做) CMA-ES 局部精修
        pool.py         候选池，表达式与形状去重
        legality.py     客户端词法解析与输出硬约束
        solve.py        solve_shots 门面
        refine.py       目标点重拟合和坐标精修（已实现）
        path.py         确定性网格 DP 折线 + abs 公式（已实现）
        terrain_shot.py 地形改造候选：采样、GA、通道反事实估值
      eval
        __init__.py
        benchmark.py    合成基准状态（id / 密度 / 队伍）
        metrics.py      命中率、多杀率、友伤率、合法率、延迟
      threat（待做；D2/D3 目前用 decision/policies.py 的简化威胁值）
        __init__.py
        solvability.py
        value.py
        exposure.py
        skill.py
      decision
        __init__.py
        policies.py     D0–D4 选择、威胁、暴露、一步安全风险（已实现）
      search（待做）
        __init__.py
        expectimax.py
        beam.py
        mcts.py
      opponent（待做）
        __init__.py
        beta.py
        style.py
        changepoint.py
      learning
        __init__.py
        encoding.py     relative-32x32-v1 状态编码、记录重建 ShotContext（已实现）
        dataset.py      GA 标签、JSONL 分片、manifest、failed 集（已实现）
        quality.py      全量重放/重复/分布检查（已实现）
        tensors.py      训练张量、家族下标、参数掩码（已实现）
        param_stats.py  数据驱动的参数归一化常数，mlp 与 curves 共用（已实现）
        curves.py       曲线级辅助损失、解析雅可比和截断（已实现）
        mlp.py          K 头 MLP、WTA、Adam、模型卡、候选解码（已实现）
        evaluate.py     exact 仿真评估 top-1/top-K/友伤/延迟（已实现）
        dagger.py       (待做) DAgger 补标
        prior.py        (待做) 候选先验
        ranker.py       (待做) 候选排序
        value_net.py    (待做) 决策价值网络
        confidence.py   (待做) 感知置信度校准
      rl（待做，受第九周闸门约束）
        __init__.py
        league.py
        selfplay.py
        reward.py
        policy_value.py
        ppo.py
        mcts_policy.py
      output
        __init__.py
        clipboard.py
        hotkey.py
        overlay.py
        confirm.py
      ui
        __init__.py
        panel.py
        correction_view.py
        settings.py
      eval
        __init__.py
        runner.py
        metrics.py
        ablation.py
        factor.py
        report.py
      cli
        __init__.py
        main.py
        probe.py
        calibrate.py
        recommend.py
        session.py
        train.py
        replay.py
    tests
      test_perception_synthetic.py
      test_perception_real_sample.py
      test_perception_benchmark.py
      test_state_labels.py（待做）
      test_parity.py（待做）
      test_solver_ga.py
      test_solver_v2.py
      test_solver_path.py
      test_solver_refine.py
      test_solver_ripple.py
      test_sim_trajectory.py
      test_terrain_shot.py
      test_engine.py
      test_learning_dataset.py
      test_learning_mlp.py
      test_learning_infer.py
      test_decision_policies.py
      test_overlay_ui.py
      test_name_tags.py
      test_perception_benchmark.py
      test_scoring.py（待做）
      test_regression.py（待做）
    scripts
      perception_probe.py
      perception_stability.py
      perception_benchmark.py
      ga_demo.py
      recommend.py
      eval_ga.py
      e1_compare.py
      decision_baseline.py
      eval_real_frames.py
      overlay.py
      gen_mlp_data.py
      check_mlp_data.py
      spotcheck_mlp_data.py
      train_mlp.py
      eval_mlp.py
      dagger_labels.py
      capture_replay.py（待做）
      calibrate_shots.py（待做）
      make_report.py（待做）
    tools
      game_window.py
    data
      screenshots
      perception_benchmark
      calibration
      sessions
      replays
      solver_logs
      mlp
      rl
  references
    oss

2.3 目录职责

game：Java 游戏本体目录。README.txt 记录来源、哈希、运行方式和许可边界；run.sh 启动客户端；graphwar.jar 只保存在本地，不提交、不分发。这是项目唯一的游戏本体。

botmain：辅助器工程目录，除文档和本体之外的所有代码都在这里。

botmain/scripts：感知探针、GA 玩具演示和一次性工具。

botmain/tools：测试用窗口驱动 game_window.py，负责点击、剪贴板粘贴和截图。它不是辅助器功能，只用于摆局和调试。公式必须走 paste，逐键输入会被中文输入法吞字母。

perception：窗口捕获、坐标区检测、士兵和障碍检测、置信度、人工修正、标定工具。vendor/graphwar_aim 是 MIT 许可的 graphwar-aim 感知模块。2026-11-01 新增：士兵编号统一为截图从左到右；红圈参考测得检测中心 dx=-0.06、dy=-4.76 px，state 提供可选 centre_offset_px（默认 0）；benchmark.py 和 scripts/perception_benchmark.py 提供 template/evaluate/synthetic，scripts/perception_stability.py 做真实帧偏差测量。300 张真实截图和 100 张人工修正尚未完成。

state：状态对象、队伍标注、不确定度、信念状态、快照、JSONL 回放。

sim：正常函数模式的校准弹道已实现：世界 x、TEAM2 朝向镜像、士兵边缘起点、切线角、0.01 步长与减半、7 像素严格命中、地形位图、边界、半径 12 的爆炸坑、fast/exact 两种模式。2026-10-27 的第一发真实试射叠图确认了世界 x 语义（平均偏差 0.29 像素）和“非纯白像素即实体”的地形规则（终点和坑心与游戏一致）。2026-10-31 补上 terrain.py：apply_crater / crater_removed_px 在 450x770 平面位图上削出半径 12 的坑，输入掩码不被修改；plane_to_capture / capture_to_plane 负责平面位图和截图坐标换算。2026-10-31 又补上 engine.py：advance(context, trajectory) 把坑刻进 ShotContext.terrain_mask，删除被弹道命中的士兵，后续仿真优先读位图；实机回合推进和一致性工具待验证。

solver：函数族定义、代数种子、遗传算法、GameEvaluator 真实适应度、约束修复、多目标子集、候选池、地形绕行种子、目标点/坐标精修（refine.py）、确定性网格 DP 折线（path.py，Family.PATH + abs 公式）、地形改造候选（terrain_shot.py：半圆采样、GA 瞄准坑位、exact 复核、通道开闭反事实估值）。solve_shots 和 solve_terrain_shots 是两条独立通道，预算和候选排序互不混用；path 候选与 GA 候选一起 exact 复核，`use_path=False` 用于纯 GA 消融，MLP 标签生成传 LEGACY_FAMILIES 自动禁用 PATH。optimize.py 保留 CMA-ES 作为可选局部精修。

threat：敌方易发现度缓存、最小复杂度告警、士兵价值、暴露增量、技能后验。

decision：`policies.py` 实现 D0–D4 选择基线，共用 solve_shots 候选池：D0 随机、D1 最近、D2 威胁、D3 威胁+暴露、D4 一步安全（advance 后让剩余敌人用 150 ms 求解器探测反杀，风险=最佳击杀数×价值）。候选按命中集合去重，支持目标权重和多 seed 候选池。加权/多样候选池下 D3−D1 的 threat_ratio 为 +0.025，低于 +0.030 闸门，深度决策暂停；对手联赛、回合推进和胜率评估尚未实现。

search：一步 expectimax、beam search、MCTS 接口、价值接口。

opponent：Beta 技能后验、风格统计、变化点检测。

learning：MLP 数据侧和第一版模型已实现。encoding.py、dataset.py、quality.py、tensors.py、param_stats.py、mlp.py、curves.py、evaluate.py、infer.py 加 scripts/gen_mlp_data.py、check_mlp_data.py、spotcheck_mlp_data.py、train_mlp.py、eval_mlp.py、dagger_labels.py：GA 标签每条 exact 重放（用舍入后的记录重建上下文），只保留有击杀的状态；2200 状态/10962 标签/0 失败，全量检查 0 问题。网络是两层 ReLU、K=5 头、WTA 损失、手写 numpy 反向传播；v1 单次前向 test_id top-1 5.7%、top-5 33.0%、前向约 1 毫秒。验证式推理（提案 + 目标点吸附 + 坐标精修 + exact 排序）在合成四份 split 的 top-1 都是 1.000（上限），每状态约 200–290 ms；旧置信度口径的 test_id 是 41.7%/93.3%。曲线损失 v4 回退（top-5 27.0%），目标点邻域损失 v10 在验证式口径下与 v1 持平但友伤略高，均不作主线。GA 兜底默认开启，触发“0 命中或单杀多敌”，并用 MLP 提案做种子；DAgger 两版（14/41 条标签）未提升 hard 命中，不替换 v1。`eval_mlp.py --verified` 才是浮窗口径。只读浮窗 scripts/overlay.py：红圈/Fire 检测和遮挡兜底、名字牌颜色分组、GA/MLP 模型切换（默认多杀兜底、来源列）、手动额外队友、方向自动/左/右、可选左右半场实验分组、滚动/DPI 响应式布局、复制/粘贴/粘贴地形、粘贴前复核、0 命中拦截和地形 fallback，不自动开火。候选先验/排序器、价值网络、感知置信度校准和正式 2 万状态数据仍待做。全套 188 项测试通过。

rl：候选集 MDP、对手联赛、自对弈循环、奖励计算、策略价值网络、PPO 和 MCTS 策略接入。它只在 E1、E2 基线完成之后启用。

output：剪贴板、粘贴、热键、候选面板、人工确认记录、可选自动输入。

ui：覆盖层、人工修正界面、设置、调试可视化。

eval：真实对局日志、仿真跑批、指标、消融、因子实验、图表报告。

cli：感知探针、校准、推荐、会话记录、数据生成、MLP 训练、方法对比、RL 训练、回放分析、本体试玩。

tests：感知合成测试、感知基准测试、状态标注测试、校准一致性测试、求解器回归、评分测试、端到端回归。

data：截图、校准语料、会话日志和回放，默认不进版本库。

2.4 核心数据对象

PerceivedState

  士兵列表 soldiers，元素为 SoldierObs
  障碍列表 obstacles，元素为 ObstacleObs
  当前开火士兵编号 shooter_index
  坐标区像素矩形 plot_rect
  画面尺寸 frame_shape
  来源 source，取值为 printwindow、screengrab 或 image
  时间戳 timestamp
  备注 notes

SoldierObs

  编号 index
  世界坐标 x
  世界坐标 y
  像素坐标 px
  像素坐标 py
  队伍 team，取值为 self、ally、enemy、unknown
  不确定度 uncertainty，单位为世界单位

ObstacleObs

  圆心 x
  圆心 y
  半径 r
  不确定度 uncertainty

BeliefState

  名义状态 nominal，即 PerceivedState
  士兵位置分布，先按各向同性高斯近似
  障碍半径分布，先按半径加不确定度处理
  检测置信度 confidence
  人工修正标记 corrected
  可选的对手技能后验

CalibrationParams

  世界边界 x ±25，y ±14.61
  平面像素 770x450，15.4 像素/单位，截图原点 (400,240)
  士兵半径 7 px，命中判定为严格小于 7
  爆炸半径 12 px，只削地形，无溅射
  弹道步长 0.01，最大步数 20000，单步距离平方上限 0.001，最小 x 步长 1e-5
  函数坐标口径：表达式 x 是世界 x；TEAM2 镜像成朝向坐标；y 不镜像
  起点：士兵圆边缘，切线迭代，角度容差 pi/360，最大迭代 100
  加性常数被 offSet 抵消，f(x) 与 f(x)+c 等效
  地形移除阈值：非白像素即碰撞
  回合推进规则
  已知差异列表（2026-10-27 真实试射后）：
    感知射手中心 y 偏 +4.3 px，未修正前整条弹道平均偏 4.29 px
    障碍抗锯齿边缘用 obstacle_margin_px=0.5 近似，数值只经一发验证
    客户端每场对局在第一回合完成后即结束，多回合推进尚未复核
    微分方程模式、地形更新后的状态推进尚未实现

StateEncoding

  编码版本 encoding_version，例如 relative-32x32-v1
  目标特征矩阵，最多八个目标，带掩码
  32 乘 32 地形占据栅格
  全局特征向量
  归一化参数，必须与训练时一致

CandidateBatch

  生成方法 method，取值为 ga、mlp 或 hybrid
  候选列表 candidates
  本次预算 budget_ms
  是否使用兜底 fallback_used
  生成总耗时 total_ms

MLPSample

  与企划 9.8 的 JSONL 字段一一对应
  state_id、map_seed、split、source、turn
  shooter、targets、obstacles、canvas、grid_version
  labels 列表，每项含 family、params、expression、hit_set、kill_count、complexity、ga_time_ms

Transition

  与企划 9.9 的 JSONL 字段一一对应
  episode_id、step、state、candidates、action、reward、next_state、terminal、opponent_id

Candidate

  表达式 expr，直接就是玩家要输入的文本
  函数族 family
  参数 params
  合法标记 legal
  预测命中集合 predicted_hits
  实际命中集合 actual_hits
  地形改动 terrain_delta
  友伤风险 friendly_risk
  暴露增量 exposure_delta，按发现概率差算，不只数新解
  表达式复杂度，项数、运算符数、系数个数
  最小复杂度下降幅度，暴露告警用
  生成耗时 gen_ms
  评估耗时 eval_ms
  置信度 confidence
  评分明细 score

ShotResult

  弹道路径 path
  穿透士兵 penetrated
  爆炸位置 explosion
  击杀集合 killed
  地形变化 terrain_after
  新状态 next_state

ScoreBreakdown

  集合击杀价值 kill_value
  地形收益 terrain_gain
  期望胜率 win_prob
  友伤惩罚 friendly_penalty
  暴露惩罚 exposure_penalty
  感知风险惩罚 perception_penalty
  复杂度惩罚 complexity_penalty
  时间惩罚 time_penalty
  总分 total

ThreatMap

  每个敌人对我方每个士兵的易发现度，含最小复杂度、解条数、函数族、容差
  每个解（尤其是最简解）的预计命中集合
  每个敌人的技能后验
  发现概率，等于技能后验乘易发现度
  每个敌人的威胁值，等于发现概率乘目标价值和回合紧迫度
  感知不确定度对复杂度统计的影响
  缓存版本号和搜索预算层级

Recommendation

  主动作 Candidate
  兜底动作 Candidate
  前 K 名候选及评分
  推荐理由，包括目标、预期收益、主要风险
  感知置信度和需要人工确认的检测
  总耗时

SessionRecord

  会话编号 session_id
  回合 turn
  截图路径
  感知状态 state
  人工修正
  候选列表
  推荐动作 recommended
  人类动作 human_action
  是否采纳 accepted
  结算结果 result
  各阶段耗时 timing
  对手描述 opponent

CalibrationSample

  样本编号
  地图或场景描述
  发射前截图
  输入表达式
  预测轨迹
  预测命中集合
  预测爆炸与地形
  发射后截图
  真实命中集合
  真实死亡
  真实地形变化
  差异摘要

2.5 模块接口

捕获层

  find_window 按标题子串查找窗口
  grab_client 抓取客户区图像
  grab_or_fallback 先离屏截图，失败后退回桌面截图
  check_frame 检查空白帧、重复帧和尺寸异常

感知层

  find_plot_rect 定位坐标区
  detect_obstacles 检测障碍圆
  detect_soldiers 检测士兵球
  analyze 输入图像，输出 Scene
  estimate_confidence 给每个检测打置信度
  save_debug 保存原图、覆盖图、掩码图
  apply_correction 应用人工增删和位置修正

状态层

  build_state 把 Scene 转成 PerceivedState
  label_teams 标注 self、ally、enemy
  to_belief 把不确定度转成信念状态
  save_replay 追加一条 JSONL
  load_replay 读取回放

仿真层

  simulate 输入相对曲线和 ShotContext，输出 Trajectory（点、命中、终止原因、爆炸坑）
  obstacle_mask 把感知到的地形圆光栅化成 450x770 位图
  GameEvaluator 在求解层，把 Trajectory 转成适应度分数
  (待做) parse_expression 表达式语法自检
  (待做) apply 输入状态和 Trajectory，输出新状态
  (待做) compare / calibrate 对比预测和真实试射，更新感知参数

求解层

  generate 输入状态和时间预算，输出候选列表；method 选择 ga、mlp 或 hybrid
  generate_ga 遗传算法搜索，支持随机种子和 anytime 输出
  generate_mlp 单次前向输出 K 组候选，失败时返回空列表由上层兜底
  repair 对 MLP 输出做定义域修复和数值稳定化
  refine 对单个候选做局部精修，可选 CMA-ES
  carve 生成地形改造候选
  dedupe 按弹道形状去重

威胁层

  build 输入信念状态，输出 ThreatMap
  discoverability 由最小复杂度、解条数、函数族和容差合成易发现度
  discovery_prob 技能后验乘易发现度，得到对手发现并打出的概率
  invalidate 地形变化后按区域失效缓存
  update_skill 用对手实际表现更新后验

决策层

  score 输入状态、候选、威胁图，输出 ScoreBreakdown
  one_ply 对前 K 名候选做一步安全评估
  select 输出 Recommendation，包含主动作和兜底动作
  explain 生成人类可读的推荐理由

输出层

  show 显示候选面板和覆盖层
  copy 把表达式写入剪贴板
  confirm 记录人类是否采纳
  optional_type 可选的自动输入，默认关闭

学习层

  encode_state 把状态转成固定维度向量，版本号写进模型卡（已实现 relative-32x32-v1）
  label_states 调 GA 给状态打 top-K 标签，输出 MLPSample（已实现 JSONL，exact 复核）
  train_mlp 行为克隆（已实现）；DAgger 待做
  predict_candidates MLP 前向、repair、参数反归一化（已实现 learning.mlp）；GA 兜底待做
  evaluate_candidates 全部候选送 exact 仿真，统计 top-1/top-K/友伤/延迟（已实现 learning.evaluate）
  predict_prior 给函数族和参数初值打分
  rank 给候选排序，供剪枝
  predict_value 给搜索叶子估计胜率
  update_opponent 更新对手模型，只做在线逐对手更新，不训练群体
  calibrate_confidence 校准感知置信度

强化学习模块

  build_league 组装联赛和留出组
  run_episode 跑一局自对弈，输出 Transition 序列
  compute_reward 按奖励配置计算过程奖励和终局奖励
  train_policy_value 模仿预热加 PPO 或 MCTS 自对弈
  evaluate_policy 固定评估局，与 D4 对照，输出分层胜率

学习层的数据来源和评估边界

  MLP 候选标签来自固定预算 GA 的前 K 个合法解，不来自人类标注。
  候选先验、排序器、价值网络的标签来自校准仿真器，不来自人类录像。
  强化学习数据来自仿真器自对弈，训练局和评估局严格分开。
  对局数据由多风格对手联赛产生，不和一个固定机器人反复对打。
  最终报告单列留出对手组，其中的打法类型在训练和调参中未出现。
  训练内对手胜率与留出对手胜率的差超过五个百分点，就删减学习组件。

评估层

  run_sim 按配置批量跑仿真对局
  run_sessions 汇总真实辅助会话
  run_e1 四档预算乘四份测试集，输出命中率和成本表
  run_e2 六档策略乘对手组，输出分层胜率
  run_e3 P0、P1、P2 感知消融和误差传播
  metrics 计算胜率、regret、感知误差、暴露、耗时
  report 输出表格和图

接口契约有四条硬规则。求解器不读对手模型，避免生成阶段被策略偏好污染。决策层不自己造表达式，避免绕过合法性检查。感知层不输出没有置信度的检测。评估层不改在线状态，避免测试污染。

2.6 技术栈

语言：Python 3.11。理由是迭代快，生态全，和感知、仿真、优化、学习都合得来。

包管理：uv 或 pip 加 pyproject.toml。

感知：opencv-python、numpy、Pillow、scipy。Windows 离屏截图用 pywin32。

数值：numpy、scipy。

优化：遗传算法自己实现，不依赖进化框架；cma 包只在可选精修里使用。

学习：torch 做 MLP 候选生成器、价值网络和策略网络，CPU 优先；lightgbm 可选，用于排序器。

交互：pynput 或 keyboard 做热键，pyperclip 做剪贴板，tkinter 或 PySide6 做面板。第一版优先用最简单能跑的方案。

数据：pydantic、pyyaml、orjson。

测试：pytest、ruff、mypy。

图表：matplotlib。

运行：Java 游戏本体加外部 Python 进程。本体是一个独立的 jar 进程，辅助器只读它的窗口，不注入、不修改。

性能：先 NumPy 向量化；热点仍然慢，再用 Numba 或 Rust 重写，且必须过一致性测试。

依赖版本以 requirements-perception.txt 为准。当前验证过的组合是 numpy 1.26.4、opencv-python 4.11.0.86、scipy 1.13.1、Pillow 10.4.0。不要把 numpy 升到 2.x，本机科学计算栈还不完全兼容。

2.7 配置文件

default.yaml：热键、回合预算、日志目录、剪贴板行为、是否自动输入、评分权重。

perception.yaml：窗口标题、白底阈值、黑障碍阈值、士兵饱和度阈值、尺寸过滤、置信度阈值、人工修正开关。

solver_fast.yaml：小种群、少代数、单目标和双目标，用于实时推荐。

solver_deep.yaml：大种群、多种子、多目标和地形候选，用于离线分析。

mlp_data.yaml：状态采样分布、GA 标注预算、top-K、输出分片、训练集和三个偏移集的种子范围。

rl_selfplay.yaml：联赛成员和采样权重、奖励项、折扣、局数、评估局配置、留出组。

eval_e1_e2_e3.yaml：E1 四档预算乘四份测试集、E2 六档策略乘对手组、E3 三档感知的矩阵、地图集、局数。

所有配置都要记录进日志，保证一次推荐能追溯到当时的参数和代码版本。

2.8 命令行入口

py -3 scripts/perception_probe.py --window Graphwar --shooter-index 0 --allies 1,2
  实时捕获、检测、打印状态、保存调试图。以下命令都在 botmain 目录里执行。

py -3 scripts/perception_probe.py --image shots/game.png --save-debug debug/probe --json debug/probe/state.json
  分析已有截图。

gwbot calibrate --corpus data/calibration
  跑校准语料库，输出差异报告和参数建议。

gwbot recommend --once
  截一次图，生成一次推荐，打印并复制表达式，不自动开火。

gwbot session --record
  记录一局辅助会话，包括推荐、人类动作和结果。

gwbot parity --corpus data/calibration
  对比预测和真实弹道、命中集合、地形变化。

gwbot gen-data --config configs/mlp_data.yaml --states 20000 --out data/mlp
  用 GA 给仿真状态打标签，输出 JSONL 分片，可断点续跑。

gwbot train-mlp --data data/mlp --out models/mlp_v1.pt
  训练 MLP 候选生成器，做行为克隆和 DAgger，输出模型卡。

gwbot eval-methods --ga-config configs/solver_deep.yaml --mlp models/mlp_v1.pt
  跑 E1，四档预算乘四份测试集，输出预算曲线和成本表。

gwbot eval --config configs/eval_e1_e2_e3.yaml
  跑 E1、E2、E3 的组合矩阵，默认在仿真器里跑。

gwbot gen-rl --config configs/rl_selfplay.yaml --episodes 100000 --out data/rl
  跑自对弈，输出转移分片和 manifest。

gwbot train-rl --data data/rl --out models/rl_v1.pt
  训练策略价值网络，训练局和评估局严格分开。

gwbot replay --file data/sessions/xxx.jsonl
  重放一次会话，打印候选、评分和选择理由。

gwbot train --model ranker --data data/solver_logs
  训练排序器或先验。

gwbot report --run runs/latest
  生成指标表和图。

2.9 热键、粘贴与人工确认

默认交互是三步。

第一步，按热键，截取当前画面并生成推荐。

第二步，面板显示前几名候选、预期命中、主要风险、感知置信度。低置信度检测用黄色标出。

第三步，人类选择一项，按复制热键，表达式进入剪贴板；人类切回游戏粘贴并确认发射。程序记录推荐和人类实际动作是否一致。

自动输入作为可选功能，必须显式开启，并且只在窗口标题匹配、前台窗口确认、人类按下组合键时才执行。默认关闭，发布说明里写清楚风险。

2.10 测试骨架

test_perception_synthetic：合成白底、黑障碍、彩色士兵，验证坐标区、数量、世界坐标和队伍标注。当前已有五个用例通过。

test_perception_real_sample：用 graphwar-aim 仓库里的真实游戏截图做回归，验证坐标区、四个士兵、障碍数量范围和队伍标注。参考目录不存在时自动跳过。当前通过。

test_perception_benchmark：真实截图基准集上的召回率、误检率、中心误差和置信度校准。

test_state_labels：队伍标注、不确定度、人工修正后的状态一致性。

test_parity：固定校准语料上的弹道、命中集合、爆炸、地形变化对比。

test_solver：固定地图上的命中率回归，防止优化器改动导致退化。

test_scoring：友伤、暴露、多杀、感知风险、超时惩罚的单元测试。

test_regression：固定对局集上的胜率门槛，模型或权重更新后必须通过。

持续集成至少跑 lint、单元测试、感知合成测试和求解器冒烟测试。完整感知基准和因子实验按周跑，不进每次提交。


三、项目流程图

3.1 系统总流程

【真实游戏窗口】
        ↓ 截图
【捕获层】PrintWindow 优先，桌面截图回退
        ↓
【感知层】坐标区、障碍、士兵、置信度
        ↓
【人工修正】增删检测、改队伍、拖位置
        ↓
【状态层】世界坐标、队伍标签、不确定度、信念状态
        ↓
【校准仿真器】弹道、碰撞、爆炸、地形、回合
        ↓
【求解层】候选生成与精修
        ↓
【威胁层】敌方易发现度、价值、暴露
        ↓
【决策层】评分、一步安全、推荐
        ↓
【输出层】面板、剪贴板、可选自动输入
        ↓
【人类确认】粘贴并发射
        ↓
【真实游戏】结算画面
        ↓
【会话日志】推荐、人类动作、结果
        ↓
【评估层】感知误差、命中率、胜率、regret

感知层和仿真层是全局最忙的两个组件，也是最早必须做对的两个组件。感知不对，后面全是错的；仿真不对，决策全是错的。

3.2 单回合在线流程

人类按下热键
  ↓
捕获当前窗口
  ↓
检查空白帧、重复帧和窗口尺寸
  ↓
检测坐标区
  ↓
检测障碍和士兵
  ↓
给每个检测打置信度
  ↓
置信度不足或数量异常
  是 → 弹出修正界面，人工增删或拖动
  否 → 直接进入下一步
  ↓
标注 self、ally、enemy
  ↓
把像素坐标转成世界坐标，附上不确定度
  ↓
根据不确定度膨胀士兵和障碍的碰撞半径
  ↓
构建威胁图：对每个敌人从简到繁求解他对我方每个士兵的最简单解，记下复杂度、解条数、函数族和容差
  ↓
生成候选：敌人子集乘函数族，代数种子，GA 搜索，必要时 MLP 出候选，地形候选
  ↓
粗评估：快速追踪，算命中集合、地形变化、友伤、暴露
  ↓
按动作类型分层，选前 K 名进入精评估
  ↓
精评估：完整仿真，重算敌方易发现度，做一步安全
  ↓
按行动评分排序，做合法性和剩余时间复核
  ↓
显示推荐：主动作、兜底动作、理由、风险、置信度
  ↓
人类选择并复制表达式
  ↓
人类在游戏中粘贴并发射
  ↓
观察结果，记录推荐是否被采纳
  ↓
下一回合重新截图，不沿用上一回合的旧状态

时间分配沿用 anytime 方案。

前百分之二十，生成单目标种子并粗评估，保证有一个能打中人的推荐。

中间百分之五十，精修单目标和双目标，加入地形改造候选。

最后百分之三十，对前 K 名做精确评估和一步安全。

时间到就显示当前最优。没有合法候选时，显示兜底表达式并标红，记录异常。

3.3 感知子流程

查找标题包含 Graphwar 的窗口
  ↓
找到 → 取客户区矩形，尝试 PrintWindow 离屏截图
找不到 → 报错并提示窗口标题
  ↓
截图成功且不是全黑
  是 → 使用这一帧
  否 → 退回桌面截图，并记录回退原因
  ↓
全黑或尺寸异常
  是 → 提示切换无边框窗口或检查遮挡，终止本次推荐
  否 → 继续
  ↓
灰度化，阈值分割近白区域
  ↓
形态学闭运算连接白底
  ↓
取最大且长宽比接近 50 比 30 的连通域作为坐标区
  ↓
在坐标区内做黑且低饱和掩码，开运算去掉细线和文字
  ↓
距离变换找峰值，恢复每个障碍圆的圆心和半径
  ↓
抑制嵌套圆和重复峰
  ↓
在坐标区内做高饱和高亮度掩码，开运算去掉弹道细线
  ↓
轮廓面积和宽高过滤，去掉名字牌
  ↓
贪心合并同一士兵的两半颜色
  ↓
像素坐标转世界坐标
  ↓
估计置信度：面积、圆度、边缘对比度、与上一帧的一致性
  ↓
输出 Scene 和调试图
  ↓
人工修正或直接进入状态层

3.4 校准子流程

准备一张固定地图或自定义房间
  ↓
截取发射前画面，人工确认状态
  ↓
输入一条已知表达式，记下当前射手位置
  ↓
本地仿真预测弹道、命中集合、爆炸、地形变化
  ↓
在真实游戏中发射
  ↓
截取发射后画面
  ↓
人工或半自动对比：
  真实弹道和预测弹道的最大横向偏差
  真实死亡和预测死亡
  爆炸位置和波及范围
  地形被削掉的区域
  ↓
差异在容差内
  是 → 样本入库，标记通过
  否 → 分析是坐标映射、起点、步长、碰撞顺序还是爆炸规则
  ↓
修正一个参数或规则
  ↓
重跑全部校准样本，防止改一处坏一处
  ↓
一致率达到门槛后冻结校准参数，写入模型卡

校准样本要覆盖：空地直线、单个障碍绕行、单个士兵穿透、贴地爆炸、爆炸波及多个士兵、队友在弹道附近、地形被削后打开新火线、边界终止。不要只用一张地图。

世界坐标系已由客户端源码和 jar 常量定案：画面上的黑色十字固定画在 770x450 平面的中心，是世界原点 (0,0)，截图坐标 (400,240)，不随射手移动。平面宽 770 像素代表 50 个世界单位，两个方向都是 15.4 像素/单位，换算为 px = 400 + 15.4*x、py = 240 - 15.4*y。感知不再依靠试射锚定原点，而是把检测结果对齐到这套固定映射。

函数语义也已定案，不再保留两套坐标假设。表达式 y=f(x) 里的 x 是世界 x，不是相对射手的距离；TEAM1 向右开火，TEAM2 在内部把世界 x 镜像成朝向坐标 x_facing = -x_world，y 不镜像。曲线从士兵圆边缘起步：先用切线迭代找到圆周上的起点，再以 offSet = y_edge - f(x_edge) 竖直平移，因此加性常数被完全抵消，f(x) 与 f(x)+c 画出同一条弹道。追踪时 x 在朝向坐标里单向增加，步长 0.01，单步距离平方超过 0.001 时减半。命中判定是与存活士兵中心的平面像素距离严格小于 7，可多杀、可误伤。撞地形或边界即停；每发都在最后有效采样点爆炸，只削半径 12 的地形，没有溅射伤害。这些规则已经写进 gwbot.sim，测试与 jar 常量一致，并已用真实试射复核：2026-10-27 从私人房间发射 0.005*(x-5)^2，世界 x 语义平均偏差 0.29 像素、起始角 -13.78 度对游戏显示的 -13.75 度；射手相对语义最好也有 1.94 像素、起始角 -2.60 度，与显示角矛盾。地形按客户端“非纯白像素即实体”的规则，仿真终点和坑心 (截图 144,63) 与游戏一致。

3.5 候选生成与决策子流程

输入信念状态和时间预算
  ↓
枚举目标子集：单目标优先，然后双目标，最后三目标
  ↓
为每个子集选择函数族：多项式、正弦、绝对值
  ↓
代数构造种子
  ↓
GA 搜索：选择、交叉、变异，按适应度迭代
  ↓
可选分支：MLP 直接输出 K 组候选，GA 兜底
  ↓
粗追踪筛选
  ↓
约束检查
  通过 → 精确评估
  不通过 → 修复
             修复成功 → 精确评估
             修复失败 → 回退单目标兜底
  ↓
候选去重与归档
  ↓
按五类动作检查覆盖度
  安全单杀
  高价值多杀
  保守低风险
  地形塑造
  高风险高回报
  ↓
覆盖度不足时回到候选生成，补上缺的那一类
  ↓
粗评分，分层选前 K
  ↓
完整仿真与地形变化
  ↓
敌方易发现度重算
  ↓
一步安全：对手最佳回应或期望回应
  ↓
行动评分排序
  ↓
合法性、时间、重复提交检查
  ↓
主动作加兜底动作
  ↓
生成推荐理由
  ↓
显示给人类

决策层不生成表达式，只比较候选。这样任何评分改动都可以用固定候选池复现，因子实验才能把决策能力和求解能力分开。

3.6 离线学习流程

感知日志、校准日志、仿真与联赛日志
  ↓
按对手打法类型、地图、模式分层
  ↓
特征提取
  ↓
标签生成
  感知标签来自人工修正
  校准标签来自真实试射
  MLP 候选标签来自固定预算 GA 的前 K 个合法解
  排序标签来自仿真精确得分
  价值标签来自仿真终局，对手来自联赛
  先验标签来自求解器最优参数
  对手技能标签只用于在线更新，不进入离线训练
  ↓
训练 MLP 候选生成器：行为克隆，然后两到三轮 DAgger
  ↓
训练候选先验、排序器、价值网络、置信度校准器
  ↓
离线评估：top-K 命中率、合法率、兜底率、排序一致性、价值误差、概率校准、感知误差
  ↓
分布内和三个偏移集分开报告
  ↓
接入在线：MLP 候选生成、GA 兜底、剪枝、叶子估值、威胁先验、低置信度提示
  ↓
回归测试
  固定对局集胜率不降
  感知基准集不退化
  留出对手组胜率相对训练内对手的差不超过五个百分点
  三项都过 → 上线
  任一项不过 → 回滚并分析，优先删学习组件而不是调参

强化学习有独立的第二条离线流程，在前面的方法对比和决策基线完成之后才启用。

自对弈：联赛对手采样 → 候选集 → 策略选择 → 仿真推进 → 奖励和终局
  ↓
写入 episode 分片，记录候选集、动作、奖励、对手编号、地图种子
  ↓
训练策略价值网络：模仿预热 → PPO 或 MCTS 自对弈
  ↓
固定评估局，与 D4 对照；训练局和评估局严格分开
  ↓
留出对手和留出地图上都达标才接入，否则保留 D4

人类对局不进入这个流程。它们数量少、缺少最优动作标签，只用于验收、感知校正和界面改进。对手模型也不在这里训练，它按对局在线更新。

3.7 故障降级

截图失败：提示检查窗口标题、遮挡、全屏模式；不生成推荐。

坐标区找不到：提示换回默认主题或重新标定；不生成推荐。

士兵数量为零：进入人工标注模式；人工点选后才能继续。

士兵数量异常或置信度低：黄色标记，要求人工确认；不自动采用。

仿真和真实结果偏差大：降低推荐置信度，提示重新校准；连续偏差则停用推荐。

求解超时：显示兜底单杀推荐，标注低置信度；记录超时原因。

人类未采纳：记录推荐和实际动作的差异，不自动纠正人类。


四、项目开发甘特图

4.1 图例

██ 主要开发
▓▓ 验证与调优
▒▒ 可选或缓冲
◆  里程碑或门禁

4.2 十二周甘特图

任务                      1  2  3  4  5  6  7  8  9 10 11 12
感知复用与标定            ██
仿真器与状态编码             ██
GA 求解与推荐面板               ██
MLP 数据与模型                     ██
E1 与方法闸门一                       ██ ◆
决策层 D4 与 D5a                         ██ ██
自对弈与 D5b                                   ██ ██ ◆
完整实验与消融                                        ██ ██
论文、发布与复现                                            ██

4.3 分项任务

感知与标定

A1 感知模块实窗验收              第 1 周
A2 十字原点与像素比例标定        第 1 周（已完成：固定世界原点，15.4 像素/单位）
A3 真实试射语料与回放集          第 1 到 2 周
A4 感知基准集与不确定度          第 2 周

仿真与状态

B1 表达式解析                    第 2 周
B2 弹道、碰撞、爆炸、地形        第 2 周
B3 射手相对状态编码              第 2 周
B4 一致性对比与参数冻结          第 2 周

GA 路线

C1 函数族与代数种子              第 3 周
C2 遗传算法与单目标              第 3 周
C3 多目标、地形候选与候选池      第 3 周
C4 推荐面板与复制粘贴            第 3 周

MLP 路线

D0 数据生成器与 JSONL 格式       第 4 周
D1 两万状态调试集与第一版数据集  第 4 周
D2 状态编码、网络结构与训练      第 4 周
D3 约束修复、仿真校验与 GA 兜底  第 4 周
D4 四份测试集与延迟评估          第 4 周

方法对比与决策基线

E0 对手联赛与留出组              第 5 周起，持续维护
E1 E1 实验骨架与四档预算         第 5 周
E2 D0 到 D3 决策基线             第 5 周
E3 方法闸门一                    第 5 周

决策层

F1 威胁图、暴露与地形价值        第 6 周
F2 一步安全与 D4                 第 6 周
F3 多目标评分与好友伤约束        第 7 周
F4 D5a MCTS 原型                 第 7 周
F5 感知安全边距                  第 7 周

强化学习与自对弈

G1 自对弈循环、奖励与数据分片    第 8 周
G2 策略价值网络与 PPO 或 MCTS    第 8 到 9 周
G3 联赛评估与方法闸门二          第 9 周

完整实验

H1 E1 全量，四档预算乘四份测试集 第 10 周
H2 E2 全量，六档策略乘对手组     第 10 到 11 周
H3 E3 感知消融 P0 P1 P2          第 11 周
H4 GA、MLP、决策层消融           第 11 周
H5 regret 分解与真实游戏抽检     第 11 周

发布

I1 README 与架构文档             第 12 周
I2 论文初稿与实验表              第 12 周
I3 演示视频与失败案例            第 12 周
I4 许可证、合规与干净环境复现    第 12 周

4.4 里程碑与门禁

M1，第一周末，看得见、标得准。真实窗口连续捕获十分钟不崩溃，探针能输出状态和调试图；十字原点和像素比例已有结论（固定在平面中心 (400,240)，15.4 像素/单位）；真实试射记录还在积累，第一发叠图已完成（世界 x 假设 0.29 像素，坑心与游戏一致），至少要有一百次才能关闭这一项。2026-11-01：红圈参考测得检测中心 dy=-4.76 px 并提供可选校正；感知基准工具链完成，但人工修正和 100 次试射仍未完成。

M2，第二周末，算得准。命中集合一致率不低于百分之九十九，死亡结算一致率不低于百分之九十八（只来自弹道直接穿过，爆炸无伤害），地形交并比不低于零点九五；状态编码能从感知和仿真双向构造；感知基准集召回率不低于百分之九十八，误检率不高于百分之二。2026-11-01：状态编码双向构造和感知基准度量已完成；300 张基准集/100 张人工修正未完成，所以基准召回/误检还没有正式数字。

M3，第三周末，打得中。GA 单目标命中率不低于百分之九十五，两秒预算下多杀率可测量，完整推荐不超过五秒，推荐面板可以复制粘贴。2026-11-01：合成基准 60 状态命中率 1.000、多杀率可测、完整推荐约 2–5 秒、浮窗和复制/粘贴可用；实机命中率验收仍未完成。

M4，第四周末，学得快。两万状态数据集生成成功；MLP 分布内 top-1 命中率不低于 GA 同预算的百分之九十，合法率不低于百分之九十九，推理中位数小于十毫秒；三份偏移集都有数字。2026-11-01：2200 状态调试集和 v1 完成；验证式推理在合成 val/test_id/两份 OOD 的 top-1 都是 1.000（上限），前向约 1 ms、完整验证路径 200–290 ms；2 万状态和 test_ood_perception 仍未完成。

M5，第五周末，比得清。E1 第一轮跑完，能画出 GA 和 MLP 的预算曲线和交点，MLP 的标注加训练成本表完整；D0 到 D3 可运行，对内置机器人四级胜率不低于百分之六十。方法结论不明确或 D3 相对 D1 提升不足三个百分点，都不进入第六周。后者要先查威胁模型是否区分敌人价值、候选池是否覆盖高价值动作、暴露是否真的进入评分。2026-11-01：正式 hard E1（3 split × 4 预算 × 10 状态）和 D0–D4 选择基线已完成；命中率被可解上限锁死，折线提升多杀；D3−D1 的 threat_ratio = +0.025，低于 +0.030，按闸门暂停深度决策。对手联赛/回合胜率和标注成本表仍未完成，所以第五周末闸门尚未正式关闭。

M6，第七周末，选得好。D4 一步安全可用，D5a 原型可运行；对内置机器人八级胜率不低于百分之五十；暴露增量相对 D3 下降；真实对局中不出现自毁掩体的推荐。

M7，第九周末，学得深。D5b 在留出对手和留出地图上相对 D4 提升至少三个百分点；训练局和评估局严格分开；奖励配置和数据集版本可追溯。达不到就砍掉强化学习主线，把时间转给 E1 扩展实验，不无限期调参。

M8，第十一周末，说得清。E1、E2、E3 全部跑完；消融表和 regret 分解完整；P2 相对 P0 差距不超过五个百分点；每个结论都有留出组数字和置信区间。

M9，第十二周末，可发布。新环境按文档能跑，数据集、模型和评估脚本可复现，合规说明完整，README 数字与实验记录一致。

4.5 关键路径

A1 → A2 → B1 → B4 → C2 → E1 → M5 → F2 → G3 → H1 → I1 → M9

关键路径上有四个高风险点。

第一是 A2 标定。感知模块虽然现成，但坐标映射和函数语义是本项目自己的问题。十字原点、像素比例和函数语义已经由源码、jar 常量和测试定下来，但还需要真实试射叠图复核；感知检测误差也要用基准集量化，不能假设检测对了坐标就对了。

第二是 B4 一致性。仿真不对，GA 的适应度和 MLP 的标签会一起错，E1 比的可能只是同一个仿真误差。宁可少做一个函数族，也要先修到门槛。

第三是 M5 方法闸门。它决定后面用哪条路线接决策层，也决定 E1 的数据量是否要扩。必须在第五周做，不能拖到第十二周。

第四是 M7 强化学习闸门。如果 D5b 在留出组上没有三个百分点，就必须砍掉主线，不能靠调评估集把它救回来。

4.6 并行安排

A3 真实试射和 B1 表达式解析可以在第二周并行，前者采样本，后者写解析器。

D0 数据生成器和 D2 网络结构可以在第四周并行，前者负责格式和批量生成，后者负责编码和训练；两边用同一份小型样例对齐字段。

E1 方法对比和 E2 决策基线都在第五周，可以由两条工作线并行，但共用同一套仿真器和联赛。

F1 威胁图和 F2 一步安全都在第六周，前者算威胁，后者算对手回应，接口要先约定好。

G1 自对弈循环和 G2 策略网络在第八到九周并行；G3 评估必须等两者都冻结后再跑。

H1 到 H5 可以按实验类型拆成多条线，但所有数字必须来自同一版代码和同一版数据集。

4.7 缓冲与风险

G3 强化学习主线、H4 的部分消融是天然缓冲。进度落后时先砍这两项，不砍感知标定、仿真一致性、E1 方法对比和决策基线。

每个阶段末留半天到一天做验收和文档，不安排新功能。

第十二周不引入新功能，只做修复、文档和发布检查。

如果感知验收延期超过三天，削减自动队伍识别和自动行动检测，保留人工修正，不降低召回率门槛。

如果标定或校准延期超过三天，削减函数族和地形候选范围，不降低一致率门槛。

如果方法闸门一未通过，先修标签质量、状态编码和测试集划分，再决定是否扩数据量。如果决策基线未通过，先修威胁模型和候选覆盖度，再决定是否上深度决策。


五、第一周任务拆解

第一天，真实窗口。

启动真实游戏客户端，切到无边框或窗口模式。枚举窗口，找到标题恰好是 Graphwar 的窗口，打印标题、类名、客户区矩形和 DPI 缩放。分别测试 PrintWindow 离屏截图和桌面截图，保存原图，确认不是全黑、不是旧帧、不是缩放的错误区域。记录截图坐标和物理屏幕坐标的换算关系。

第二天，感知模块验收。

直接跑现有的 graphwar-aim 检测流程，输出坐标区矩形、士兵列表、障碍列表和世界坐标。写调试图，画坐标区、障碍圆、士兵圆和编号。用至少十张真实截图和至少一局四人实战测试，记录每张的检测数量、明显漏检和误检。不重写检测算法。

第三天，坐标标定。

已完成。黑色十字固定在世界原点，即 770x450 平面的中心，截图坐标 (400,240)，不随射手移动；比例是 15.4 像素/单位；世界坐标到截图像素是 px = 400 + 15.4*x、py = 240 - 15.4*y。函数语义也已由源码和 jar 常量确认并写进 gwbot.sim：表达式 x 是世界 x，TEAM2 镜像成朝向坐标，曲线从士兵边缘起步，加性常数被 offSet 抵消，命中是 7 像素内的直接穿过，撞地只削地形。结论已写进 CalibrationParams。剩下的工作是用真实试射做端到端叠图复核，并把感知输出对齐到这套固定映射。

第四天，人工修正与记录。

给探针加命令行参数：shooter-index、allies、shooter-xy。实现最小修正界面或至少一个 JSON 修正文件，允许增删士兵、增删障碍、拖动位置、改队伍。把截图、原始检测、人工修正、最终状态和配置快照存成会话记录。连续捕获十分钟，检查内存、耗时、重复帧和崩溃。

第五天，冻结与验收。

冻结感知状态字段和调试图格式，把当前状态记为 v0.2，作为标定前基线。输出第一份感知与标定报告：截图数量、坐标区成功率、士兵召回率、误检率、中心误差、十字判定结论、像素比例、平均耗时、已知限制。准备第二周的基准集和试射清单。

第一周不做求解，不做决策，不做学习。只把真实窗口、检测、修正和记录做扎实。

第一周开始时的可用命令，在 botmain 目录执行：

py -3 -m pip install -r requirements-perception.txt
py -3 -m pytest -q
py -3 scripts/perception_probe.py --window Graphwar --save-debug debug/probe

预期结果：合成感知测试和真实样本回归全部通过；探针在真实本体窗口上打印坐标区、每个士兵的世界坐标和像素坐标、障碍列表，并生成覆盖图和掩码图。


六、交付物清单

代码：可安装的 gwbot 包，放在 botmain 下，包含感知、状态、仿真、求解、威胁、决策、输出、学习、评估、命令行十个模块。

测试：感知合成测试、感知基准测试、状态标注测试、校准一致性测试、求解器回归、评分单元测试、端到端回归。

数据：真实截图回放集、感知基准集、校准语料库、辅助会话日志、仿真日志、基准地图集。

报告：感知误差表、校准一致性表、求解器基准表、消融表、S 乘 D 因子实验表、P0 P1 P2 感知消融表、regret 分解图、失败案例集。

模型：候选先验、排序器、价值网络、对手模型、置信度校准器，每个附模型卡。

文档：README、架构说明、感知说明、校准说明、评估说明、复现步骤、许可证与合规声明。

演示：同一求解器下 D1 与 D4 的并排对局视频，P0 P1 P2 的感知对比，感知调试图叠加推荐的截图，一张能一眼看懂决策增益的胜率表。


七、依赖与运行环境

Python 3.10 以上，当前验证环境是 Python 3.12，走 py -3 启动。

游戏本体：Java 8 以上，当前验证环境用 java -jar graphwar.jar 启动 game 目录里的客户端。

必装：numpy 1.26.4、opencv-python 4.11.0.86、scipy 1.13.1、Pillow 10.4.0。

Windows 推荐：pywin32 306 以上，用于 PrintWindow 离屏截图；没有它时自动退回桌面截图。

测试：pytest 7 以上。

启动本体，在项目根目录执行：

bash game/run.sh
或进入 game 目录执行 java -jar graphwar.jar

进入对战：主菜单点 Create Game，填房间名，点 Create；在大厅点 Add Computer Player 添加电脑对手，再点开始。只能使用自己创建的房间、离线模式或内置电脑，不要使用 Join Global 和公开服务器。

安装与冒烟测试命令，在 botmain 目录执行：

py -3 -m pip install -r requirements-perception.txt
py -3 -m pytest -q
py -3 scripts/perception_probe.py --window Graphwar --save-debug debug/probe

如果出现 numpy 2.x 导致的 scipy 或 OpenCV 兼容问题，回退到上面列出的版本组合，不要继续升级。

注意，本机默认的 python 是 Python 2.7，所有命令都要用 py -3，不要用 python。
