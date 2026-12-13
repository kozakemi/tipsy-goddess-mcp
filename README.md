# The Tipsy Goddess

《PUKEY GODDESS SHOT TRICK》的双席位 MCP 模组。你可以自己对战 AI 梵，让智能体接管玩家，或让两个独立智能体同桌对战。游戏端运行 RE-UE4SS Lua 脚本，Python 服务按席位提供各自能看见的信息。模型由外部 MCP 客户端提供。

[安装与部署](scripts/ue4ss_setup/README.md) · [完整规则](data/rules.md) · [玩法实现](docs/directive_system_design.md) · [协议 v1.2](docs/protocol.md) · [演出素材](docs/hypnosis_animation_brief.md)

## 第一次运行

在 Windows 上安装 Steam 正式版游戏和 uv。关闭游戏，在仓库根目录打开 PowerShell。

```powershell
uv sync --locked --extra dev --python 3.12
# 首次安装 RE-UE4SS 时执行。已经装好的机器跳过这一行。
.\scripts\ue4ss_setup\install_ue4ss.ps1
.\scripts\ue4ss_setup\deploy_mod.ps1
```

两个脚本会自动从 Steam 注册表与库目录探测游戏安装位置（也支持通过环境变量 `TIPSY_GAME_ROOT` 或参数 `-GameRoot "<你的游戏目录>"` 显式指定，未命中时回退到 `C:\Program Files (x86)\Steam\steamapps\common\PUKEY_GODDESS_SHOT_TRICK`）。`install_ue4ss.ps1` 默认直连下载 RE-UE4SS；如需代理或本地压缩包，可传入 `-Proxy "http://127.0.0.1:<端口>"` 或 `-ZipPath "<zip 路径>"`。

需要自定义设置时，将 [config.example.toml](config.example.toml) 复制为本机的 `config.toml`。部署脚本将仓库和虚拟环境路径写入启动器。移动仓库、首次创建配置、更新 Lua 或正式素材后，请关掉游戏再运行 `deploy_mod.ps1`。只更新 Python 或规则文件时重启 MCP 服务即可。

### 接入对战

1. 启动游戏，打开「模式与纯对战」，选择游戏模式和对局形式。游戏内管理的服务使用本机端口 `47651`。
2. 在「连接与控制」中点击「女神接入地址」或「玩家接入地址」复制对应网址。自己玩时只接女神席位。双 AI 对战时开启「由 AI 替我出手」，让两个客户端各接一个席位，分别调用 `wait_for_turn` 等待行动。
3. 若界面仍显示原生，打开 [本机健康检查](http://127.0.0.1:47651/health) 确认服务和席位状态。只有 AI 已实际接管梵时，混沌或地狱的玩法才生效。

| 席位 | Streamable HTTP 地址 | 人设 |
| --- | --- | --- |
| 玩家 Darling | `http://127.0.0.1:47651/mcp/player` | [darling_persona](data/persona_darling.md) |
| 梵 Femme Soule | `http://127.0.0.1:47651/mcp/goddess` | [femme_soule_persona](data/persona_femme_soule.md) |

## 玩法速查

| 游戏模式 | 适合的玩法 | 主要规则 |
| --- | --- | --- |
| 原生 | 原版体验 | 原版女神和原版数值。 |
| 混沌 | 剧情和互动 | AI 女神、催眠、台词交易。查验沿用原概率，「选这个」不封顶。 |
| 地狱 | 读牌和博弈 | 在混沌基础上开放偷看、敢留、推杯和闭眼交易。查验额外揭杯概率为 20% / 35% / 50%，「选这个」的正增醉量上限为梵酒量上限的 30%，向下取整。 |

「剧情流程 / 纯对战」决定如何开局。「普通 / 加浓」决定原版难度。两者都可以和游戏模式分别选择。混沌和地狱的加浓保底、改签退款及例外见[规则书第 8 节](data/rules.md)。

### 在酒桌上

| 时机 | 操作和结果 |
| --- | --- |
| 确认酒组前 | 地狱模式按 **B** 谈「这回合，不许偷看」。本桌原本能偷看时才开放。成交后即使换酒，梵这桌也不能偷看。提前确认酒组会免费撤掉待定报价。 |
| 梵推来一杯 | 直接拿别杯，梵就必须喝自己推来的酒。先出任意牌会解除承诺，有 **30%** 概率触发「扫兴」，梵诡进度 +1。查验照常结算。 |
| 手牌阶段 | 按 **B** 买一句台词，地狱还能要求梵推杯。交易至少 10 币，每桌限开价一次，每局限成交两笔。梵有 20 秒回应，可还价一次，你有 15 秒决定。 |
| 拿到催眠卡 | 卡片和原生牌一起抽入、展开、悬停和弃置。点卡或按 **H** 打出。聊天可用「用催眠卡发送」施放台词催眠，成功后梵入戏多深、这桌会不会因此改变选择，都由她自己决定。普通聊天不耗卡。 |

喝下阿斯莫德杏仁酒且未爆吐，有 75% 概率额外获得「催眠」。未持有时每平安干杯 4 次保底一张，拿到牌就清零，用掉或弃掉后重新累计。最多持有一张，每桌限打一次。基础门槛为 8 点醉酒度，脑雾时为 28 点，诡计税照常收取。梵的 A / B / C 阶段基础成功率为 55% / 65% / 80%。成功降 10 个百分点，失败升 10 个百分点并获得一张烂醉。概率限制在 30% 到 90%，换阶段重置。

| 催眠成功后的选择 | 效果 |
| --- | --- |
| 这回合你先选！ | 梵先选并立即亮出那杯酒，你从剩下两杯里选。 |
| 选这个！ | 你为梵指定一杯，再选自己的酒。 |
| 吻我！ | 每局一次。醉酒比例较低的一方追平较高的一方，向上取整，最多到自身上限减 1。直接结算，无额外饮酒。 |
| 你别喝了！ | 梵跳过饮酒，梵诡槽填满，自主选择提案。你未爆吐可得 **200 金币**。她暴走到下一桌结束，收走下一桌的首次免费换酒。 |

「吻我」后，本局每次「呕吐之吻」有一半概率把玩家的正增醉量全转给梵，另一半由双方平分，奇数多出的 1 点归玩家。梵自己的酒和清手牌照常结算。地狱模式中，梵每个醉酒阶段有一次普通敢留机会，主动和付费推杯共用。「吻我」另给一次跨阶段保留的主动机会。

### 纯对战与剧情存档

纯对战进入原生继续流程前会保护 `GameData.sav`。无法备份或无法完成上次恢复时，入口会停止。存档保护覆盖游戏自动保存及异常退出后的恢复。若上次异常退出，先保留恢复文件并查看日志，避免手动覆盖剧情档。

| 内容 | 默认路径 |
| --- | --- |
| 剧情存档 | `%USERPROFILE%\AppData\LocalLow\AllianceArts\PUKEY_GODDESS_SHOT_TRICK\GameData.sav` |
| 自动恢复文件 | `%LOCALAPPDATA%\TipsyGoddessMCP\ipc\` 下的 `pb_save_guard_GameData.sav.bak` 和 `pb_save_guard_dirty.flag` |
| 后台服务日志 | `%LOCALAPPDATA%\TipsyGoddessMCP\server.log` |

## 开发与测试

```powershell
uv run --locked --extra dev python -m pytest -q
uv run --locked --extra dev python ue4ss_mod/TipsyGoddessMCP/verify_offline.py
```

第一条测试 Python 服务及双席位端到端通信。第二条通过 `lupa.lua54` 加载实际 Lua 模块，在模拟 UE 对象上检查存档保护、手牌、演出、交易和双席位协议。确认输出包含 `Directive wire suite` 的通过记录。画面、音频和真实蓝图时序仍需实机验收。

| 位置 | 用途 |
| --- | --- |
| [mcp_server/](mcp_server/) | 服务、席位、协议模型、视野过滤与模拟器 |
| [Scripts/](ue4ss_mod/TipsyGoddessMCP/Scripts/) | 游戏桥、原生 UI 和结算。玩法数值见 [config.lua](ue4ss_mod/TipsyGoddessMCP/Scripts/config.lua) |
| [assets/](ue4ss_mod/TipsyGoddessMCP/assets/) | 随游戏部署的图像和五段演出（催眠、吻我、呕吐之吻反制） |
| [data/](data/) | 提供给模型的规则、人设、本地化目录和语音索引 |
| [docs/](docs/README.md) | 协议、设计、实机验收与反射映射文档 |
| [scripts/](scripts/) | UE4SS 安装/部署、录屏字幕与语音索引重建工具 |
| [AI 对局日志字幕](scripts/recording/README.md) | 把玩家和女神的操作与台词做成双侧滚动字幕，可直接合成到录屏 |

本地的 `config.toml`、`match_logs/`、`save_backups/` 与本机生成的 UE4SS 反射 dump 不参与提交。

## 版权、协议与免责声明

- **仅限非商业用途**：本项目原创代码与文档采用 [非商业开源许可](LICENSE)，禁止任何形式的商业使用；再分发时须保留本许可与 [第三方与版权说明](THIRD_PARTY_NOTICES.md)。
- **游戏版权归属**：本仓库**不含游戏本体**，运行需自行拥有 Steam 正版《PUKEY GODDESS SHOT TRICK》。游戏角色、原版语音、原版立绘与商标等全部知识产权均归游戏原版权方（Alliance Arts 及原开发团队）所有；模组随附的二创演出视频与图素仅供非商业 Mod 使用，底层素材所有权仍归游戏版权方。
- **风险自担（AS IS）**：本模组按“现状”提供，不附带任何明示或默示担保。使用本模组可能带来的游戏崩溃、存档损坏或任何其他损失均由使用者自行承担，作者不承担任何责任。建议在安装前手动备份剧情存档 `GameData.sav`。

## 手动启动与 MCP 调试

游戏已托管服务时无需重复启动。手动启动时可选以下任一方式。

```powershell
.venv\Scripts\python.exe -m mcp_server
.venv\Scripts\python.exe -m mcp_server --pure-battle --hell --auto-exit-with-game
.venv\Scripts\python.exe -m mcp_server --pure-battle --hell --fast-forward
.venv\Scripts\python.exe -m mcp_server --stdio --seat goddess
```

`--stdio` 只提供一个席位，可改用 `--seat player`。快进用于自动对战，会跳过演出。保持 `debug.omniscient = false` 可隔离双方信息。使用 `--match-log-dir` 指定 JSONL 对局记录目录。游戏托管的服务会随游戏退出。

### 工具与资源

| 类别 | 玩家 | 女神 |
| --- | --- | --- |
| 通用 | `wait_for_turn`、`get_state`、`say_dialogue`、`release_seat` | 同左 |
| 原生行动 | `respond_drink_deal`、`play_trick_card`、`select_glass`、`respond_rule_proposal`、`choose_skill_item`、`discard_cards` | `select_glass`、`propose_rule`、`peek`、`pass_window` |
| 扩展玩法 | `play_hypnosis`、`choose_hypnosis_effect`、`offer_deal`、`respond_deal_counter` | `push_glass`、`respond_deal` |

双方都可以读取 `game://rules` 和 `game://catalog`。按 `legal_actions` 确认当前可用操作。常规行动可携带 `dialogue` 并用 `wait_next` 等待下个决策点。开价使用 `wait_response`。超时默认 60 秒，主动离席可调用 `release_seat`。

### 命令行客户端

在仓库根目录启动常驻客户端，同一席位的后续命令都走同一个端口。以下示例用玩家席。女神席把地址末尾换成 `/goddess`，并把控制端口换成 `18766`。

```powershell
.venv\Scripts\tipsy-goddess-client.exe --url http://127.0.0.1:47651/mcp/player --daemon --control-port 18765 --compact

# 在另一个 PowerShell 窗口调用
$client = '.venv\Scripts\tipsy-goddess-client.exe'
& $client --via-port 18765 --read-resource game://rules
& $client --via-port 18765 --tool wait_for_turn
# 临时查看完整快照
& $client --via-port 18765 --tool get_state --no-compact
```

`--compact` 保留 `brief`、事件、聊天、决策时限、合法动作及参数、手牌与规则选项，也会精简动作返回的 `next_turn`。酒杯和醉酒度看 `brief`。精简时省略首次规则摘要、历史记录、重复的动作和语音候选。默认仍返回完整结果。可以在启动守护进程或 `--interactive` 时设置，也可以单次加 `--compact` 或 `--no-compact`。直接向守护进程 `POST /call` 或使用 JSONL 时，把开关放在请求顶层，例如 `{"tool":"get_state","compact":true}`。

**传中文台词**时可用 `--args '@文件名'` 从 UTF-8 文件读取 JSON，支持带 BOM 的文件。下面的写法兼容 Windows PowerShell 5.1，无需手写 Unicode 转义。

```powershell
@{text='干杯！'} | ConvertTo-Json -Compress | Set-Content -Encoding UTF8 .\dialogue.json
& $client --via-port 18765 --tool say_dialogue --args '@dialogue.json'
```

在使用 UTF-8 的 Bash 中可用 `--args -` 从标准输入读取，绕过命令行 JSON 引号处理。

```bash
printf '%s\n' '{"text":"干杯！"}' | .venv/Scripts/tipsy-goddess-client.exe --via-port 18765 --tool say_dialogue --args -
```

原有的 `--args '{"timeout_seconds":30}'` 仍可用。对局结束后在 PowerShell 执行 `& $client --via-port 18765 --shutdown` 关闭守护进程并释放席位。

也可以运行 `.venv\Scripts\python.exe -m mcp_server.mcp_client_cli --url http://127.0.0.1:47651/mcp/goddess --interactive` 使用 JSONL 会话。需要模拟器时运行 `.venv\Scripts\python.exe -m mcp_server.mock_game --ipc-dir .\tmp_ipc --max-candles 2`，并给手动启动的服务指定相同的 `--ipc-dir .\tmp_ipc`，避免连接到游戏的 IPC 目录。
