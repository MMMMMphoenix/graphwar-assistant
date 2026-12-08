# 术语速查

> 状态：canonical · 负责人：technical_writer · 最近复核：2026-12-07
> 维护契约：kb/CONTRACT.md

## 一、游戏与几何
- **本体**：`game/graphwar.jar` 是真正的 Java 客户端，项目唯一真值；大小 607525 字节，SHA-256 为 b44c5f9bc0a6885f6ff8eb7f315fe3913fa9e3482f3fb5ee9a4f2471c70a5111，只保存在本地。（来源：`game/README.txt` 文件与来源；`HANDOVER.md` 第六节）
- **坐标区**：画面里白底黑框的绘图矩形，所有像素到世界坐标的换算都依赖它；感知以实际检测矩形为准。（来源：`HANDOVER.md` 第十一节；`botmain/src/gwbot/perception/README.txt` 已知限制第八条）
- **十字**：绘图区里固定的黑色横竖线，就是世界原点，截图坐标 (400,240)，不随射手移动。（来源：`HANDOVER.md` 第十一节；`game/README.txt` 坐标几何）
- **平面与比例**：绘图平面 770×450 像素代表 50 世界单位宽，两方向都是 15.4 像素/单位，世界 y 可见范围约 ±14.61。（来源：`game/README.txt` 坐标几何）
- **世界坐标**：px = 400 + 15.4·x_world，py = 240 − 15.4·y_world；反解 x_world = (px−400)/15.4、y_world = (240−py)/15.4。（来源：`game/README.txt` 坐标几何）
- **世界 x**：表达式 y=f(x) 里的 x 是世界 x，不是相对射手的距离；2026-10-27 用 0.005*(x−5)^2 真实试射复核，预测平均偏差 0.29 像素。（来源：`HANDOVER.md` 第五、六节；`README.md` 游戏本体）
- **朝向坐标**：TEAM1 直接使用世界 x，TEAM2 使用镜像后的朝向坐标；弹道追踪与 MLP 编码都在朝向坐标里进行，dy 向上为正。（来源：`HANDOVER.md` 第十一节；`botmain/src/gwbot/learning/README.txt` 输入编码）
- **TEAM2 镜像**：x_facing = −x_world，y 不镜像；同一局面在 TEAM1 与 TEAM2 的编码相同。（来源：`botmain/src/gwbot/sim/README.txt` 坐标系与规则；`HANDOVER.md` 第十一节）
- **相对参数化**：求解器内部用 F(t)、F(0)=0 搜索曲线，只是拟合手段；输入游戏的文本必须写成 F(x − x_shooter_facing)。（来源：`HANDOVER.md` 第六、十一节；`botmain/src/gwbot/solver/README.txt` 已经定下的实现口径）
- **边缘起点**：曲线从士兵圆边缘起步而不是中心，半径 7/15.4≈0.4545 世界单位；先用切线角不动点迭代找边缘点（容差 π/360、最多 100 轮）。（来源：`botmain/src/gwbot/sim/README.txt` 坐标系与规则）
- **加性常数抵消**：游戏用竖直平移 offSet=y_edge−f(x_edge) 让曲线穿过边缘点，所以 f(x) 与 f(x)+5 画出同一条弹道。（来源：`botmain/src/gwbot/sim/README.txt` 坐标系与规则；`game/README.txt` 函数语义）
- **7 像素命中**：采样点与除当前射手外存活士兵中心的平面像素距离严格小于 7 即命中；不终止弹道，可多杀也可误伤。（来源：`botmain/src/gwbot/sim/README.txt` 坐标系与规则）
- **爆炸坑**：每发在弹道最后有效采样点爆炸，清掉半径 12 像素的圆形地形；只改地形、无溅射伤害，飞出边界也留坑。（来源：`botmain/src/gwbot/sim/README.txt` 坐标系与规则、已知近似）
- **地形位图**：客户端规则是越界或地形位图中任何非纯白像素即碰撞，抗锯齿边缘也算实体。（来源：`HANDOVER.md` 第五节；`botmain/src/gwbot/sim/README.txt` 已知近似）
- **坑掩码**：爆炸后地形只能用 450×770 位图表达；apply_crater 返回新掩码，后续 simulate 要传 mask=post_mask，不能改 ShotObstacle 的圆参数。（来源：`botmain/src/gwbot/sim/README.txt` 坐标系与规则；`botmain/src/gwbot/solver/README.txt` 已知的坑）
- **场景推进**：sim/engine.py 的 advance 在开火后把弹坑刻进 terrain_mask 并移除被击中士兵；实机多回合累计尚未验证（未验证）。（来源：`README.md` 当前状态；`HANDOVER.md` 第三十四节）
- **正常函数模式**：当前只实现 y=f(x) 的正常函数模式；微分方程模式尚未实现。（来源：`botmain/README.txt` 第一阶段任务清单第六步；`botmain/src/gwbot/sim/README.txt` 这是什么）

## 二、感知与操作
- **射手中心偏差**：检测中心在 y 方向系统性偏下；6 张真实帧测得 dx=−0.06、dy=−4.76 像素，|bias| 中位数 4.94、p95 4.97 像素。（来源：`botmain/src/gwbot/perception/README.txt` 中心偏差与校正；`HANDOVER.md` 第二十九节）
- **MEASURED_CENTRE_BIAS_PX**：state.py 常量 (0.0,−4.76)；centre_offset_px 默认 (0,0)，偏移同时作用于像素和世界坐标。（来源：`botmain/src/gwbot/perception/README.txt` 中心偏差与校正）
- **红圈**：游戏画在当前射手脚下的浅红圈，作为局部真值用于定位射手和整帧校正；本身有 1–2 像素绘制/抗锯齿误差。（来源：`HANDOVER.md` 第二十九节；`botmain/README.txt` 常用命令）
- **名字牌颜色分组**：名字牌 1 像素彩色边框的颜色是客户端随机分配给玩家的 Player.color，同一玩家的 1–4 个士兵共享颜色；同色判定用 BGR 欧氏距离、阈值 30。（来源：`botmain/src/gwbot/perception/README.txt` 名字牌颜色分组）
- **左到右 idx**：士兵编号统一按截图 x 从左到右从 0 递增，同一列再按 y 排；检测器原始轮廓顺序没有视觉含义。（来源：`botmain/src/gwbot/perception/README.txt` 队伍标注；`HANDOVER.md` 第三十四节）
- **uncertainty**：感知状态自带不确定度，目前按一个像素折算，实际误差未标定，决策层应把它当安全边距。（来源：`botmain/src/gwbot/perception/README.txt` 已知限制第四条）
- **PrintWindow/screengrab**：捕获来源 source 为 printwindow 或 screengrab；PrintWindow 在 Chromium 窗口可能全黑并退回桌面截图。（来源：`botmain/src/gwbot/perception/README.txt` 已知限制第六条）
- **感知基准模板**：template 生成的 labels JSON 默认 verified=false，人工改完坐标并改成 true 后才计入召回/误检/中心误差；检测和自己比一定是 1.000。（来源：`HANDOVER.md` 第八节；`botmain/README.txt` 第五步）
- **浮窗**：overlay.py 的只读置顶面板，贴游戏窗口右侧，每约 0.9 秒抓一帧，检测红圈与“公式框白色 + Fire 黄色”；显示候选、支持复制/粘贴，从不按 Fire。（来源：`botmain/README.txt` 实机只读浮窗；`README.md` 快速开始）
- **深度模式**：浮窗可开 100 种群、50 代、12000 评估、5 秒预算的 GA 搜索。（来源：`README.md` 快速开始；`botmain/src/gwbot/solver/README.txt` 用法）

## 三、仿真与求解
- **ShotContext**：仿真上下文，含 shooter_px、origin_px（必填，调用方传世界原点，通常是 (400,240)）、facing、targets、obstacles；targets 要包含除当前射手外的所有存活士兵，友军设 friendly=True。（来源：`botmain/src/gwbot/sim/README.txt` API）
- **GameEvaluator / ToyEvaluator**：GameEvaluator 是接真实校准弹道的适应度；ToyEvaluator 只用于开发和单测，不能拿它的分数选真实射击。（来源：`botmain/src/gwbot/solver/README.txt` 搜索循环和适应度、已知的坑）
- **fast / exact**：exact=False 向量化算整条基础网格，快，是 GA 内循环默认；exact=True 逐点重放减半、命中顺序和终止，慢约一个数量级，用于最终候选和校准。（来源：`botmain/src/gwbot/sim/README.txt` fast 与 exact）
- **候选池**：按 Genome.key() 和 0–55 世界单位前向网格上的形状距离去重；shape_tolerance 默认 1.0 世界单位。（来源：`botmain/src/gwbot/solver/README.txt` 已经定下的实现口径；`HANDOVER.md` 第十三节）
- **目标子集**：枚举单/双/三目标，只保留射击方向前方、dx>0.5 的目标；按单目标优先裁剪，预算按子集大小分配。（来源：`botmain/src/gwbot/solver/README.txt` 已经定下的实现口径；`HANDOVER.md` 第十三节）
- **solve_shots**：对外唯一入口，串起子集枚举→逐子集聚焦 GA→候选池→exact 复核→硬约束过滤；返回候选必须全过硬约束，否则整体返回空集。（来源：`botmain/src/gwbot/solver/README.txt` 这是什么、已经定下的实现口径）
- **硬约束/legality**：客户端词法解析器加输出硬约束（240 字符、可解析、射击区间处处有限、20000 步上限、队友命中）；客户端对未知字符静默忽略，我们的 legality 更严格会直接拒绝。（来源：`botmain/src/gwbot/solver/README.txt` 已知的坑；`HANDOVER.md` 第十三节）
- **目标点精修**：refine.target_repairs 不重跑 GA，按最近的 1–2 个未命中敌人重新拟合参数，让曲线精确穿过目标；coordinate_refine 只接受评分严格变好的坐标变化。（来源：`botmain/src/gwbot/solver/README.txt` 目标点精修）
- **ripple**：复合族 F(t)=c1·t+c2·t²+a·sin(w·t+phi)，表达“大趋势+小高频震荡”；边界 c1 ±8、c2 ±0.5、a 0–6、w 0.5–8、phi ±2π，复杂度 6。（来源：`botmain/src/gwbot/solver/README.txt` 复合族 ripple）
- **PATH 折线候选**：path.py 在前向/纵向 0.5 世界单位网格做 DP，障碍按感知圆或 terrain_mask 处理，RDP 简化后编码成 abs() 公式，是确定性 Family.PATH 候选。（来源：`botmain/src/gwbot/solver/README.txt` 2026-11-01 更新）
- **LEGACY_FAMILIES**：MLP 只输出 poly/sin/abs/exp 四族；任何给 MLP 造标签的脚本必须传 families=LEGACY_FAMILIES 或过滤非 legacy 候选，否则 tensors 报 unknown family。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/learning/README.txt` K 头 MLP）
- **地形改造候选**：solve_terrain_shots 是独立通道，曲线停在指定地形圆上，value 是通道开闭的几何代理而不是击杀分；必须与击杀候选分开展示。（来源：`botmain/src/gwbot/solver/README.txt` 地形改造候选；`HANDOVER.md` 第三十四节）
- **多杀兜底**：MLP 在 0 命中或只有 1 杀且仍有多个敌人时触发 solve_shots 兜底；fallback_on_single=False 恢复旧的仅全灭行为。（来源：`botmain/src/gwbot/learning/README.txt` 验证式推理的实测；`HANDOVER.md` 第三十三节）
- **验证式推理**：MLP 提案→目标点吸附（target_repairs）→坐标精修→exact 重放→按命中数排序；与“按网络置信度排序”的旧口径不同，不能混用。（来源：`botmain/src/gwbot/learning/README.txt` 验证式推理；`HANDOVER.md` 第二十五节）

## 四、MLP 与数据
- **GA**：遗传算法，方法一；基因是函数族加参数，按适应度选择、交叉、变异，历代评估个体都进存档，最终 top-K 从存档取。（来源：`HANDOVER.md` 第十一节；`botmain/src/gwbot/solver/README.txt` 已经定下的实现口径）
- **MLP**：多层感知机，方法二；输入是结构化状态（relative-32x32-v1，1082 维），输出 K 组函数族加参数候选，不是端到端图像模型。（来源：`HANDOVER.md` 第十一节；`botmain/src/gwbot/learning/README.txt` 输入编码）
- **K 头 MLP**：两层 ReLU 隐藏层（mlp.py 默认 256，v1 用 512），输出 K 个头；每个头给四族 softmax 和五个归一化参数，K 默认 5 与 top-K 标签对齐。（来源：`botmain/src/gwbot/learning/README.txt` K 头 MLP）
- **relative-32x32-v1**：输入编码版本，共 1082 维：目标 8×6=48 维、地形栅格 32×32=1024 维、全局 10 维；推理必须用与训练相同的归一化常数。（来源：`botmain/src/gwbot/learning/README.txt` 输入编码）
- **行为克隆**：用 GA 的解当标签训练 MLP；每条标签写入前用 exact 仿真重放，命中集合不一致的丢弃并计入 mismatch。（来源：`HANDOVER.md` 第十一节；`botmain/src/gwbot/learning/README.txt` JSONL 记录格式）
- **top-K 标签**：每个状态保留最多 K 个合法击杀解，按 (−kill_count, complexity, 文本长度, 文本) 排序后取前 K，用来处理多解。（来源：`botmain/src/gwbot/learning/README.txt` JSONL 记录格式；`HANDOVER.md` 第十一节）
- **WTA 损失**：K 个头里选“家族交叉熵+参数 Huber+曲线 Huber”最小的头；家族错的头只付分类损失。（来源：`botmain/src/gwbot/learning/README.txt` K 头 MLP）
- **曲线辅助损失**：在 18 个前向距离上比较候选与标签曲线，Huber delta 0.5 世界单位；v4 curve_weight=0.1 是负结果，默认关闭。（来源：`botmain/src/gwbot/learning/README.txt` 曲线级辅助损失）
- **DAgger**：先用当前 MLP 跑出状态，再让 GA 给这些状态补标签；两版都未提升 hard 命中率，不替换 v1。（来源：`HANDOVER.md` 第十一、三十四节；`botmain/src/gwbot/learning/README.txt` DAgger）
- **分布内与分布外**：分布内共享地图生成器并分 train/val/test_id；分布外按地图密度、队伍规模、感知噪声三个方向分开报告，test_ood_perception 尚无数据。（来源：`HANDOVER.md` 第十一节；`botmain/src/gwbot/learning/README.txt` 已知边界）
- **合成基准**：60 个状态（id/ood_density/ood_teams 各 20）、2 秒预算，GA 命中率 1.000、多杀率 0.583、友伤 0、合法率 1.000、p95 1811 ms；这是每个状态保证清空通道时的上限。（来源：`botmain/src/gwbot/solver/README.txt` 验收现状）
- **真实保存帧回归**：6 张有红圈的帧、默认 solo、1000 ms：GA/GA+折线 6/6、MLP 4/6、MLP+GA 兜底 6/6；样本只有 6 帧，不能当实机命中率。（来源：`botmain/src/gwbot/learning/README.txt` 真实保存帧）

## 五、决策与威胁
- **威胁**：威胁(i,u)=发现概率(i,u)×目标价值(u)×回合紧迫度(i)；不是“有没有解”。（来源：`HANDOVER.md` 第六、十一节）
- **发现概率**：发现概率(i,u)=技能后验(i)×易发现度(i,u)。（来源：`HANDOVER.md` 第六、十一节）
- **易发现度**：由击杀最简解的复杂度、解集体量、解对扰动的容差三样合成，取值 0 到 1。（来源：`HANDOVER.md` 第六、十一节）
- **暴露**：我方动作前后敌方对我方士兵发现概率的增量。（来源：`HANDOVER.md` 第十一节；`botmain/src/gwbot/decision/README.txt` 用途）
- **skill_prior 与 urgency**：D2/D3 威胁模型里的技能先验与回合紧迫度，当前都取 1，尚未校准。（来源：`botmain/src/gwbot/decision/README.txt` 边界）
- **对手联赛**：自建的一组多风格对手策略，用来代替不存在的人类对局分布。（来源：`HANDOVER.md` 第六、十一节）
- **留出对手组**：训练和调参中没出现过的打法类型，只用于最终评估，用来量度过拟合。（来源：`HANDOVER.md` 第十一节）
- **一步安全（D4）**：D3 再减 risk_weight×反击风险；风险=对我方这一发 advance 后，每个剩余敌人用 150 ms 预算求解器探测最佳击杀数×该敌人价值之和。（来源：`botmain/src/gwbot/decision/README.txt` 用途）
- **D0–D5**：决策策略六档：D0 随机、D1 最近目标、D2 最高威胁、D3 威胁+暴露、D4 一步安全、D5 全局决策。（来源：`HANDOVER.md` 第十一节；`botmain/src/gwbot/decision/README.txt` 用途）
- **threat_ratio 与决策闸门**：加权+多样候选池后 D1 threat_ratio 0.975、D2/D3/D4 1.000，D3−D1=+0.025，低于企划 +0.030 闸门，按规则不进入深度决策。（来源：`botmain/src/gwbot/decision/README.txt` 实测；`HANDOVER.md` 第八、三十二节）
- **三种 regret**：方法 regret（没找到解）、感知 regret（看错了）、选择 regret（选错了）。（来源：`HANDOVER.md` 第十一节）
- **胜率闸门**：用最终胜率而不是选择指标评估决策；对手联赛和回合推进未实现，尚未建立。（来源：`botmain/src/gwbot/decision/README.txt` 边界；`HANDOVER.md` 第三十四节）

## 六、实验与评估
- **E1/E2/E3**：E1 比较 GA 与 MLP，E2 比较 D0–D5 六档决策，E3 比较 P0/P1/P2 三档感知；三组共用同一套仿真器、地图集和对手联赛，但数据集和种子分开。（来源：`README.md` 这个项目要回答的问题；`HANDOVER.md` 第十一节）
- **P0/P1/P2**：感知三档：P0 人工理想状态、P1 自动感知加人工修正、P2 纯自动感知。（来源：`HANDOVER.md` 第十一节）
- **hard split**：去掉“至少一条清空通道”保证的合成 split，障碍更多更密，state_id 带 -hard- 后缀。（来源：`HANDOVER.md` 第二十六节；`README.md` 当前数字）
- **可解上限**：formal hard E1 的命中率被可解上限锁死：id 0.70、ood_density 0.30、ood_teams 0.90；预算主要换击杀数与延迟，换不来命中率。（来源：`HANDOVER.md` 第三十三节；`README.md` 当前数字）
- **预算口径**：E1 必须同时报告固定单发预算和固定总成本两种口径，MLP 的总成本要把 GA 标注成本算进去。（来源：`HANDOVER.md` 第六节）
- **消融**：候选先验、排序剪枝、价值估计、对手建模、感知置信度校准等辅助组件都要能和去掉它的版本做消融。（来源：`HANDOVER.md` 第六节）
- **实机命中率**：验收要求 100–200 次真实试射和完整对局，当前只有个位数发射（未验证）。（来源：`README.md` 未完成项；`HANDOVER.md` 第三十四节）
- **188 项测试**：截至 2026-11-01 的文档口径是全套 188 项通过；改动代码后以实际 pytest 结果为准。（来源：`README.md` 当前数字；`HANDOVER.md` 第三十四节）

## 证据
- `HANDOVER.md` 第五、六、八、九、十一、十三、二十五、二十六、二十九、三十二、三十三、三十四节
- `README.md` 全文
- `game/README.txt`
- `botmain/README.txt`
- `botmain/src/gwbot/perception/README.txt`
- `botmain/src/gwbot/sim/README.txt`
- `botmain/src/gwbot/solver/README.txt`
- `botmain/src/gwbot/learning/README.txt`
- `botmain/src/gwbot/decision/README.txt`
