SIM：正常函数模式的校准弹道模型

日期：2026-10-31
对应企划：PROJECT_PLAN_V2.md 的 1.2、1.3、4.1、4.2 节

这是什么

gwbot.sim 把 Java 客户端正常函数模式（y = f(x)）的射击规则独立实现成 Python，供 GA、MLP 标签和后续决策层当裁判。它只算一条给定曲线会发生什么，不生成候选，也不读画面；调用方把感知到的射击者、目标、地形圆和朝向填进 ShotContext。

坐标系与规则

平面 770×450 像素，对应 50 世界单位宽，比例 15.4 像素/单位，两轴相同。世界原点是平面中心，也就是画面里固定的黑色十字；如果截图里平面左上角在 (15,15)，十字在 (400,240)。换算：

    px = 400 + 15.4 * x_world
    py = 240 - 15.4 * y_world

表达式里的 x 是世界 x，不是相对射手的距离。TEAM1 向右，TEAM2 把世界 x 镜像成朝向坐标 x_facing = -x_world；y 不镜像。ShotContext 的 facing 取 +1（TEAM1）或 -1（TEAM2），shooter_facing_x 就是射手在朝向坐标里的世界 x。

起点在士兵圆边缘，不在中心。游戏先对士兵中心求边缘切线角（不动点迭代，容差 pi/360，最多 100 轮），再从 center + radius*(cos theta, sin theta) 起步；radius = 7/15.4 = 0.4545 世界单位。曲线是 y = f(x) + offSet，offSet = y_edge - f(x_edge)，所以加性常数被完全抵消。

追踪只朝前方：x 每次加 0.01 世界单位；如果一步的欧氏长度平方超过 0.001，就把 x 步长反复减半；x 步长降到 1e-5 以下时结束；最多 20000 步。

每个采样先检查除当前射手外的所有存活士兵，平面像素距离严格小于 7 就算命中，不终止路径，可以多杀，也可以误伤队友。然后检查地形位图：坐标取 (int)x,(int)y（Java 的截断，向零取整），第一个非白像素或越界就终止。

每发都会在弹道结束处爆炸，清掉半径 12 像素的圆形地形。爆炸只改地形，不杀士兵；士兵死亡只来自曲线本身经过 7 像素以内。即使弹道飞出边界，也会在最后一个有效采样点留下坑。

terrain.py 把这件事做成可复用的掩码操作：apply_crater(mask, crater_px, radius_px=12) 返回削掉一个实心圆后的新掩码（不修改输入），crater_removed_px 数削掉了多少实体像素，plane_to_capture / capture_to_plane 在 450×770 平面位图坐标和截图坐标之间换算。crater_px 是平面位图坐标，和 Trajectory.crater_px 同系，不是插图坐标。削出来的坑只能用位图表示，后续射击要把新掩码传给 simulate(..., mask=post_mask)，不要试图改 ShotObstacle 的圆参数。

API

    from gwbot.sim import ShotContext, ShotTarget, ShotObstacle, simulate

    ctx = ShotContext(
        shooter_px=(75.0, 240.0),
        origin_px=(400.0, 240.0),
        facing=+1,
        targets=(ShotTarget(554.0, 240.0),),
        obstacles=(ShotObstacle(477.0, 240.0, 10.0),),
    )
    traj = simulate(lambda t: 0.5 * t, ctx, exact=True)
    print(traj.points[0], traj.stop_reason, traj.hits, traj.crater_px)

targets 要包含除当前射手外的所有存活士兵；己方士兵设 friendly=True，让 GameEvaluator 记误伤。obstacles 的 (x,y) 和 r 都是截图像素，trajectory.obstacle_mask 会光栅化成 450×770 的地形位图。curve 的参数 t 是相对射手中心的朝向坐标；正 t 朝敌方。要输入游戏的文本是 F(x - x_shooter_facing)，由 Genome.expression_at 生成。

fast 与 exact

exact=False（默认）一次向量化算出整条基础网格，速度快，适合 GA 内循环。没有陡峭段时和 exact 完全一致；如果斜率大到需要减半，它会跳过额外采样，把 steep 标为 True，可能漏掉士兵或很薄的地形边。

exact=True 逐点重放减半逻辑、命中顺序和终止条件，慢约一个数量级，用于最终候选和校准测试。

已知近似

地形只用感知到的圆来光栅化，圆半径加了 obstacle_margin_px=0.5 像素来近似抗锯齿轮廓；真实地形位图可能更复杂，边缘像素会有差异。2026-10-27 的真实试射已确认客户端规则是“地形位图里任何非纯白像素都算实体”（Obstacle.collidePoint 判 getRGB != -1），因此抗锯齿边缘确实算实体；用该规则直接光栅化截图时，仿真终点和坑心与游戏一致（第一发 0.005*(x-5)^2，坑心交并比 0.962）。0.5 像素这个数值目前只由一发验证，方向正确，等更多试射再定。

游戏的地形位图是 770×450，但截图里有滚动条和控件遮挡，平面外框的位置要靠感知标定。ShotContext.plane_left/top 默认由 origin_px 反推（origin 在平面中心），坐标系一旦标定错，整条轨迹都会平移。

fast 模式在陡峭段是近似，理由见上。陡峭、NaN 和达到步数上限的边界行为按源码实现，但真实客户端在这些边界上的爆炸/绘制细节可能还有一个采样的差异。

没有实现爆炸溅射，因为客户端本身没有；不要按“爆炸半径内士兵死亡”的常见直觉加这条。

来源与许可

规则是从本地的 GPL 客户端源码只读核对后独立实现的，没有复制或移植代码。graphwar.jar 只保存在本地并被 gitignore，不修改、不分发。客户端里没有轨迹预览；预览是第三方修改版才有的功能，所以本模块的验证靠源码和 jar 常量一致性、单元测试和真实试射，而不是预览截图。

测试

    cd botmain
    py -3 -m pytest -q tests/test_sim_trajectory.py

测试覆盖：边缘起点与两队朝向、加性常数抵消、障碍终止与坑、严格 7 像素、边界坑、无溅射、陡峭终止、fast/exact 一致、表达式平移、游戏 token 合法性、GameEvaluator 计分。地形掩码另见 tests/test_terrain_shot.py 的前两组：apply_crater 复制/削除/裁边、crater_removed_px 与掩码差值一致。
