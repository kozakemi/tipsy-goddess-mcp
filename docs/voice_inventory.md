# 梵·醺儿原版语音清点（Voice Inventory）

> 数据来源：直接解析正版游戏 `PUKEY_GODDESS_SHOT_TRICK-Windows.utoc` 的 IoStore 目录索引（未加密，flags=9），并结合本机通过 `BacchusProbe` 导出的 `docs/reflection/runtime_localization_dump.json`（`Battle` 表，不随开源仓库分发）生成。
> 重建：`python scripts/voice_inventory/build_voice_catalog.py "<GameRoot>/PUKEY_GODDESS_SHOT_TRICK/Content/Paks/PUKEY_GODDESS_SHOT_TRICK-Windows.utoc"` → 生成 [`data/voice_battle_lines.tsv`](../data/voice_battle_lines.tsv)。

## 1. 总量

资源路径：`/Game/Bacchus/Audio/Voice/<名称>`（每条 = `.uasset` + `.ubulk`），共 **709 条**。

| 前缀 | 数量 | 内容 | 文本 |
| :--- | ---: | :--- | :--- |
| `BATTLE_*` | 236 | 拼酒对局中的台词与语气音 | ✅ 全部有中/日/英文本 |
| `BAR_*` | 233 | 吧台闲聊（`BAR_TALK_PHASE000..030_*`、`BAR_TALK_CHALLENGE_*`）、开局/下一局 | ❌ 不在本地化表里（在 ChobiScript 剧本资产中） |
| `EVE_*` | 178 | 剧情事件 | ❌ 同上 |
| `PAST_*` | 26 | 回忆剧情 | ❌ |
| `SYS_*` | 20 | 标题/设置/继续/退出 | ❌ |
| `END_*` / `EPILOGUE_*` | 16 | 结局 | ❌ |

对 AI 对战有用的主要是 `BATTLE_*`；`BAR_TALK_*`（约 110 条闲聊）以后可在运行时从剧本资产里补文本。

## 2. 战斗语音分类（236 条）

`stage` 由文件名中的 `PHASE000/010 → A`、`020/030 → B`、`040 → C` 映射，对应醉酒阶段 `intoxication_stage`。

| category | 数量 | 触发时机（trigger） | 例句 |
| :--- | ---: | :--- | :--- |
| `rule_announce` | 47 | 女神发动梵诡 `propose_rule:<规则ID>` | 三倍：「一起享受3倍的快乐吧！」 |
| `deal_present` | 46 | 摆出本回合酒组 | 「你想死在哪一杯里？」 |
| `card_reaction` | 45 | 玩家打出酒诡卡 `player_trick:<卡ID>` | 查验：「烧得很旺吧？」 |
| `toast` | 18 | 干杯 | A「敬爱情与命运。」→ C「敬你的死亡，亲爱的！！」 |
| `deal_reroll` | 14 | 玩家花币「更改」酒组 | C「真是个胆小鬼。」「选什么都是地狱。」 |
| `deal_accept` | 14 | 玩家确认酒组 | 「不会后悔？」 |
| `taunt_trick` | 12 | 玩家回合、手里有牌 | 「越是伤风败俗，我就越〜喜欢呢。」 |
| `drink_strong` | 11 | 女神喝到烈酒 | 「带劲〜！」「美酒万岁！！」 |
| `goddess_bust` | 10 | 女神爆吐（玩家胜） | 「呕……呕……」「我认输……」 |
| `drink_weak` | 8 | 女神喝到低度酒/水 | 「是水吗？」「一般般嘛。」 |
| `deal_prompt` | 6 | 请玩家先选 | 「来吧亲爱的，你可以先选哦。」 |
| `draw` | 5 | 双爆平局 | 「不行。不行不行不行……必须再陪我玩一局哦」 |

醉酒阶段分布：A 68 / B 26 / C 44 / 不分阶段 97 / 特殊 1。

### 2.1 纯语气音（26 条，可配任意 AI 台词）

`nonverbal=yes`：嘻嘻 / 嘻嘻嘻 / 嘻嘻嘻嘻嘻 / 嗯——！ / 嗯～？ / 嗯…… / 唔～ / 啊～ / 啊——？ / 唔——？ / 啊哈哈哈！！ / 啊哈哈哈哈！！ / 哈哈哈哈！！ / 嘻嘻。啊哈哈哈哈！ / 耶！ / 耶——！ / 嗨哟嗨哟！ / 锵锵——！ / 喝〜〜〜！！ / 呕……呕…… / 呕…… / 哕…… / 呃……！！ / 呃噗……！！ / 呜……！！ / 呃啊啊……！！

覆盖了笑（三档）、疑惑、失望、欢呼、干呕/爆吐，足够给大部分 AI 台词配“语气”。

### 2.2 梵诡宣告 ↔ 规则 ID（每条规则 2 句）

| 文件代号 | 规则 | | 文件代号 | 规则 |
| :--- | :--- | --- | :--- | :--- |
| `DOUBLE` | 0001 双倍 | | `FOG` | 0009 脑雾 |
| `TRIPLE` | 0002 三倍 | | `ARMAGEDDON` | 0011 末日决战 |
| `CHASER` | 0003 酒后水 | | `LIMIT` | 0012 限制 |
| `SPIRYTUS` | 0004 地狱生命之水 | | `DECREE` | 0013 恶魔谕令 |
| `ASTARQUIL` | 0006 阿斯塔龙舌兰 | | `LAST` | 0014 终杯宣告 |
| `CHAOS` | 0007 混沌诡计 | | `HANGOVER` | 0015 宿醉 |
| `SUDDENDEATH` | 0008 殊死一搏 | | `BLESS` | 0017 梵的祝福 |
| | | | `NG` | 0018 禁止 |
| | | | `TAX` | 0019 诡计税 |

另有 `COMBO`（10 句，通用发动台词）、`FIRST`（1 句，首次发动梵诡）、`BLIND` / `SEVEN`（各 2 句，可能对应未启用的 0005/0010/0016，未确认）。**16 条启用规则全部有专属语音。**

### 2.3 玩家酒诡卡反应 ↔ 卡 ID（每张 4 句）

`CHECK` 0001 查验 · `TWOHAND` 0002 双杯双饮 · `COOLDOWN` 0003 冷静 · `DEMONBLESSING` 0004 恶魔的祝福 · `MADNESSBELL` 0005 错乱之钟 · `BREAKTHROUGH` 0006 碎杯破局 · `DOPING` 0007 兴奋剂 · `HEAVENHELL` 0008 天堂地狱 · `PUKEYKISS` 0009 呕吐之吻（9 句，含被强吻的慌乱反应）· `RESETSHOT` 0010 重置一饮。

## 3. MCP 运行时配音解析（`mcp_server/voice_catalog.py`）

当 `config.toml` 中 `voice.enabled = true` 时，服务端会为女神席位的每次发言按 4 级优先级解析原版资源路径（`/Game/Bacchus/Audio/Voice/<名称>`），交由 Lua 端通过原版音频通道播放：

1. **显式指定（`explicit`）**：工具调用传入了合法 `voice_id` 时直接使用。
2. **台词原文命中（`dialogue_match`）**：AI 台词包含官方原版配音台词时自动匹配该句（排除原生卡牌演出独占语音，避免误触发原生剧情动画）。
3. **事件专属（`event`）**：如 `propose_rule` 对应 `rule_announce`、`peek` 对应 `deal_present` 等。
4. **阶段语气音兜底（`nonverbal_fallback`）**：按当前醉酒阶段（A / B / C）从 26 条纯语气音中随机匹配一条。
