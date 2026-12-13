<div align="center">

# 🍷 The Tipsy Goddess · 酒鬼女神的酒诡 AI 扩展 Mod

**让真正的大模型坐到酒桌对面——和梵·醺儿边喝、边聊、边催眠、边讨价还价。**

[![Game](https://img.shields.io/badge/Game-PUKEY%20GODDESS%20SHOT%20TRICK-c93b6b?style=flat-square)](https://store.steampowered.com/app/4150720)
[![Engine](https://img.shields.io/badge/UE%205.8-RE--UE4SS%20Lua-5a3e85?style=flat-square)](scripts/ue4ss_setup/README.md)
[![Protocol](https://img.shields.io/badge/MCP-Protocol%20v1.2-2d7d6f?style=flat-square)](docs/protocol.md)
[![License](https://img.shields.io/badge/License-Non--Commercial%20%7C%20AS%20IS-444444?style=flat-square)](LICENSE)

[✨ 模组亮点](#-模组亮点) · [🎬 演出与实机预览](#-演出与实机预览) · [🎲 新玩法速查](#-新玩法速查) · [🚀 三步安装开喝](#-三步安装开喝) · [🛡️ 存档保护](#️-纯对战与剧情存档保护) · [🛠️ 开发者与命令行](#️-开发者与命令行高级用法)

<br/>

<img src="docs/media/showcase_modes.jpg" width="100%" alt="游戏内「模式与纯对战」界面：原生 / 混沌 / 地狱三档模式与催眠牌、吧台交易、这杯我敢留入口"/>

*▲ 无缝融入原版菜单的「模式与纯对战」总览页：三档规则、玩法图鉴、连接控制与纯对战配置一站切换*

</div>

---

## ✨ 模组亮点

本 Mod 为《**PUKEY GODDESS SHOT TRICK（酒鬼女神的酒诡）**》打造了完整的 **AI 接管与玩法扩展系统**。通过 RE-UE4SS 接入本地双席位 MCP 服务，你可以接入任意支持 MCP 的外部大模型，用三种姿势逛地狱酒吧：

- 🥂 **真人 vs AI 梵**：只接入女神席位。她会根据桌上的酒、你的出牌和你打字说的话实时吐槽、演戏、诈唬，并自动匹配游戏原版配音。
- 🤖 **AI 替你出手**：打开「由 AI 替我出手」，让智能体坐上玩家席替你打牌喝酒。
- 🔥 **双 AI 同桌拼酒**：两个独立模型分别坐上玩家席与女神席，**严格战争迷雾隔离**（互不偷看底牌和未知酒杯），看两个 AI 互相读心与嘴炮。

| 游戏模式 | 适合场景 | 核心体验 |
| :--- | :--- | :--- |
| **原生** | 回归原版 | 原版女神逻辑与原版数值，可随时在游戏内一键切回。 |
| **混沌** *(推荐)* | 剧情与互动 | AI 女神实时对话、**「催眠」王牌卡**、**吧台买台词**、主规则冷却与改签退款。查验沿用原版几率，「选这个」不封顶。 |
| **地狱** | 读牌与心理博弈 | 在混沌基础上开放 **洗杯后偷看**、**「这杯我敢留」推杯赌局**、**付费推杯 & 闭眼交易**；查验额外揭杯降为 `20% / 35% / 50%`，「选这个」正增醉封顶女神上限 30%。 |

---

## 🎬 演出与实机预览

### 🔮 全新王牌手牌：「催眠」与专属判定演出

喝下阿斯莫德杏仁酒未爆吐有 **75%** 概率获得（未持有时每平安干杯 4 次保底一张）。卡片和原版酒诡卡一样直接混入手牌扇形展开、悬停看说明、满手时可原生弃置；点牌或按 **`H`** 打出，触发定制全屏演出，成功后当场四选一！

<table>
  <tr>
    <td width="30%" align="center">
      <img src="ue4ss_mod/TipsyGoddessMCP/assets/hypnosis_card.png" width="210" alt="催眠王牌卡面"/>
      <br/><sub><b>「催眠」定制卡面</b></sub>
    </td>
    <td width="70%" align="center">
      <img src="docs/media/hypnosis_success.gif" width="100%" alt="催眠成功全屏演出预览"/>
      <br/><sub><b>催眠判定成功演出（进入四选一界面）</b></sub>
    </td>
  </tr>
</table>

<p align="center">
  <img src="docs/media/showcase_hand.jpg" width="92%" alt="催眠牌原生融入 8 张手牌与弃牌界面实机截图"/>
  <br/><sub>▲ 实机画面：「催眠」无缝混入原版手牌与八选一弃牌界面，悬停实时显示当前成功率与醉酒门槛</sub>
</p>

---

### 💋 专属剧情演出：「吻我！」与「呕吐之吻」反制

催眠成功后选择每局仅限一次的 **「吻我！」**，触发黑场台词与专属接吻短片——醉酒比例较低的一方直接追平较高一方（上限至爆吐前 1 点），并且本局后续每次 **「呕吐之吻」** 都有一半概率触发定制反制短片，由双方平分玩家的正增醉量！

<table>
  <tr>
    <td width="50%" align="center">
      <img src="docs/media/kiss_me.gif" width="100%" alt="吻我专属演出 GIF"/>
      <br/><sub><b>「吻我！」专属演出</b>（醉酒比例追平，直接结算）</sub>
    </td>
    <td width="50%" align="center">
      <img src="docs/media/pukey_counter.gif" width="100%" alt="呕吐之吻反制演出 GIF"/>
      <br/><sub><b>「呕吐之吻」平分反制演出</b>（吻我后 50% 触发）</sub>
    </td>
  </tr>
</table>

---

### 👁️ 地狱模式心理战：偷看与「这杯我敢留」

地狱模式下，洗完杯后梵可以偷偷瞄一眼三杯原酒——界面会立刻亮起粉红提示眼与顶部氛围横幅，但**她嘴上说的是真话还是设局，全靠你自己猜**。更刺激的是，她还可以把一杯酒直接推到你面前发起 **「这杯我敢留」**：

- 你**直接喝别杯**（不出任何牌）→ **反锁成功！** 她必须当场喝下自己推出的那杯；
- 你**先出了任意牌** → 承诺作废，有 **30%** 概率触发「扫兴」（梵诡槽 +1）。

<table>
  <tr>
    <td width="58%" align="center">
      <img src="docs/media/showcase_peek.jpg" width="100%" alt="地狱模式女神偷看实机截图"/>
      <br/><sub>▲ 左上角偷看标识 + 顶部横幅提示 + AI 梵实时放话</sub>
    </td>
    <td width="42%" align="center">
      <img src="ue4ss_mod/TipsyGoddessMCP/assets/settings_dare.png" width="100%" alt="这杯我敢留横幅"/>
      <br/><sub><b>「这杯我敢留」</b>地狱限定推杯赌局</sub>
      <br/><br/>
      <img src="ue4ss_mod/TipsyGoddessMCP/assets/settings_trade.png" width="100%" alt="吧台交易横幅"/>
      <br/><sub><b>「吧台交易」</b>按 <code>B</code> 买台词 / 逼推杯 / 买闭眼</sub>
    </td>
  </tr>
</table>

---

### 🖥️ 原生菜单入口 & 游戏内实时聊天

不需要切屏改配置文件！标题界面直接多出原生风格的 **「模式与纯对战」** 按钮（对局中也可按 **`F5`** 随时呼出），按 **`T`** 直接向梵打字搭话——甚至可以选择 **「用催眠卡发送」** 施放台词催眠，用引号圈出想听她念的原话！

<p align="center">
  <img src="docs/media/showcase_title.jpg" width="88%" alt="游戏标题页原生融入「模式与纯对战」入口"/>
  <br/><sub>▲ 原生标题界面直接接入「模式与纯对战」，一键开启满级全卡纯对战或带着 AI 进剧情</sub>
</p>

---

## 🎲 新玩法速查

### 在酒桌上你能按什么键？

| 按键 / 时机 | 功能说明 |
| :--- | :--- |
| **`F5`** | 随时打开「模式与纯对战」菜单（切换原生/混沌/地狱、查看玩法图鉴、复制 MCP 地址、控制纯对战）。 |
| **`T`**（对局中） | 打开聊天框跟 AI 梵自由搭话；手牌阶段持有催眠卡时，可点 **「用催眠卡发送」** 施放台词催眠（普通聊天不耗卡）。 |
| **`H`** 或点击卡牌 | 打出「催眠」王牌卡（基础门槛 8 醉酒度，脑雾时 28；A/B/C 阶段基础成功率 `55% / 65% / 80%`，成功 `-10%`、失败 `+10%` 并得一张烂醉，范围 `[30%, 90%]`，换阶段重置）。 |
| **`B`**（确认酒组前 · 地狱） | 谈 **「这回合，不许偷看」**（本桌原本能偷看时开放，成交后换酒也必须闭眼；提前确认酒组自动免费撤单）。 |
| **`B`**（手牌阶段） | 发起 **吧台交易**（10 币起，每桌限开价 1 次，每局限成交 2 笔）：买她一句台词（引号内 1–20 字必须原话念出），地狱模式还能付费逼她推一杯！梵有 20 秒回应或还价一次，你有 15 秒决定。 |

### 催眠成功后的四选一

| 选项 | 效果 |
| :--- | :--- |
| **这回合你先选！** | 梵先挑一杯并**立刻亮出杯里的酒**，你再从剩下两杯中选。 |
| **选这个！** | 你直接为梵指定一杯，再选自己的酒（地狱模式正增醉量上限为梵酒量上限的 30%，向下取整）。 |
| **吻我！** *(每局一次)* | 醉酒比例较低的一方追平较高的一方（向上取整，最多至自身上限减 1），本桌直接结算；之后本局每次「呕吐之吻」一半概率全转给梵，一半双方平分。 |
| **你别喝了！** | 梵跳过饮酒、梵诡槽填满并在桌末自主提案；你未爆吐可得 **200 金币**。她会暴走到下一桌结束，并收走下一桌首次免费换酒。 |

> 完整数值、加浓保底、改签退款及边界细则见 [完整规则书](data/rules.md) 与 [玩法实现文档](docs/directive_system_design.md)。

---

## 🚀 三步安装开喝

**前置要求**：Windows + 正版 Steam《**PUKEY GODDESS SHOT TRICK**》+ [uv](https://docs.astral.sh/uv/)（Python 包管理器）。

### 第 1 步：克隆并部署 Mod

**先关闭游戏**，在仓库根目录打开 PowerShell 执行：

```powershell
uv sync --locked --extra dev --python 3.12

# 首次安装 RE-UE4SS 时执行（已装好的机器可跳过）
.\scripts\ue4ss_setup\install_ue4ss.ps1

# 部署 Lua 脚本、演出素材与游戏内后台启动器
.\scripts\ue4ss_setup\deploy_mod.ps1
```

> 💡 两个脚本会自动从 Steam 注册表与库目录探测游戏位置（也支持 `-GameRoot "<路径>"` 或环境变量 `TIPSY_GAME_ROOT` 手动指定）。下载 RE-UE4SS 如需代理或离线包，可传 `-Proxy "http://127.0.0.1:<端口>"` 或 `-ZipPath "<zip路径>"`。想一键关闭 Mod 可运行 `.\scripts\ue4ss_setup\deploy_mod.ps1 -Disable`。

### 第 2 步：在游戏内选择模式

1. 正常通过 Steam 启动游戏，在标题画面点击 **「模式与纯对战」**。
2. 在「游戏模式」中选择 **混沌**（推荐剧情互动）或 **地狱**（高强度读牌博弈）。
3. 想要直接满级全卡开打？点底部 **「开始纯对战」**；想要带着 AI 梵推剧情？直接返回标题点 **继续游戏 / 新游戏**。

### 第 3 步：接上你的 AI 客户端

在游戏内切到 **「连接与控制」**，一键复制席位地址并添加到任意支持 Streamable HTTP 的 MCP 客户端（如 Claude、Cursor、Codex、Antigravity 或自带 CLI）：

| 席位 | MCP Streamable HTTP 地址 | 默认人设 |
| :--- | :--- | :--- |
| 🍷 **梵 Femme Soule（女神）** | `http://127.0.0.1:47651/mcp/goddess` | [femme_soule_persona](data/persona_femme_soule.md) |
| 🃏 **Darling（玩家）** | `http://127.0.0.1:47651/mcp/player` | [darling_persona](data/persona_darling.md) |

- **自己玩**：只接 `/mcp/goddess`，让 AI 调用 `wait_for_turn` 即可坐上对面陪你喝！
- **双 AI 对战**：开启「由 AI 替我出手」，让两个独立客户端各接一个席位，各自循环调用 `wait_for_turn`。
- 连接正常与否可随时打开本机健康检查：`http://127.0.0.1:47651/health`（只有 AI 实际接管女神后，混沌/地狱新玩法才会生效）。

---

## 🛡️ 纯对战与剧情存档保护

纯对战模式支持满级 Lv.20、全饮品解锁、全酒诡卡 Lv.MAX 与无尽/固定血量配置，**进入前会自动备份并在退出后还原 `GameData.sav`**；若发生异常退出，下次启动会自动检测恢复文件并阻止覆盖剧情档。

| 项目 | 默认位置 |
| :--- | :--- |
| 游戏剧情存档 | `%USERPROFILE%\AppData\LocalLow\AllianceArts\PUKEY_GODDESS_SHOT_TRICK\GameData.sav` |
| 自动保护备份 | `%LOCALAPPDATA%\TipsyGoddessMCP\ipc\` 下的 `pb_save_guard_GameData.sav.bak` 与 `pb_save_guard_dirty.flag` |
| 后台服务日志 | `%LOCALAPPDATA%\TipsyGoddessMCP\server.log` |

> ⚠️ 尽管内置了存档保护机制，仍强烈建议首次安装 Mod 前**手动备份一份原版存档文件夹**。

---

## 🛠️ 开发者与命令行（高级用法）

<details>
<summary><b>📦 自定义配置、手动启动服务与快进模式</b></summary>

需要自定义超时、对局日志或纯对战数值时，将 [config.example.toml](config.example.toml) 复制为本机 `config.toml` 后重新运行 `deploy_mod.ps1`（移动仓库、更新 Lua 或正式素材后也需要关掉游戏重跑一次 `deploy_mod.ps1`）。

游戏托管的后台服务会随游戏自动启停，通常无需手动启动。如需手动调试或配合模拟器运行：

```powershell
.venv\Scripts\python.exe -m mcp_server
.venv\Scripts\python.exe -m mcp_server --pure-battle --hell --auto-exit-with-game
.venv\Scripts\python.exe -m mcp_server --pure-battle --hell --fast-forward
.venv\Scripts\python.exe -m mcp_server --stdio --seat goddess
```

- `--fast-forward` 用于双 AI 自动跑局，会跳过演出动画。
- `--match-log-dir <目录>` 可保存完整 JSONL 对局日志，配合 [AI 对局日志字幕工具](scripts/recording/README.md) 可把双方操作和台词直接合成双侧滚动 ASS 字幕到录屏中。
- 无游戏环境调试可运行内置模拟器：`.venv\Scripts\python.exe -m mcp_server.mock_game --ipc-dir .\tmp_ipc --max-candles 2`（服务侧同样传入 `--ipc-dir .\tmp_ipc`）。

</details>

<details>
<summary><b>🔧 MCP 工具清单与内置命令行客户端（tipsy-goddess-client）</b></summary>

| 类别 | 玩家席 `/mcp/player` | 女神席 `/mcp/goddess` |
| :--- | :--- | :--- |
| 通用 | `wait_for_turn`、`get_state`、`say_dialogue`、`release_seat` | 同左 |
| 原生行动 | `respond_drink_deal`、`play_trick_card`、`select_glass`、`respond_rule_proposal`、`choose_skill_item`、`discard_cards` | `select_glass`、`propose_rule`、`peek`、`pass_window` |
| 扩展玩法 | `play_hypnosis`、`choose_hypnosis_effect`、`offer_deal`、`respond_deal_counter` | `push_glass`、`respond_deal` |

双方均可读取资源 `game://rules` 与 `game://catalog`，按 `legal_actions` 确认当前合法操作；常规行动可附带 `dialogue` 与 `wait_next=true` 等待下一决策点，开价使用 `wait_response`。

**常驻命令行客户端示例**（玩家席用端口 `18765`，女神席把地址换成 `/goddess` 并用 `18766`）：

```powershell
.venv\Scripts\tipsy-goddess-client.exe --url http://127.0.0.1:47651/mcp/player --daemon --control-port 18765 --compact

# 在另一个 PowerShell 窗口调用
$client = '.venv\Scripts\tipsy-goddess-client.exe'
& $client --via-port 18765 --read-resource game://rules
& $client --via-port 18765 --tool wait_for_turn
& $client --via-port 18765 --tool get_state --no-compact

# PowerShell 5.1 传中文台词（避免命令行引号/编码转义问题）
@{text='干杯！'} | ConvertTo-Json -Compress | Set-Content -Encoding UTF8 .\dialogue.json
& $client --via-port 18765 --tool say_dialogue --args '@dialogue.json'

# 结束并释放席位
& $client --via-port 18765 --shutdown
```

在 UTF-8 Bash 下也可用 `--args -` 从标准输入读取 JSON，或用 `.venv\Scripts\python.exe -m mcp_server.mcp_client_cli --url http://127.0.0.1:47651/mcp/goddess --interactive` 启动 JSONL 交互会话。

</details>

<details>
<summary><b>🧪 自动化测试、项目目录与完整文档索引</b></summary>

```powershell
# Python 服务与双席位端到端测试
uv run --locked --extra dev python -m pytest -q

# Lua 5.4 离线回归（覆盖存档保护、手牌、UI、催眠/交易与真实文件 IPC 联调）
uv run --locked --extra dev python ue4ss_mod/TipsyGoddessMCP/verify_offline.py
```

| 目录 / 文档 | 说明 |
| :--- | :--- |
| [ue4ss_mod/TipsyGoddessMCP/Scripts/](ue4ss_mod/TipsyGoddessMCP/Scripts/) | RE-UE4SS Lua 桥接、原生 UI 注入与玩法结算（参数见 [config.lua](ue4ss_mod/TipsyGoddessMCP/Scripts/config.lua)） |
| [ue4ss_mod/TipsyGoddessMCP/assets/](ue4ss_mod/TipsyGoddessMCP/assets/) | 运行时正式图像与五段演出视频（替换规范见 [演出说明](docs/hypnosis_animation_brief.md)） |
| [mcp_server/](mcp_server/) | 双席位 Streamable HTTP/stdio MCP 服务、战争迷雾过滤、配音解析与模拟器 |
| [data/](data/) | 提供给模型的 [规则书](data/rules.md)、双方人设、本地化目录与语音索引 |
| [docs/](docs/README.md) | [协议 v1.2](docs/protocol.md)、[玩法设计](docs/directive_system_design.md)、[语音索引](docs/voice_inventory.md)、[UE 反射映射](docs/reflection/game_api_map.md) |
| [scripts/](scripts/) | [UE4SS 安装部署](scripts/ue4ss_setup/README.md)、[OBS 录屏与双侧 AI 字幕](scripts/recording/README.md)、语音目录重建 |

</details>

---

## ⚖️ 版权、许可与免责声明

- **仅限非商业用途**：本项目原创代码与文档采用 [非商业开源许可](LICENSE)，禁止任何形式的商业使用；再分发时须保留本许可与 [第三方与版权说明](THIRD_PARTY_NOTICES.md)。
- **游戏版权归属**：本仓库**不含游戏本体**，运行须自行拥有 Steam 正版《PUKEY GODDESS SHOT TRICK》。游戏角色、原版语音、原版立绘与商标等全部知识产权均归游戏原版权方（Alliance Arts 及原开发团队）所有；模组随附的二创演出与图素仅供非商业 Mod 使用，底层素材所有权仍归游戏版权方。
- **风险自担（AS IS）**：本模组按“现状”提供，不附带任何明示或默示担保。使用本模组可能带来的游戏崩溃、存档损坏或任何其他损失均由使用者自行承担，作者不承担任何责任。
