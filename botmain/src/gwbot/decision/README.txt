DECISION：D0–D4 选择基线

用途

所有策略共用同一个 solve_shots 候选池，只决定“选哪一个”。这不是射击生成，也不是完整对局 AI。

D0 随机：候选池均匀随机，固定 seed 可复现。
D1 最近：最近被击杀敌人的距离优先。
D2 威胁：最大化击杀目标的威胁值；当前 skill_prior=1、urgency=1，目标权重当价值。
D3 威胁+暴露：D2 减去 exposure_penalty × 暴露。
D4 一步安全：D3 再减去 risk_weight × 反击风险。风险 = 对我方这一发 advance 后，每个剩余敌人用 response_budget_s（默认 150 ms）求解器探测最佳击杀数 × 该敌人价值的总和。它假设敌人朝我方质心开火，是保守上界，不建模对手风格。

入口

    from gwbot.decision import DecisionConfig, build_entries, select
    entries = build_entries(context, solution.candidates, config, need_response_risk=True)
    chosen = select("d3", entries, config=config)

build_entries 默认按 evaluation.hit_set 去重，保留评分最高的候选；需要多样性时用 scripts/decision_baseline.py --pool-runs N 合并多次求解并配合 --weight-pattern。
open_lanes_after(context, candidate) 用 sim.engine.advance + solver.terrain_shot.LaneBaseline 统计剩余敌人到仍存活我方士兵的开放通道；异常返回 0，保证选择层不崩。
enemy_response_risk(context, candidate, config) 做 D4 的反击探测。

实测（2026-11-01）

20 个 id 状态、1000 ms、top-8：D1 1.60 击杀 / 暴露 0.50；D3 保持 1.60 击杀、暴露 0.30。加权 1/2/3 并 3 次求解合并候选后的 hard 20 状态、1200 ms、每次 top-4：D1 threat_ratio 0.975、D2/D3/D4 1.000，D3−D1 = +0.025，低于企划 +0.030 闸门；D4 没有在这些状态上超过 D2，因为高威胁候选同时降低了暴露和反击风险。

边界

- 威胁模型尚未校准：skill_prior、urgency、发现概率、易发现度都还是占位值。
- D3/D4 的收益依赖候选池里存在真正的取舍；合成状态大多只有一个去重后的命中集合。
- 这些是选择指标，不是对局胜率。对手联赛、回合推进和胜率闸门尚未实现。
- 按企划第五周闸门，D3−D1 未过 0.03，暂停深度决策；不要直接上 D5a/D5b。
