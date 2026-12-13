# AI 对局日志字幕

[make_ai_log.py](make_ai_log.py) 把一局对战做成 `ai_log.ass`。左下角显示玩家，右下角显示女神。两个圆角面板各保留最多 8 行，最近 3 行高亮，较早的记录按整条移出。字幕以 1920×1080 为设计尺寸，使用微软雅黑和 Consolas。

## 生成字幕

在仓库根目录用 PowerShell 运行。生成字幕只用 Python 标准库。下面的路径来自本地实录，日志与视频不随仓库分发。

```powershell
$base = 'match_logs/live_record'
$match = "$base/session_01/match_001.jsonl"
$rec = "$base/session_01/recording"
.venv\Scripts\python.exe scripts/recording/make_ai_log.py $match --meta "$rec/recording_meta.json"
```

- 对局文件用 Mod 的 `match_*.jsonl`，可在启动服务时通过 `--match-log-dir` 指定保存目录。`public.jsonl` 是状态采样，缺少完整的操作和台词。
- [obs_recorder.py](obs_recorder.py) 保存的 `recording_meta.json` 提供录屏起点。手动录制时用 `--start 1700000000.0` 替代 `--meta`，填入对应原片第一帧的 Unix 时间戳，单位为秒。
- 仅用对局文件就能显示双方带台词的操作、女神偷看提示和揭杯结果。偷看时不会展示杯中内容。喝酒结果取自终局记录，在对应轮次揭杯 1.5 秒后显示。没有终局记录时省略喝酒结果。

## 新玩法与效果说明

只要 Mod 在对局文件中写入 `directive_event`，面板就会按事件时间显示公开的中文说明。催眠成功或失败、效果选择、推杯与敢留、开价与还价、成交金额、暴走、退款和查验额外揭杯都不需要 Pi 日志。字幕从当局日志读取事件描述和结算数值。

- **加浓保底**。揭杯先显示酒名和酒度，结算触发保底才在女神侧显示原增量和实际增量。例如「撒旦伏特加（酒度 5）」和「醉意原本 +5 → 实际 +8」。保底值取自当局的 `hard_floor_applied`，不会把所有酒度 5 的杯子都按 8 点计算。
- **吧台交易**。开价时显示买台词、推杯或闭眼的请求和出价，还价由女神侧显示，成交时显示实付金额。拒绝、超时和撤单显示「未扣币」。付费推杯成交后若梵未推杯，按 `dare_resolved` 中记录的退款数额显示。

「吻我」会列出醉意发生变化的一方及变化前后的数值。「呕吐之吻」会显示双方实际分摊的点数。「选这个」触发封顶时会列出原值和封顶值。饮酒保底、封顶和转移有对应揭杯记录时，最早在揭杯 1.5 秒后显示，避免提前透露酒度。

## 加入 Pi 玩家的操作细节

将同一局的玩家事件文件一起传给 `--player-events`，包括中断续跑的各段。工具读取调用参数和玩家可见的状态，补上牌名、目标杯、查验结果和规则选择。打出酒诡卡时，若手牌快照含有 `description`，面板会显示这段说明，超过 5 行会截短。面板只展示游戏操作、可见结果和对局台词，不读取模型思维链。

```powershell
$base = 'match_logs/live_record'
$rec = "$base/session_01/recording"
$match = "$base/session_01/match_001.jsonl"
$events = (Get-ChildItem -LiteralPath "$rec/player_events" -Filter '*_events.jsonl').FullName
.venv\Scripts\python.exe scripts/recording/make_ai_log.py $match `
    --meta "$rec/recording_meta.json" --player-events $events `
    --player 'Player AI · 玩家' --goddess 'Goddess AI · 女神' `
    --out-dir "$rec/overlay"
```

## 合成与剪辑

用支持 ASS 的播放器加载字幕预览。要直接生成带面板的视频，在上面的命令末尾加上 `--video "$rec/recording.mp4"`。需要 PATH 中有支持 libass 和 libx264 的 FFmpeg，原音轨直接复制到 MP4。

工具会更新输出目录的 `ai_log.ass`，生成视频时拒绝覆盖已有的 `ai_log.mp4`。省略 `--out-dir` 时输出到元数据所在目录，使用 `--start` 时输出到对局日志所在目录。

**先按原片时间合成，再剪掉等待段。** 如果在剪辑脚本中分段渲染，将片段时间恢复到原片时间后再叠字幕。例如从原片第 280 秒截取的片段，已将时间归零时，在字幕目录下使用滤镜 `setpts=PTS+280/TB,ass=ai_log.ass,setpts=PTS-STARTPTS`。
