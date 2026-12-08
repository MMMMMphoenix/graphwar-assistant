# 启动说明（游戏客户端 + Bot 浮窗）

> 位置：项目根目录（与 `botmain/`、`game/` 同级）
> 启动器用 `%~dp0` 相对推导路径，移动项目目录后仍可直接使用。

## 两个启动器

| 文件 | 用途 |
|---|---|
| **`launch_all.cmd`** ← 日常用这个 | 先拉起 Graphwar 客户端（若未运行），再拉起 Bot 浮窗 |
| `launch_overlay.cmd` | 仅拉起 Bot 浮窗（游戏已运行时使用） |

为什么分两个：浮窗靠抓 `Graphwar` 窗口工作，**客户端没开时浮窗只会空转**（状态栏显示「等待你的回合（未检测到红圈）」）。
所以正常流程是「一键启动」——它会先检测 `javaw.exe`，没有就启动客户端。

## Bot 面板怎么用（`botmain/scripts/overlay.py`）

1. 双击 `launch_all.cmd`，等 Graphwar 窗口和右侧浮窗都出现。
2. 在游戏里 **Create Game**（自己开房间）或 **Join Game**，跟内置机器人打。
3. 浮窗每约 0.9 秒抓一帧，**轮到你且公式框亮起时才求解**；红圈没出现就一直等。
4. 候选表出来后：点行选中 → **复制首选/粘贴选中**吧表达式送进公式框，**Fire 由你自己点**。

面板上几个开关：

- **模型**：`GA`（默认，稳） / `MLP`（网络提案 + 坐标精修 + exact 复核）；默认勾选「MLP失败兜底GA」
- **solo**：单人局（没有队友）时勾上，否则检测到同侧士兵会拒绝求解
- **自动识别队友 / 自动左右**：名字牌颜色分组 / 按半场推断（半场推断是实验性，出生点随机时不可靠）
- **深度模式**（更慢更全）、**震荡增强**（多杀）、**换种子**、**立即刷新**（漏掉回合时手动触发）

## 想加参数怎么办

启动器会把参数原样传给 `overlay.py`。在命令行里：

```powershell
.\launch_overlay.cmd --model-mode mlp        # 默认用 MLP
.\launch_overlay.cmd --solo                  # 单人局
.\launch_overlay.cmd --facing right          # 火力朝右
.\launch_overlay.cmd --budget-ms 3000 --top 8
```

## 实现细节（已规避的常见问题）

1. **中文路径兼容**：批处理脚本全部采用 ASCII 编写并用 `%~dp0` 相对推导路径，配合 `chcp 65001` 与 `PYTHONUTF8=1`，在任意含中文或空格的目录下均可正常运行。
2. **venv 重定向**：用 `botmain\.venv\Scripts\python.exe` 启动。任务管理器里看到的命令行可能显示
   全局 `Python312\python.exe`，那是 venv 启动器转交的正常现象——`sys.prefix` 仍指向 venv，
   依赖（cv2/numpy/pywin32）都从 venv 的 site-packages 加载（已实测）。

## 边界（项目硬规则）

只截屏 + 粘贴文本：**不注入进程、不读内存、不改游戏文件、不按 Fire**。
只在私人房间、离线模式或与内置机器人对战时使用。
