# 已知的坑 / 排错清单

> 状态：canonical · 负责人：technical_writer · 最近复核：2026-12-07
> 维护契约：kb/CONTRACT.md

## 一、环境与输入
- **Python 版本**：本机默认 python 是 Python 2.7，所有命令都要用 py -3；感知依赖要求 Python 3.10 以上，另需 numpy、opencv-python、scipy、Pillow，Windows 建议 pywin32。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/perception/README.txt` 安装）
- **中文输入法**：逐键输入会被输入法吞字母（尤其 x），公式一律用 tools/game_window.py paste（先放剪贴板再全选粘贴，不经过输入法）；type 只适合纯英文短词。（来源：`HANDOVER.md` 第八节；`README.md` 快速开始）
- **PostMessage 被忽略**：这个 Java 版本忽略 PostMessage 投递的鼠标消息，必须用真实光标点击；postclick 只保留作诊断，不要用来摆局。（来源：`HANDOVER.md` 第四、五节；`README.md` 快速开始）
- **click 坐标是逻辑像素**：click 用截图坐标，也就是 AWT 逻辑客户区像素；本机系统缩放 1.5，物理屏幕位置 = 客户区原点 + 逻辑坐标×1.5。（来源：`README.md` 快速开始；`HANDOVER.md` 第五节）
- **DPI 感知**：外部工具截图/量窗口前必须先 SetProcessDpiAwareness(2)，否则 GetWindowRect/PrintWindow 返回 96 DPI 虚拟化尺寸（如 720x700 变 480x466），会误判浮窗被裁切；浮窗启动日志打印 screen/dpi/tk_scaling/geometry。（来源：`HANDOVER.md` 第八节）
- **截图延迟**：投递点击或输入后必须等一会儿再截图，否则截到旧帧、误以为操作失败；等待时长在源文档里有 0.5 秒和 1 秒两种写法，见第八节。（来源：`HANDOVER.md` 第四、五节）
- **Fire 第一次点击可能只聚焦**：实机观察到第一次 Fire 点击只让窗口获得焦点，第二次才发射；测试时别把第一次没反应当失败。（来源：`botmain/src/gwbot/learning/README.txt` 第二次实机）
- **数据与隐私**：截图和会话日志可能含玩家名字，默认不提交，提交示例图前脱敏；数据集、模型、debug 输出都不进版本库（.gitignore 覆盖 game/graphwar.jar、references/oss/*/、botmain/data、botmain/debug、botmain/models）。（来源：`README.md` 数据与隐私；`HANDOVER.md` 第九节）

## 二、游戏对局与本体
- **一局只打一回合**：本机客户端常在第一回合后结束，聊天栏出现 Game start cancelled；原因是名单里所有玩家都在 Team 1、Team 2 空着。大厅每行右侧箭头是换边按钮（PlayerBoard.switchSide），把至少一个电脑玩家换到 Team 2 才能打多回合，同一房间也可以立即再开一局。（来源：`HANDOVER.md` 第八节；`game/README.txt` 对局生命周期）
- **校准按一局一发**：上面的一回合限制下，采集试射数据要按一局一发安排。（来源：`game/README.txt` 对局生命周期；`HANDOVER.md` 第八节）
- **没有轨迹预览**：原版客户端没有轨迹预览，preview 是第三方修改版功能；校准只能看发射后的绿色轨迹，或用源码和常数做离线比对。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/sim/README.txt` 来源与许可）
- **Rust 端口不是真值**：本地 Rust 复刻版主题、渲染和坐标映射都与真实客户端不同，默认阈值会漏掉全部障碍并把爆炸粒子当士兵；它只作阅读参考和捕获链路调试，不能做感知验收、标定或运行链路。（来源：`botmain/src/gwbot/perception/README.txt` 已知限制第七、十一条；`game/README.txt` 为什么不用本地 Rust 端口）
- **jar 不分发**：jar 是本地文件（607525 字节，SHA-256 b44c5f9bc0a6885f6ff8eb7f315fe3913fa9e3482f3fb5ee9a4f2471c70a5111），按上游 GPL 客户端理解；不修改、不再分发、不提交到公开仓库，发布时只给获取方式和校验值。（来源：`game/README.txt` 来源；`README.md` 游戏本体）

## 三、感知
- **检测框准不等于世界坐标可用**：十字和函数语义已定案，但感知检测出的坐标区矩形、士兵中心和障碍半径仍没有全部标定到世界坐标；不要因为检测框套得准就直接拿世界坐标去求解。（来源：`HANDOVER.md` 第八节）
- **射手中心有系统偏差**：2026-10-27 校准帧上检测中心 (92.2,55.8)、真实约 (92.5,51.5)，y 偏 +4.3 像素；直接用它构造 ShotContext 会让整条弹道平均偏 4.29 像素，接仿真前必须先修正或在不确定度里显式反映。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/perception/README.txt` 已知限制第十二条）
- **红圈校正的量级**：6 张真实帧测得 dx=−0.06、dy=−4.76 像素，|bias| 中位数 4.94、p95 4.97；MEASURED_CENTRE_BIAS_PX=(0.0,−4.76)，centre_offset_px 默认 (0,0)；浮窗和 recommend.py 用红圈整帧校正，不要重复叠加该偏移。（来源：`botmain/src/gwbot/perception/README.txt` 中心偏差与校正；`HANDOVER.md` 第二十九节）
- **像素偏移换算的乘除方向**：world_scale_per_pixel 返回“世界单位/像素”，像素偏移转世界坐标要乘它、不要除；这里踩过一次单位错误。（来源：`botmain/src/gwbot/perception/README.txt` 中心偏差与校正；`HANDOVER.md` 第二十九节）
- **红圈不是绝对真值**：红圈本身有 1–2 像素绘制/抗锯齿误差，4.76 只能当默认先验；6 帧来自同一会话/分辨率，偏差可能随缩放和主题略变。（来源：`HANDOVER.md` 第二十九节）
- **坐标区阈值假设**：坐标区检测假设白底黑障碍；换主题、换分辨率、窗口被遮挡或缩放变化时要重新校准阈值；不要用检测白框宽高或矩形居中反推比例，边缘会产生半个单位偏差。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/perception/README.txt` 已知限制第一、八条）
- **士兵检测会漏/误**：士兵检测依赖鲜艳颜色和固定尺寸；名字牌、弹道轨迹、重叠士兵、死亡动画都可能造成漏检或误检，检测结果应允许人工增删。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/perception/README.txt` 已知限制第二条）
- **地形炸后不能沿用旧圆**：障碍检测只输出圆；地形被炸掉后要重新截图得到新地形，不要沿用上一回合的旧圆；同一回合内的爆炸效果用本地仿真预测。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/perception/README.txt` 已知限制第三条）
- **uncertainty 未标定**：感知误差目前按一个像素折算，实际误差没有标定；决策层应把它当安全边距，而不是精确值。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/perception/README.txt` 已知限制第四条）
- **感知不识别回合信息**：感知层不识别回合、倒计时、模式和比分；第一版用热键触发，由人确认当前是自己的回合。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/perception/README.txt` 已知限制第五条）
- **PrintWindow 可能全黑**：PrintWindow 在 Chromium 系窗口可能返回全黑；capture_frame 会退回桌面截图，但桌面截图带浏览器边框、坐标区和检测都会偏，这个回退只用于诊断不用于生产。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/perception/README.txt` 已知限制第六条）
- **名字牌同色不是同队**：名字牌同色只表示“同一操作者”，不是游戏队伍；不同玩家同队也会异色，颜色偶然接近、标签被遮挡/重叠、跑出坐标区或两个士兵贴太近时会漏检，调用方要回退到手动 idx。（来源：`botmain/src/gwbot/perception/README.txt` 名字牌颜色分组）
- **漏检队友不会被过滤**：浮窗里看不到的队友任何算法都算不进友伤过滤；开火前确认所有队友在叠加图里都有编号圈，0 命中候选灰显并禁止复制/粘贴，复制/粘贴前会重新抓帧确认红圈仍在同一射手。（来源：`README.md` 快速开始；`botmain/README.txt` 友伤防护）
- **半场分组是实验功能**：出生位置随机，默认不要用左右半场分队；只有启用“自动左右（实验）”才做半场审计和同侧警告，--solo 检测到同色/同半场士兵时会拒绝求解。（来源：`README.md` 快速开始；`botmain/README.txt` 实机只读浮窗）
- **感知基准模板默认未验证**：template 生成的 labels 默认 verified=false，检测和自己比一定是 1.000，没有人工修正的模板不能计入召回/误检/中心误差；evaluate 在没有 verified 帧时退出码为 2。（来源：`HANDOVER.md` 第八节；`botmain/README.txt` 第五步）

## 四、函数语义与仿真
- **expression() 不能直接输入**：表达式里的 x 是世界 x；Genome.expression() 是相对参数化显示形式，直接输入游戏只有射手在世界原点时才碰巧对，必须用 expression_at/expression_for 生成 F(x − x_shooter_facing)。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/solver/README.txt` 已知的坑）
- **爆炸无溅射**：爆炸只削地形，没有溅射伤害；士兵只死于弹道 7 像素内的直接穿过，不要按常见游戏直觉加“爆炸半径内士兵死亡”。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/sim/README.txt` 已知近似）
- **fast 只是近似**：fast 模式在陡峭段跳过额外采样，可能漏掉士兵或很薄的地形边；最终候选必须 exact 复核，steep=True 且分数接近阈值时视为不可靠。（来源：`botmain/src/gwbot/sim/README.txt` fast 与 exact；`botmain/src/gwbot/solver/README.txt` 已知的坑）
- **地形边缘近似未定值**：地形“非纯白即实体”包含抗锯齿边缘，obstacle_margin_px=0.5 只用一发真实试射验证过，方向正确但具体数值等更多试射（未验证）。（来源：`HANDOVER.md` 第五节；`botmain/src/gwbot/sim/README.txt` 已知近似）
- **坑只能用位图**：apply_crater 返回新掩码，后续 simulate 传 mask=post_mask；不要拿坑心去改 ShotObstacle 的半径或位置；crater_px 是平面位图坐标，叠图/打印前用 plane_to_capture 换算成截图坐标。（来源：`botmain/src/gwbot/solver/README.txt` 已知的坑；`botmain/src/gwbot/sim/README.txt` 坐标系与规则）
- **坐标标定错会平移整条轨迹**：地形只用感知圆光栅化，真实地形位图更复杂；ShotContext.plane_left/top 默认由 origin_px 反推，坐标系标定错，整条轨迹都会平移。（来源：`botmain/src/gwbot/sim/README.txt` 已知近似）
- **ToyEvaluator 不能选真枪**：它把曲线当采样点集，检查与圆的最短距离，不模拟穿透顺序、爆炸、地形削减和回合推进；真实射击必须用 GameEvaluator。（来源：`botmain/src/gwbot/solver/README.txt` 已知的坑）
- **修复器作用有限**：修复器只保证参数有限、在边界内、正弦/指数频率不为零；不检查极点、队友穿越和地形碰撞，这些由仿真器评分和 legality 最终硬约束处理。（来源：`botmain/src/gwbot/solver/README.txt` 已知的坑）
- **解析器比客户端严格**：客户端对未知字符静默忽略，我们的 legality.py 故意更严格直接报错拒绝；这是有意的，避免“游戏里不报错但弹道悄悄变了”。（来源：`botmain/src/gwbot/solver/README.txt` 已知的坑）
- **厚墙一个坑穿不透**：真实地图障碍圆通常几十像素厚，12 像素坑穿不透，solve_terrain_shots 会返回 opened=0 的挖掘型候选、value 很小；这是模型边界不是搜索失败，多回合累计和实机地形写回仍未验证（未验证）。（来源：`botmain/src/gwbot/solver/README.txt` 已知的坑、2026-11-01 更新）
- **精修救不了封死局面**：目标点精修不能凭空创造被完整高墙挡死的解，也不替代 GA 搜索；GA 不会随机生成或变异 PATH，repair/bounds 对 PATH 是空操作。（来源：`botmain/src/gwbot/solver/README.txt` 目标点精修、2026-11-01 更新）

## 五、MLP 与数据
- **MLP 标签脚本必须过滤 PATH/ripple**：MLP 只有四族输出头，任何给 MLP 造标签的脚本都必须传 families=LEGACY_FAMILIES，或在写记录前过滤非 legacy 候选；否则 tensors 报 unknown family 'path'、FAMILY_INDEX 直接 KeyError。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/learning/README.txt` K 头 MLP）
- **两种评估口径不能混用**：旧指标按网络置信度排序（test_id top-1 41.7%、top-5 93.3%）；浮窗实际路径是 --verified（目标点吸附+精修+exact 排序，合成 top-1 1.000），两者含义不同，不能拿来直接比较。（来源：`botmain/src/gwbot/learning/README.txt` 训练和评估命令；`HANDOVER.md` 第二十五节）
- **验证式 100% 是合成上限**：合成 benchmark 保证每状态至少一条清空通道，所以 100% 是上限；真实感知帧 MLP 只有 4/6，实机 1v1 曾 5 个提案全灭，必须依赖 GA/折线兜底。（来源：`botmain/src/gwbot/learning/README.txt` 真实保存帧；`HANDOVER.md` 第二十五、二十八节）
- **真实帧回归口径偏乐观**：eval_real_frames 默认 solo（除射手外都当敌人），真实队友会被当敌人；样本只有 6 帧，只能当回归检查，不是实机命中率结论。（来源：`HANDOVER.md` 第二十八节；`botmain/src/gwbot/learning/README.txt` 真实保存帧）
- **曲线项是负结果**：v4 curve_weight=0.1 让 test_id top-5 从 33.0% 降到 27.0%、友伤升到 9.7%；warm-start v5 不稳定且 OOD 回退，v8 家族准确率崩到 0.48；默认 --curve-weight=0，不要随意打开。（来源：`botmain/src/gwbot/learning/README.txt` 曲线级辅助损失、warm-start 实验）
- **DAgger 没有提升命中**：两版 DAgger 都未提升 hard 命中率（v12 hard 20/30、分布内友伤 0.7%），不作为默认模型；不要因为补了数据就换主线。（来源：`botmain/src/gwbot/learning/README.txt` DAgger；`HANDOVER.md` 第三十四节）
- **数据集规模与来源限制**：当前是 2200 状态、10962 标签，不是 2 万；test_ood_perception 尚无数据；标签来自合成状态和 GA，不是人类数据，固定预算下候选质量和失败率会随机器负载变化，正式数据要固定预算并在同一台机器上生成、写进 manifest。（来源：`README.md` 未完成项；`botmain/src/gwbot/learning/README.txt` 已知边界）
- **改数据参数等于换数据集**：生成器可按 state_id 断点续跑，但改 --budget-ms、--top-k、chunk-size 或种子基址就等于换数据集，必须换输出目录；预算、top-k、输出目录混用会得到不可比数据。（来源：`botmain/README.txt` 常用命令；`botmain/src/gwbot/learning/README.txt` 生成命令）
- **模型卡必须一致**：训练/评估/推理必须用同一张模型卡（config、编码版本、家族顺序、归一化常数）；推理不能按当前局面重新归一化。（来源：`botmain/src/gwbot/learning/README.txt` 输入编码、K 头 MLP）

## 六、求解器与决策
- **合成 100% 不是实机命中率**：合成 benchmark 的 100% 是“至少一条清空通道”的上限，hard split 只是去掉这个保证；formal hard E1 的命中率被可解上限锁死（id 0.70、ood_density 0.30、ood_teams 0.90）。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/solver/README.txt` 验收现状、2026-11-01 更新）
- **固定种子可复现的前提**：固定种子只在各子集停在代数上限时可复现；时间预算生效时代数和延迟随机器负载变化，比较实验要固定 --generations 或报多次运行的中位数。（来源：`botmain/src/gwbot/solver/README.txt` 验收现状）
- **候选池近似重复**：solve_shots 的 top-8 经常是同一命中集合的近似重复；D1–D4 要能区分，必须按 hit_set 去重并用 --pool-runs、--weight-pattern 制造真正取舍，否则策略比较没有意义。（来源：`HANDOVER.md` 第三十二节；`botmain/src/gwbot/decision/README.txt` 入口）
- **决策闸门**：加权+多样候选池后 D3−D1 的 threat_ratio 只有 +0.025，低于企划 +0.030；按规则不能进入深度决策，先补真实取舍状态、威胁模型和候选池多样性，不要直接上 MCTS/RL。（来源：`HANDOVER.md` 第八节；`botmain/src/gwbot/decision/README.txt` 边界）
- **威胁模型未校准**：skill_prior、urgency、发现概率、易发现度仍为临时值；D3/D4 的收益依赖候选池里存在真正的取舍。（来源：`botmain/src/gwbot/decision/README.txt` 边界）
- **选择指标不是胜率**：D0–D4 是选择指标不是对局胜率；对手联赛、回合推进和胜率闸门还没实现，不能把 threat_ratio 当成最终胜率结论。（来源：`botmain/src/gwbot/decision/README.txt` 边界；`HANDOVER.md` 第三十四节）

## 七、仓库与网络
- **CRLF 与 git 对象**：git core.autocrlf=true，仓库存 LF、工作区可能是 CRLF；绕过 git 直接读工作区文件上传或算哈希会得到不同字节，必须用 git cat-file 读对象；API 上传后对比本地 HEAD^{tree} 与远端 tree 一致才算成功。（来源：`HANDOVER.md` 第八、九节）
- **github.com:443 被阻断**：本机访问 github.com:443 被阻断（api.github.com 可通），正常 git push 不可用；网络恢复后先 git fetch origin、git reset --soft origin/main 再提交，否则提示非快进。（来源：`HANDOVER.md` 第八、九节）
- **许可证与提交边界**：仓库没有 LICENSE（计划 MIT 或 Apache-2.0，需项目所有者选择）；jar、第三方源码、截图、日志、数据集、模型和 debug 输出都不要提交。（来源：`README.md` 许可证、未完成项；`HANDOVER.md` 第九节）

## 八、源文档口径不一致（如实列出，不裁决）
- **感知标定完成度**：`HANDOVER.md` 第八节写“感知检测出的坐标区矩形、士兵中心和障碍半径还没有标定到这套世界坐标”，第七节第二步也把它列为剩余工作；同文第三十四节把坐标区/十字/比例确认、左到右 idx、红圈中心偏差测量和可选校正列为已完成。（来源：`HANDOVER.md` 第七、八、三十四节）
- **坐标区矩形边界数字**：`HANDOVER.md` 第五节写检测矩形“大约是 15,15 到 775,475”，`botmain/src/gwbot/perception/README.txt` 已知限制第八条写“770×450 的平面画在截图 (15,15) 到 (785,465)”。（来源：`HANDOVER.md` 第五节；`botmain/src/gwbot/perception/README.txt` 已知限制第八条）
- **截图等待时长**：`HANDOVER.md` 第四节写“点击后至少等 0.5 秒”，第五节写“投递点击或输入后重新截图，至少等 1 秒”，两处不一致；`README.md` 没有写等待时长。（来源：`HANDOVER.md` 第四、五节；`README.md` 摆局和调试用的窗口驱动）
- **DAgger 实现状态**：`botmain/src/gwbot/learning/README.txt` 开头写“还没有实现：DAgger…”，同文件后文又有 DAgger 两版记录；`botmain/README.txt` 第一阶段任务清单和目录说明也仍把 DAgger、局部精修等列为未实现。（来源：`botmain/src/gwbot/learning/README.txt` 这是什么、DAgger；`botmain/README.txt` 第一阶段任务清单）
- **地形写回旧说法**：`botmain/src/gwbot/solver/README.txt` 曾写地形候选“也没有地形写回”，文件自己在 2026-11-01 更新里声明旧的“地形写回还没做”说法作废，以 advance 实现和更新记录为准。（来源：`botmain/src/gwbot/solver/README.txt` 验收现状、2026-11-01 更新）
- **MLP 默认 hidden 两种写法**：`HANDOVER.md` 第十七节写“两层 ReLU 隐藏层（默认 512）”，`botmain/src/gwbot/learning/README.txt` 与 `botmain/src/gwbot/learning/mlp.py` 的默认是 256；v1 训练显式用了 512，以代码为准。（来源：`HANDOVER.md` 第十七节；`botmain/src/gwbot/learning/README.txt` K 头 MLP；`botmain/src/gwbot/learning/mlp.py`）
- **HANDOVER 第七节的地形写回旧句**：`HANDOVER.md` 第七节第三步仍写“还缺爆炸后的地形回写和回合状态推进”，与第二、十四、十五、三十四节“地形写回已实现、实机回合推进未验证”冲突，以后者为准。（来源：`HANDOVER.md` 第二、七、十四、十五、三十四节）
- **GA 兜底默认开关的快照演进**：`HANDOVER.md` 第二十节快照写“MLP 模式默认不开启 GA 兜底”，第二十二、三十三节和 `README.md` 浮窗说明是“默认开启”；以较新快照为准。（来源：`HANDOVER.md` 第二十、二十二、三十三节；`README.md` 快速开始）

## 证据
- `HANDOVER.md` 第四、五、六、七、八、九、二十五、二十八、二十九、三十二、三十四节
- `README.md` 全文
- `game/README.txt`
- `botmain/README.txt`
- `botmain/src/gwbot/perception/README.txt`
- `botmain/src/gwbot/sim/README.txt`
- `botmain/src/gwbot/solver/README.txt`
- `botmain/src/gwbot/learning/README.txt`
- `botmain/src/gwbot/decision/README.txt`
