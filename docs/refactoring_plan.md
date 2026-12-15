# 从选杯闪退到可回归的重构方案

2026-12-15 · 排查记录、实施进展与复测步骤

**先让故障能定位到版本和操作，再拆模块。** 优先处理两件可独立验收的事。第一，保留选杯闪退的现场，补齐原生调用前后的记录。第二，修复已复现的文件写入失败导致单席位命令停滞。两者目前没有已知因果关系。

## 实施进展与排查入口

| 症状 | 从哪里开始 | 已实施的变化 |
| --- | --- | --- |
| 设置、聊天、交易失去输入 | [主循环](../ue4ss_mod/TipsyGoddessMCP/Scripts/main.lua)、[输入通知](../ue4ss_mod/TipsyGoddessInput/Scripts/main.lua) | 游戏对象和 UI 操作都留在游戏线程。独立 Lua 状态只写固定按键的时间戳。每帧读取一次，普通定时任务和文件通信仍保持各自的节奏 |
| 收到 ACK 后没有选杯，或怀疑重复选杯 | [选杯逻辑](../ue4ss_mod/TipsyGoddessMCP/Scripts/player_glass.lua)、[18 个时序测试](../tests/test_player_glass.py) | 一个请求贯穿原生激活和超时。按局、桌、决策、能力与实际杯子核对，手动抢先选杯后关闭旧决策，双手第二杯另发决策 |
| 交易点错、旧杯子染色 | [交易交互](../ue4ss_mod/TipsyGoddessMCP/Scripts/directive_deal_ui.lua)、[杯子高亮](../ue4ss_mod/TipsyGoddessMCP/Scripts/dare_glow.lua) | 检查画面展示的账单、桌代号和截止时间。特效只还原当前桌上原来的对象 |
| AI 提前行动、无故等待 | [Lua 预决策](../ue4ss_mod/TipsyGoddessMCP/Scripts/prethink.lua)、[Python 决策判断](../mcp_server/turn_decision.py) | 异步等待与状态判断分离。快照序号增加不会单独唤醒相同决策 |
| 命令缺号、ACK 超时 | [文件联调](../ue4ss_mod/TipsyGoddessMCP/verify_directives_wire.py) | 4ad7295 已落实现场 B 的修复。单独验证首次写失败、control 提示失败、另一席与迟到 ACK |
| 纯对战、返回标题、异常退出 | [存档保护](../ue4ss_mod/TipsyGoddessMCP/Scripts/save_guard.lua)、[独立回归](../ue4ss_mod/TipsyGoddessMCP/verify_save_guard.py) | 存档任务独立于选杯计时器，离局不会误取消。测试只操作临时目录 |

首次排查的工作区改动保存在 9fb514b。以下故障现场和拆分前行数用于对照，后续处理以本节和末尾的验证记录为准。

## 1. 首次排查时的运行版本

| 检查对象 | 本次结果 | 能回答的问题 |
| --- | --- | --- |
| 游戏目录的 `Mods/TipsyGoddessMCP/Scripts` | 12 个 Lua 文件逐行对比均与 `0546d21` 一致，忽略换行格式 | 最接近本次现场的 Lua 源码。无法据此推断 Python 服务版本 |
| 排查时的仓库 | `f5f6ff6`，已包含 `af4fdcf` 的存档、再战和预决策修改 | 相比部署目录，`action_executor.lua`、`ui_immersion.lua` 已变更 |
| 重构前工作区 | 另有 8 个未提交文件。与部署目录相比，Lua 差异还包括 `main.lua`、`hotkeys.lua`、`directives.lua` | 下文离线测试覆盖的是这个版本 |

重构前使用 [README 的两条验证命令](../README.md) 运行了 pytest（90 项通过）和 [Lua 离线套件](../ue4ss_mod/TipsyGoddessMCP/verify_offline.py)（全部通过，包含真实文件 IPC 联调）。模拟对象无法验证 UE 原生内存访问。首次排查只读。后续实机复测前已独立备份旧 Mod、mods.txt、剧情存档目录和原有的自动保护备份。

### 现场 A · 进入选杯后闪退

截图分辨率为 320 × 159，无法可靠读取完整报错。以下依据同日最近的本机日志和转储，尚不能确认截图与该转储一一对应。时间为洛杉矶当地时间。

| 时间 | UE4SS.log 中可确认的动作 |
| --- | --- |
| 04:24:36 | 时间线 #173–174，离开上一局，UI 重置，回到 idle |
| 04:24:49 至 04:25:14 | #176–178，新桌开始，地狱模式洗牌窗口结束，进入玩家回合。玩家手动操作，女神由 MCP 接管 |
| 04:25:23 至 04:26:12 | 首次选择推杯后取消，重新开价并加 50，以 100 提出交易，接受还价，左杯原生特效和染色调用报告成功 |
| 04:26:15.065 | #179–180，SelectGlassPlayer 进入，切换至 player_select_glass。最后的决策 ID 为 `d36_r8_t0_player_select_glass`，局代号 2、桌代号 11、发牌序号 1 |
| 04:26:15.663 左右 | `crash_2026_12_15_04_26_15.6629991.dmp` 文件名时间，约晚 0.6 秒 |

转储异常流显示线程 1436 在 `UE4SS.dll+0xC991A0` 发生 `0xC0000005` 读访问异常，报告的读取地址为 `0xFFFFFFFFFFFFFFFF`。日志标识为 UE4SS v4.0.0 Experimental，Git SHA `12858c49`。偏移仅用于匹配同一构建。

**后续符号化结果**　使用官方开发包 zDEV-UE4SS_v4.0.0-37-ge88ee20e 的 PDB，核对 DLL 的 RSDS 标识（GUID efa333e8-c6c5-42c6-ab7e-d775a5e08cbe，Age 3）。通过 DbgHelp StackWalk64、转储内的线程上下文和栈内存、对应 DLL 的展开表，得到以下调用顺序。

1. UE4SSProgram::update → Input::Handler::process_event → [LuaMod.cpp 第 1659 行的同步 RegisterKeyBind 回调](https://github.com/UE4SS-RE/RE-UE4SS/blob/e88ee20e/UE4SS/src/Mod/LuaMod.cpp#L1653-L1665)。
2. Lua::call_function → lua_pcallk → tryfuncTM → luaG_callerror。栈内可见 “attempt to call a boolean value” 和旧版 state_reader.lua 第 31 行的字符串。字符串本身不足以证明 GetAddress 导致崩溃。
3. pcall_error_handler → luaL_traceback → findfield → lua_next → luaH_next → getgeneric（ltable.c 第 302 行）读访问异常。

故障线程正在为按键回调生成 Lua 错误堆栈。没有证据确定是哪一个键、布尔值从何而来，或是否有并发写。选杯是当时的游戏阶段。应分开复测输入回调、推杯特效、MCP 选杯授权和 IPC 文件发布。

**关键对照**　同一进程在 04:13 和 04:19 已分别出现左杯、右杯高亮后进入选杯并继续游戏。已部署版本的 `sync_dare_glow` 在位置相同且杯子有效时会直接返回，视图在选杯阶段仍允许高亮。因此不能从阶段切换推断当时一定调用了关闭特效，也没有日志证明玩家已点中具体杯子。之前的[禁酒卡与悬停问题](stability_and_hypnosis_plan.md)保留独立记录。

### 下次怎么查

1. **再次启动前保存现场。** 从游戏安装目录下的 `PUKEY_GODDESS_SHOT_TRICK/Binaries/Win64/ue4ss/` 留存当次 `UE4SS.log`、对应的 `crash_*.dmp` 和部署脚本副本。记录游戏版本、UE4SS 构建、Lua 与 Python 版本、席位和最近操作。若有 UE 自身报告，再对照 `%LOCALAPPDATA%/PUKEY_GODDESS_SHOT_TRICK/Saved/Crashes` 的时间。转储和聊天原文仅留本机，不提交仓库。
2. **先看故障线程。** 在 WinDbg 加载同构建的 UE4SS 符号，依次查看 `lmvm UE4SS`、`!analyze -v`、`.ecxr`、`kv`。记录符号匹配状态和首个可解释的调用帧。符号不匹配时保留模块偏移，避免用其他构建的函数名解释。若线程与选杯无关，转向栈指向的路径。
3. **先验证原路径，再一次改一个条件。** 在隔离的测试存档上固定地狱模式、手动玩家、MCP 女神、相同席位配置。优先重放“离局返回标题 → 再开局 → 第一桌 → 推杯后取消 → 再开价 100 → 接受还价 → 左杯高亮 → 进入选杯”。旧脚本只在隔离环境使用，勿覆盖玩家当前部署或回退存档保护。另测当前候选版本，分开计数。
4. **每轮记录结果。** 记录构建、条件、尝试次数、崩溃次数、最后一对开始/完成事件、异常偏移及是否正常到达后续结算。偶发问题未复现时保留为待定位。修复验收需要能解释故障机制、有针对该机制的回归用例，并在相同条件下复测原路径与对照组。

| 对照 | 只改变一项 | 用结果决定下一步 |
| --- | --- | --- |
| 首局与离局后再开 | 是否跨过场景重建 | 若集中在第二局，先查旧回调、旧控件和旧杯子引用 |
| 有交易与无交易 | 是否走推杯交易 | 若无交易也出错，优先查共用的选杯 Hook、UI 和快照读取 |
| 保留交易，仅在诊断构建跳过原生高亮 | 是否调用杯子特效与染色 | 若差异稳定，再分开测试启动、染色和恢复，保留规则与交易结算 |
| 进入选杯后暂不点杯与正常点击 | 是否实际触发选择 | 将进入阶段的代码与选择后回调分开排查 |

### 现场 B · 命令写入失败后，同一席位停滞

已用临时目录、真实 [IPCBridge](../mcp_server/ipc_bridge.py) 和 Lua 5.4 的 [ipc:drain_commands](../ue4ss_mod/TipsyGoddessMCP/Scripts/ipc.lua) 做故障注入。只让首次命令的 `_atomic_write_json` 抛出 `PermissionError`，继而正常发送一条同席命令。没有证据表明现场 A 发生过该写入错误。

| 实验 | 发送后目录里的命令尾号 | Lua 连续两次消费数量 | 下个期望序号 |
| --- | --- | --- | --- |
| 对照，直接发送一条 | 00000001 | 1、0 | 2 |
| 首次写入失败，再正常发送一条 | 00000002 | 0、0 | 1 |
| 进程内试验调整发布顺序，重复相同故障注入 | 00000001 | 1、0 | 2 |

第三行只在一次性 Python 进程内替换了发送方法，未修改仓库。首次失败遗留的 ACK 等待项从 1 个降为 0 个。第二条命令没有要求 ACK，后续正式回归已通过真实文件验证 ACK 往返。

修复前，`_dispatch_command` 在文件发布前递增序号并登记等待项。写入失败时没有发布 1 号文件，还遗留了一个 ACK 等待项。Lua 按[协议](protocol.md)逐个读取确定的文件名，缺少 1 号就不会读取 2 号。

**最小修复设计**　在现有席位锁内计算候选序号，先构造命令并原子写入，成功后再提交序号、登记需要的 ACK 和路径。在发布与登记之间保持同步执行，不能插入 `await`。随后才更新 control 提示。命令已经发布后，即使 control 写入失败或 ACK 超时，也不得回退序号或自动重发。明确区分“未发布”和“已发布，结果未知”。

已将上述实验放进 [wire 套件](../ue4ss_mod/TipsyGoddessMCP/verify_directives_wire.py)。断言首次错误返回给调用方，下一条同席命令只执行一次且能收到 ACK，另一席仍可用。仅 control 更新失败时下一条仍使用 2 号。不要通过 Lua 跳号绕开缺口。

## 2. 代码边界与拆分顺序

拆分前的 [action_executor.lua](../ue4ss_mod/TipsyGoddessMCP/Scripts/action_executor.lua) 有 9,764 行，[ui_immersion.lua](../ue4ss_mod/TipsyGoddessMCP/Scripts/ui_immersion.lua) 有 9,806 行，[ipc_bridge.py](../mcp_server/ipc_bridge.py) 有 2,984 行。最难排查的地方是同一次操作的状态、延迟回调和原生副作用分散在多个入口。

| 现有路径与具体风险 | 建议的所有权与接口 | 首个验收场景 |
| --- | --- | --- |
| `record_timeline` 为记录状态主动查询输入锁、验证多个原生对象。日志自身也会进入 UE | 时间线只收已知的值。无法得知的锁状态记为未知。原生查询留在确实需要它的业务代码 | 用会报错的模拟原生查询记录一次阶段变化，日志仍可生成，且没有调用查询 |
| `defer_gt` 只存到期时间和函数。部分闭包已自行检查局、桌代号，另有再战和存档恢复任务 | 在执行每个回调前检查其实际所属范围。选杯任务用现有 match_gen、table_gen 和本次选择标识。存档恢复保留独立生命周期 | 同批到期的第一个回调换桌，第二个旧选杯回调不提交，存档恢复仍执行 |
| `set_phase` 直接写 `ui._dir_view_at`。UI 反向读取 `active_abilities`、`native_discard` 等内部状态 | 阶段与决策继续由执行器更新，先用 UI 的视图失效方法代替跨模块写入。逐个把输入判断所需的布尔值和阶段放入现有视图 | 快速切换手牌、交易和选杯，点击只触发一次，弃牌优先级不变 |
| `sync_dare_glow` 同时保存原生句柄、原色和启动状态。相同位置并不代表跨桌仍是同一杯 | 独立的 `dare_glow.lua` 拥有本次高亮，按桌和实际对象区分。仅撤销自己启动的效果，销毁后只丢弃失效引用 | 同桌重复刷新不重播，换桌同位置不同杯能重绑，游戏已揭示的杯子不被关闭 |
| `wait_for_turn`、交易规则、文件发布和会话切换共处 IPCBridge | 先修复现场 B。待行为稳定后按需抽取纯判断，文件发布、ACK 和会话轮换保留同一所有者 | 两席并发、会话重启、迟到 ACK、交易唤醒与战争迷雾均维持现有协议 |

继续由 [main.lua](../ue4ss_mod/TipsyGoddessMCP/Scripts/main.lua) 组织游戏线程上的处理顺序，[directives.lua](../ue4ss_mod/TipsyGoddessMCP/Scripts/directives.lua) 管交易和玩法状态，[state_reader.lua](../ue4ss_mod/TipsyGoddessMCP/Scripts/state_reader.lua) 提供已有的原生访问工具。保留协议 v1.2、现有 MCP 工具、玩法数值与文件格式。Lua 新模块先平放在 Scripts 根目录，[部署脚本](../scripts/ue4ss_setup/deploy_mod.ps1)只同步该层 Lua 文件。

## 3. 交付批次与停止条件

每批独立提交。机械搬迁和行为修复分开，保留原调用入口直到该路径通过回归。若定位到具体崩溃原因，单独提交最小修复，优先于后续拆分。

| 顺序 | 变更范围 | 合入前必须能观察到 |
| --- | --- | --- |
| P0-A | 归档现场，补启动版本记录与选杯诊断。部署时记录 Git 版本与工作区是否有修改，未提交构建保留实际脚本副本 | 从同一份日志能找回部署源码，区分进入选杯、实际点击、提交和离局。日志不新增 UE 查询 |
| P0-B，可独立进行 | 先提交能复现缺号的测试，再改 Python 命令发布顺序 | 现场 B 的失败实验转绿，已发布命令不会因为 ACK 超时被重复执行 |
| P1 | 只迁移选杯相关的延迟任务，包括原生激活与超时补交两条路径。延用已有代号，先不改通用调度顺序 | 两条路径先后到达也仅提交一次。失效对象、换桌、离局后均不提交。双手选杯仍能合法提交第二杯 |
| P2 | 提取高亮管理，随后拆交易输入与视图刷新。UI 只发意图，交易扣款和退款仍走原结算入口 | 正常、还价、取消、超时、重新开局都通过。旧控件无回调，输入锁可释放，退款只发生一次 |
| P3 | 按选杯、预决策、存档保护拆执行器。每次只提取一条路径。最后按测试场景拆分 Python 等待判断及测试文件 | 早期决策在提交前重新校验。剧情存档、纯对战再战、崩溃恢复、两席信息隔离各有独立可运行的回归入口 |

### 诊断记录的最小约定

复用现有 200 条时间线和 UE4SS 日志。仅在选杯 Hook、原生高亮改变、实际提交和异常退出等边界记开始及完成。每次操作沿用同一编号。下面的示例只列排查常用字段。

```text
ev=glass_begin m=2 t=11 phase=player_turn dec=d35 session=S op=42 step=select_glass_enter cmd=-
ev=glass_end m=2 t=11 phase=player_select_glass dec=d36 session=S op=42 step=select_glass_enter cmd=-
ev=glass_skip m=2 t=11 phase=player_turn dec=d37 res=target_changed session=S op=43 step=queued_pick cmd=cmd_S_player_7
```

MCP 命令另带现有 `cmd_id`，人类操作不伪造命令。阶段变化时记录前后决策，跨会话按 session 隔离。开始后没有完成只表示调查范围缩小，需结合线程栈判断。禁止每帧写日志或记录完整对话、隐藏杯子信息和存档内容。Lua 的 `pcall` 可隔离脚本错误，不能作为原生访问异常的恢复方案。

### 每批验证与回退

在仓库根目录运行，检查输出确实包含 Lua VM 和 Directive wire 成功记录。

```powershell
uv run --locked --extra dev python -m pytest -q
uv run --locked --extra dev python ue4ss_mod/TipsyGoddessMCP/verify_offline.py
```

选杯时序用 [选杯测试](../tests/test_player_glass.py) 和 [集成套件](../ue4ss_mod/TipsyGoddessMCP/verify_directives_integration.py) 驱动已注册的 Hook，控制时间并实际推进队列。无游戏循环时 `defer_gt` 会立即执行，不能靠该模式验证竞态。UI 对象失效用 [UI 套件](../ue4ss_mod/TipsyGoddessMCP/verify_directives_ui.py)，预决策用 [预决策测试](../tests/test_prethink_pipeline.py)。涉及原生对象的变更还需执行现场 A 的实机对照。

若出现重复提交、跨局写入、泄露隐藏信息或存档异常，停止发布并回退该批代码。恢复到最近经过验证的配套 Lua 和 Python 版本，保留现场。代码回退不覆盖存档。需要恢复进度时单独遵循[存档保护说明](../README.md#save-protection)。

## 4. 实机验证记录

环境为 Windows、Steam、UE4SS Experimental，手动玩家与本机 MCP 女神。版本按启动日志记录。离线测试和实机对照分别验收。

| 构建 | 可复查的现象 | 处理 |
| --- | --- | --- |
| 62ff1c2 | 标题页 F5 能打开设置。悬停正常，按键和鼠标在锁内无响应 | 将热键和鼠标边沿采样移到每个引擎帧，保留 20 ms 的桥接周期 |
| e43f61d | 05:19:13 打开设置，锁内 Esc、F5、方向键和点击无效。05:21:19 在 120 秒锁到期后 F5 恢复。再次打开又失效 | 保留原生锁，隔离固定键通知与主 Lua 状态 |
| 7d313f8 | 05:25:55 打开设置，05:25:59 方向键切到地狱，05:26:03 Esc 正常关闭。鼠标启动纯对战，MCP 偷看后交回玩家。B 开交易，鼠标选推杯，Esc 取消，再次打开，加价到 100，Enter 发出一单 | 还价到 150 后 Enter 误触原生对决。另见 HUD 正常、场景全黑。分别增加还价专用限时锁和新桌相机恢复 |

### 如何辨别回归

- 打开设置后几秒内试切换和退出。等到 120 秒后才能关闭应判失败。检查 UE4SS.log 是否有 “Modal input relay ready” 和 “Started per-frame GameThread input”。部署、禁用都使用[同一脚本](../scripts/ue4ss_setup/README.md)，避免只复制主模组。
- 对照时间线确认接受还价后仍在玩家回合。只在按下原生对决后进入选杯。核对交易回应只有一次、推杯标记成对出现、实际选杯后进入后续流程。
- 纯对战首桌确认能看见桌面、杯子和人物。返回标题后比对 GameData.sav 与本次启动前副本，再确认保护标记已清除。
