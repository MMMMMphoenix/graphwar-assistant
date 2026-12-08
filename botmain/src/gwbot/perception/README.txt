GRAPH WAR 屏幕感知层

用途

从真实游戏窗口读取画面，识别坐标区、士兵和障碍，输出带队伍标签和不确定度的世界状态。这个目录只做感知，不做决策，不做函数求解，不修改游戏文件。

来源与许可证

vendor/graphwar_aim 来自 graphwar-aim，MIT，Copyright (c) 2026 RE22GDV。保留了 capture.py、vision.py、geometry.py 和裁剪后的 config.py，去掉了求解器、GUI 和应用逻辑。

window_capture.py 的 PrintWindow 逻辑来自 GraphBot，MIT，Copyright (c) 2024 KroSheChKa。只保留窗口客户区离屏截图，去掉了浏览器界面、规划器和配置文件。

完整声明见项目根目录 THIRD_PARTY_NOTICES.txt 和 vendor/graphwar_aim/LICENSE。

安装

需要 Python 3.10 以上，以及 numpy、opencv-python、scipy、Pillow。Windows 上建议安装 pywin32，用于离屏截图；没有 pywin32 时会退回桌面截图。

    py -3 -m pip install -r requirements-perception.txt

在 botmain 目录跑感知探针和测试：

    py -3 scripts/perception_probe.py --window Graphwar --save-debug debug/probe
    py -3 scripts/perception_probe.py --image shot.png --shooter-index 0 --allies 1,2 --json debug/state.json
    py -3 -m pytest -q

合成测试只验证坐标换算和标注逻辑，不验证真实游戏。真实游戏截图必须人工看一遍调试图。

目录

vendor/graphwar_aim/capture.py    窗口枚举、DPI 感知、桌面截图
vendor/graphwar_aim/vision.py     坐标区、障碍、士兵检测
vendor/graphwar_aim/geometry.py   像素坐标与世界坐标互转
vendor/graphwar_aim/config.py     世界边界和视觉阈值
window_capture.py                 Windows PrintWindow 客户区离屏截图
state.py                          队伍标注、不确定度、状态对象、截图入口
name_tags.py                      名字牌白框/灰框检测、边框颜色提取、同色士兵分组

最小用法

    from gwbot.perception.state import capture_state

    state, frame = capture_state(
        title_substring="Graphwar",
        shooter_index=0,
        ally_indices=(1, 2),
    )
    print(state.describe())

返回的 state 包含：

    shooter       当前开火的士兵
    soldiers      所有士兵，带 team 和 uncertainty
    obstacles     所有障碍圆，世界坐标和半径
    plot_rect     画面里坐标区的像素矩形
    source        printwindow 或 screengrab
    notes         感知备注

分析已有截图

    from gwbot.perception.state import analyze_image

    state, frame = analyze_image("shot.png", shooter_index=0)
    print(state.describe())

保存调试图

    from gwbot.perception.vendor.graphwar_aim import vision

    scene = vision.analyze(frame)
    vision.save_debug(frame, scene, "debug")

队伍标注

第一版采用人工标注，因为自动识别队伍会把感知错误带进决策。调用时传 shooter_index 和 ally_indices。索引就是 state.describe 里打印的编号，统一按截图 x 从左到右从 0 递增（同一列再按 y 排）。vendored 检测器返回的是 OpenCV 轮廓扫描顺序，没有视觉含义，所以 build_state 在标注队伍之前先按 px 排序一次；perception_probe、recommend.py 和浮窗都共用这套编号。士兵不移动，只有死亡会让后面的编号左移。

如果不知道索引，可以先不传 shooter_index，再传 shooter_xy 给出大致的己方世界坐标，模块会选最近的士兵。

后续可以接入 GraphBot 的黄色身体加红色圆环检测，自动找当前行动的士兵；队伍仍建议人工确认一次。

中心偏差与校正

2026-11-01 用红圈作局部真值测量了 6 张真实战斗帧：`ring_centre - detected_centre` 为 dx=-0.06、dy=-4.76 px，|bias| 中位数 4.94、p95 4.97 px；检测中心在 y 方向系统性偏下约 4.8 px，x 方向基本无偏，和 2026-10-27 真实试射拟合的 +4.3 px 一致。测量工具是 scripts/perception_stability.py（可对保存帧或实时窗口运行，输出 samples.jsonl 和 summary.json）。

state.py 提供常量 MEASURED_CENTRE_BIAS_PX=(0.0,-4.76)，build_state / capture_state / analyze_image 都有 centre_offset_px 参数，默认 (0,0)，不会改变旧调用。偏移同时作用像素和世界坐标。浮窗和 recommend.py 用红圈整帧校正，已经覆盖这个偏差；只有没有红圈参考的离线分析才需要显式传偏移。perception_probe.py 的 --centre-offset 可以直接用。注意 world_scale_per_pixel 返回的是“世界单位/像素”，像素偏移转世界坐标要乘它，不要除。

6 帧来自同一会话/分辨率，偏差可能随缩放和主题略变；正式标定仍需要企划要求的 300 张基准集和 100 张人工修正。

名字牌颜色分组

name_tags.py 检测每个士兵上方的名字牌：白底或半透明灰底、深色文字、1 像素彩色边框。边框颜色是客户端给每个玩家随机分配的颜色（Player.color），同一个玩家控制的 1–4 个士兵共享颜色；名字、站位和 idx 都不影响这个分组。

- detect_name_tags(frame, plot_rect)：返回 NameTag(x,y,w,h,color BGR)。白色名字牌和压在黑色地形上的灰色名字牌都能检测；黑底灰框用“周围是否有大量黑像素”过滤，避免把白底反锯齿当标签。
- associate_tags(soldiers, tags)：把标签按水平/垂直距离关联到最近的士兵，返回 idx -> BGR。
- group_by_color(colors, shooter_index, tolerance=30)：返回和射手颜色相同的所有士兵。颜色距离用 BGR 欧氏距离，不同玩家的随机颜色通常远大于 30。

这个信号表示“同一操作者”，不是游戏队伍。不同玩家即使在同一队也会不同颜色；需要把不同颜色的同队玩家也当友军时，浮窗里填额外 idx。颜色可能偶然接近；标签被遮挡/重叠、名字牌跑出坐标区、或两个士兵贴得太近时也可能漏检，调用方应回退到手动 idx 并提示。

tests/test_name_tags.py 覆盖白底/黑底名字牌检测、同色分组和不同玩家分离。

已知限制

第一，坐标区检测假设画面是白底黑障碍。换主题、换分辨率、窗口被遮挡或缩放比例变化时，需要重新校准阈值。

第二，士兵检测依赖鲜艳颜色和固定尺寸范围。名字牌、弹道轨迹、重叠士兵、死亡动画都可能造成漏检或误检。检测结果应当允许人工增删。

第三，障碍检测只输出圆。真实地形被爆炸削掉后，下一回合重新截图即可得到新地形；但同一回合内自己这一发的爆炸效果要用本地仿真预测。

第四，屏幕坐标有误差。state 里的 uncertainty 目前按一个像素折算，实际误差要用真实游戏截图标定。决策层应当把它当作概率或安全边距，而不是精确值。

第五，这个模块不识别回合、倒计时、游戏模式和比分。第一版建议用快捷键触发分析，人确认当前是自己的回合；后续再加状态栏识别。

第六，PrintWindow 在 Chromium 系窗口上可能返回全黑，例如本地 Rust 端口跑在 Edge 里时就是这样。capture_frame 会检测空白帧并退回桌面截图，但桌面截图带浏览器边框，坐标区和检测都会偏。真实目标是 Java 客户端窗口，这个回退只用于诊断，不用于生产。

第七，本地 Rust 端口的主题是米色底、深绿障碍，和真实 Java 客户端的白底黑障碍不同。默认阈值在本地端口上会漏掉全部障碍，还会把爆炸粒子当成士兵。不要用本地端口做感知验收；它只用于跑通捕获链路和决策仿真。

第八，Java 客户端的绘图区几何已经由源码确认：770×450 的平面画在截图 (15,15) 到 (785,465)，右侧和底部有滚动条样式的控件会遮住少量像素。世界坐标到截图像素是 px = 400 + 15.4*x_world，py = 240 - 15.4*y_world。不要用检测出的白框宽高（约 755×451）或矩形居中反推比例，那会在边缘产生半个单位的偏差。

第九，黑色十字固定画在 770×450 平面的中心，也就是世界原点 (0,0)，截图里在 (400,240)，不随射手移动。函数表达式里的 x 是世界 x（TEAM2 镜像成朝向坐标），不是相对射手的距离；感知给出的世界坐标可以直接用于 ShotContext 的 origin_px=(400,240)。探针输出的精度仍然取决于坐标区和士兵中心的检测误差，不能当作精确值。

第十，Java 窗口是 DPI 非感知的，而感知进程开启 DPI 感知。实测窗口 1200x945、客户区 1176x886、截图 1176x886，而 AWT 逻辑客户区是 784x591，系统按 1.5 倍显示；截图内容是未缩放地画在左上角，右下是黑边。所以截图里量到的像素是 AWT 逻辑坐标，屏幕物理位置等于客户区原点加逻辑坐标乘 1.5。这个 Java 版本会忽略 PostMessage 投递的鼠标消息，输入要用真实光标。

第十一，实测通过。在这个 Java 本体的一场四人实战中，探针用 PrintWindow 抓到一帧，识别出 8 个士兵（与画面一致）和 24 个障碍（含相邻小圆各自成圆），没有把名字牌或爆炸标记误认成士兵。这证明捕获、坐标区检测、颜色分割到世界坐标输出的整条链路在真实本体上是通的，剩下的主要是标定精度问题。

第十二，士兵中心有系统性偏差。在 2026-10-27 的真实试射校准帧上，检测器给出射手中心 (92.2,55.8) 像素，而真实中心约 (92.5,51.5)，y 方向偏 +4.3 像素；用检测中心直接构造 ShotContext，整条弹道平均偏 4.29 像素。原因是轮廓质心被饱和的黄色下半身拉低，不饱和的白色高光又被排除。接仿真前必须修正中心，例如改用高饱和区域外接圆中心并减去经验偏移；在修正以前，把这段偏差作为不确定度传给决策层。

和游戏本体的关系

这个方案不读取游戏内存，不修改游戏文件，不依赖私服协议。它只截取真实游戏窗口，所以对游戏版本相对独立。代价是状态是近似的，必须用不确定度和安全边距来吸收误差。

游戏本体是 game 目录下的 Java 客户端，启动命令是 bash game/run.sh。所有几何常量、函数语义、爆炸半径和地形移除规则，都要用它的截图和试射校准。

本地 Rust 项目只是逆向复刻的阅读材料，不参与感知，也不是真值。

下一步

这个模块直接复用，不再训练 CNN 或改检测网络。剩下的工作只有标定、不确定度和基准集。

第一，坐标系已经定案：黑色十字是世界原点 (400,240)，比例是 15.4 像素/单位。剩下的工作是把检测出的坐标区、士兵中心和障碍半径对齐到这套固定映射，并写进配置，替换现在按矩形线性换算的近似做法。射手中心的 +4.3 像素 y 偏差是第一项要修的，见已知限制第十二条。

第二，标定像素误差，把 uncertainty 从固定值改成按检测置信度估计，并把上面这段已测到的系统偏差显式建模。

第三，接入 GraphBot 的当前行动士兵检测，减少人工点击。

第四，在感知层之上接入威胁图、候选生成器和决策评分。

第五，加入试射校准模式，记录函数、预测轨迹、真实落点和地形变化，建立真值回放集。
