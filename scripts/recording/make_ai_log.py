"""Generate rolling player and goddess ASS panels on the source recording timeline."""

import argparse
from collections import Counter, defaultdict
from dataclasses import dataclass
import json
import math
from pathlib import Path
import subprocess


POSITIONS = {"left": "左", "center": "中", "right": "右"}
COLORS = {"player": "&H00B0C85E&", "goddess": "&H005E87E8&"}
MAX_ROWS = 8
REVEAL_DELAY = 1.5
DRINK_EFFECTS = {"hard_floor_applied", "force_glass_capped", "pukey_kiss_adjusted"}
DEAL_NAMES = {"dialogue": "台词", "dare": "推杯", "no_peek": "闭眼"}
ASS_HEADER = """[Script Info]
ScriptType: v4.00+
PlayResX: 1920
PlayResY: 1080
WrapStyle: 2
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Log,Microsoft YaHei,24,&H00FFFFFF,&H00FFFFFF,&H00000000,&H00000000,0,0,0,0,100,100,0,0,1,0,0,7,0,0,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""


@dataclass
class Entry:
    ts: float
    rows: list[tuple[str, str]]


def records(path: Path):
    with path.open(encoding="utf-8-sig") as stream:
        for number, line in enumerate(stream, 1):
            try:
                record = json.loads(line)
            except json.JSONDecodeError as exc:
                raise ValueError(f"{path}:{number} 不是有效的 JSON") from exc
            if not isinstance(record, dict):
                raise ValueError(f"{path}:{number} 需要 JSON 对象，请使用 Mod 对局日志或 Pi 事件日志")
            yield record


def plain(text: str) -> str:
    # Prevent dialogue from inserting ASS override blocks or explicit line breaks.
    return " ".join(text.splitlines()).translate(str.maketrans("{}\\", "｛｝＼"))


def quote(text: str) -> list[tuple[str, str]]:
    text = plain(text)
    if len(text) > 30:
        text = text[:29] + "…"
    if len(text) <= 15:
        return [("quote", f"「{text}」")]
    return [("quote", "「" + text[:15]), ("quote", text[15:] + "」")]


def command(name: str, detail: str = "") -> tuple[str, str]:
    return "command", name + ("  " + detail if detail else "")


def description(text: str) -> list[tuple[str, str]]:
    """Leave space for the action and a two-line quote in the same entry."""
    text = plain(text).strip()
    rows = []
    while text and len(rows) < MAX_ROWS - 3:
        # A row fits about 18 Chinese characters. Prefer breaking between clauses.
        units = 0
        boundary = 0
        for i, char in enumerate(text):
            units += 1 if char.isascii() else 2
            if units > 36:
                cut = boundary or (i + 1 if char in "，。！？；）」】" else i)
                break
            if units >= 14 and char in "，。！？；：—":
                boundary = i + 1
        else:
            cut = len(text)
        rows.append(("result", text[:cut].rstrip()))
        text = text[cut:].lstrip()
    if text:
        rows[-1] = ("result", rows[-1][1][:-1] + "…")
    return rows


def directive_rows(event):
    """Use the Mod's public wording. Only supplement it with visible game values."""
    kind = event["event_type"]
    data = event["data"]
    summary = event["summary"]
    if kind == "hard_floor_applied":
        return [
            ("result", f"加浓保底 · 梵喝这杯至少 {data['floor']:+}"),
            ("result", f"醉意原本 {data['raw_gain']:+} → 实际 {data['final_gain']:+}"),
        ]
    if kind == "deal_offered":
        item = data["kind"]
        rows = [("result", f"{DEAL_NAMES[item]}交易 · 玩家开价 {data['price']} 币")]
        if item == "dialogue":
            rows.extend(description(f"想听「{data['text']}」"))
        elif item == "dare":
            rows.append(("result", "请梵自己挑一杯推过来"))
        elif item == "no_peek":
            rows.append(("result", "这桌不许梵偷看"))
        return rows
    if kind == "deal_countered":
        summary = f"梵还价 {data['counter_price']} 币"
    elif kind == "deal_accepted":
        summary = f"{DEAL_NAMES[data['kind']]}成交 · 玩家支付 {data['price']} 币"
    elif kind == "deal_rejected":
        reason = "玩家拒绝还价" if event["actor"] == "player" else "梵拒绝开价"
        summary = f"{reason} · 未扣币"
    elif kind == "deal_expired":
        summary = "交易超时 · 未扣币"
    elif kind == "deal_cancelled":
        summary = "交易撤单 · 未扣币"
    elif kind == "dare_resolved" and data.get("refund"):
        summary = f"推杯未完成 · 退还玩家 {data['refund']} 币"
    elif kind == "force_glass_capped":
        # The in-game quip says "half" even when the actual cap differs.
        summary = f"指定酒杯 · 梵的增醉封顶 +{data['raw_gain']} → +{data['capped_gain']}"
    elif kind == "pukey_kiss_adjusted":
        outcome = "平分" if data["outcome"] == "split" else "全部转移"
        summary = f"呕吐之吻 · {outcome}，玩家 {data['player_gain']:+}，梵 {data['goddess_gain']:+}"
    rows = description(summary)
    if kind == "kiss_sync_applied":
        for seat, label in (("player", "玩家"), ("goddess", "梵")):
            before, after = data[f"{seat}_before"], data[f"{seat}_after"]
            if before != after:
                rows.append(("result", f"{label}的醉意 {before} → {after}"))
    return rows


def player_action(name, args, state, call_id, targets):
    positions = {g["index"]: POSITIONS[g["position"]] for g in state.get("glasses", []) if "position" in g}
    decision = args.get("decision")
    if name == "respond_drink_deal":
        return [command(name, "确认这组酒" if decision == "confirm" else "换一组酒")]
    if name == "select_glass":
        index = args["glass_index"]
        return [command(name, positions.get(index, f"#{index}"))]
    if name == "play_trick_card":
        cards = {c["index"]: c for c in state.get("player", {}).get("hand", [])}
        index = args["card_index"]
        card = cards.get(index, {})
        detail = card.get("name", f"#{index}")
        target = args.get("target_glass")
        if target is not None:
            if detail in {"查验", "恶魔的祝福"}:
                targets[call_id] = target
            detail += " → " + positions.get(target, f"#{target}")
        rows = [command(name, detail)]
        if card.get("description"):
            rows.extend(description(card["description"]))
        return rows
    if name == "respond_rule_proposal":
        rule = state["goddess"]["pending_rule_proposal"]["name"]
        verb = {"accept": "接受", "reject": "否决", "reroll": "换掉"}[decision]
        cost = "" if decision == "accept" else f"  -{state['table']['rule_change_cost']}币"
        return [command(name), ("result", f"{verb}「{rule}」{cost}")]
    if name in {"say_dialogue", "choose_skill_item", "discard_cards", "play_hypnosis",
                "choose_hypnosis_effect", "offer_deal", "respond_deal_counter"}:
        return [command(name)]
    return []


def visible_result(state, target):
    for glass in state["glasses"]:
        if glass["index"] != target or not glass["known"]:
            continue
        pos = POSITIONS[glass["position"]] if "position" in glass else f"#{target}"
        detail = f"= {pos}：{glass['drink_name']} {glass['effective_abv']}"
        for modifier in glass.get("modifiers", []):
            if modifier.startswith("multiplier_x"):
                detail += f"（×{modifier.removeprefix('multiplier_x')}）"
        return detail


def read_player(path, match_id, entries, rules, spoken):
    """Use Pi's player-visible snapshots, never its free-form model responses."""
    state = {}
    targets = {}
    for event in records(path):
        if event["type"] != "message_end":
            continue
        message = event["message"]
        if message["role"] not in {"assistant", "toolResult"}:
            continue
        ts = message["timestamp"] / 1000
        for part in message["content"]:
            if part["type"] == "toolCall":
                name = part["name"].split("__")[-1]
                args = part["arguments"]
                rows = player_action(name, args, state, part["id"], targets)
                if not rows:
                    continue
                if args.get("dialogue"):
                    text = args["dialogue"].strip()
                    spoken[name, text] += 1
                    rows.extend(quote(text))
                entries.append(Entry(ts, rows))
            elif message["role"] == "toolResult" and part["type"] == "text":
                if message["isError"] or not part["text"].lstrip().startswith("{"):
                    continue
                result = json.loads(part["text"])
                snapshot = (result.get("next_turn") or result).get("state")
                if not snapshot:
                    continue
                game = snapshot["game"]
                if game["match_id"] != match_id or snapshot["perspective"] != "player" or snapshot["omniscient_debug"]:
                    raise ValueError(f"{path} 需要同一局的非全知玩家日志")
                state = snapshot
                proposal = state["goddess"].get("pending_rule_proposal")
                if proposal:
                    rules.setdefault((game["round_number"], game["turn_number"]), proposal["name"])
                target = targets.pop(message["toolCallId"], None)
                if target is not None:
                    detail = visible_result(state, target)
                    if detail:
                        entries.append(Entry(ts, [("result", detail)]))


def collect(match_path: Path, player_paths: list[Path]):
    events = list(records(match_path))
    if not events or not events[0].get("match_id"):
        raise ValueError("请传入 Mod 生成的单局 match_*.jsonl")
    match_id = events[0]["match_id"]
    if any(event["match_id"] != match_id for event in events):
        raise ValueError("一次只能处理一局对战")
    panels = {"player": [], "goddess": []}
    rules = {}
    spoken = Counter()
    for path in player_paths:
        read_player(path, match_id, panels["player"], rules, spoken)

    # Drink histories are only available at match end. Never render peeked_glasses.
    drinks = defaultdict(list)
    reveal_times = {}
    for event in events:
        if event["kind"] == "cheer_reveal":
            reveal_times.setdefault((event["round"], event["turn"]), event["ts"] + REVEAL_DELAY)
        elif event["kind"] == "match_ended":
            for seat in panels:
                for drink in event[f"{seat}_drink_history"]:
                    drinks[drink["round"], drink["turn"]].append((seat, drink))
    for event in events:
        kind = event["kind"]
        if kind == "goddess_peeked":
            panels["goddess"].append(Entry(event["ts"], [command("peek()", "偷看了酒杯")]))
        elif kind == "directive_event":
            effect = event["event_type"]
            seat = event["actor"]
            if seat is None:
                seat = "goddess" if effect in {"hard_floor_applied", "dare_resolved"} else "player"
            ts = event["ts"]
            if effect in DRINK_EFFECTS:
                ts = max(ts, reveal_times.get((event["round"], event["turn"]), ts))
            panels[seat].append(Entry(ts, directive_rows(event)))
        elif kind == "dialogue":
            seat, action, text = event["seat"], event["action"], event["text"]
            if seat == "player" and spoken[action, text]:
                spoken[action, text] -= 1
                continue
            rows = [command(action)]
            if action == "propose_rule":
                rule = rules.get((event["round"], event["turn"]))
                if rule:
                    rows.append(("result", f"提出梵诡「{rule}」"))
            panels[seat].append(Entry(event["ts"], rows + quote(text)))
        elif kind == "cheer_reveal":
            for seat, drink in drinks.pop((event["round"], event["turn"]), []):
                # Drink history reports the glass strength, before settlement modifiers.
                text = f"= 喝下 {drink['drink_name']}（酒度 {drink['abv']}）"
                panels[seat].append(Entry(event["ts"] + REVEAL_DELAY, [("result", text)]))
    return panels


def ass_time(cs: int) -> str:
    minutes, rest = divmod(cs, 6000)
    return f"{minutes // 60}:{minutes % 60:02d}:{rest // 100:02d}.{rest % 100:02d}"


def subtitle(layer, start, end, text):
    return f"Dialogue: {layer},{ass_time(start)},{ass_time(end)},Log,,0,0,0,,{text}"


def render_rows(rows, color):
    lines = []
    for i, (kind, text) in enumerate(rows):
        newest = i >= len(rows) - 3
        if kind == "command":
            ink = "&H00FFFFFF&" if newest else "&H00A0A0A0&"
            name, _, detail = text.partition("  ")
            line = rf"{{\fnConsolas\c{color}}}›{{\c{ink}}} {plain(name)}"
            if detail:
                line += r"  {\fnMicrosoft YaHei}" + plain(detail)
        else:
            if kind == "result":
                ink = "&H0066E0FF&" if newest else "&H007A9AA8&"
            else:
                ink = "&H00D8D8D8&" if newest else "&H00808080&"
            line = rf"{{\fnMicrosoft YaHei\c{ink}}}  {plain(text)}"
        lines.append(line)
    return r"\N".join(lines)


def panel_lines(seat, title, entries, start, end):
    x = 18 if seat == "player" else 1462
    color = COLORS[seat]
    # Original 440 x 300 panel with 22 px rounded corners, in 1920 x 1080 coordinates.
    shape = (
        rf"{{\an7\pos({x},758)\p1\bord2\shad0\1c&H120A0E&\3c{color}\3a&H50&}}"
        "m 22 0 l 418 0 b 430 0 440 10 440 22 l 440 278 b 440 290 430 300 418 300 "
        r"l 22 300 b 10 300 0 290 0 278 l 0 22 b 0 10 10 0 22 0{\p0}"
    )
    yield subtitle(0, 0, end, shape)
    yield subtitle(2, 0, end, rf"{{\an7\pos({x+18},770)\b1\fs25\c{color}}}" + plain(title))

    # Group simultaneous updates before emitting a frame. Drop whole entries when scrolling.
    updates = defaultdict(list)
    for entry in sorted(entries, key=lambda e: e.ts):
        cs = max(0, round((entry.ts - start) * 100))
        if cs < end:
            updates[cs].append(entry.rows)
    history = []
    times = [*updates, end]
    for first, last in zip(times, times[1:]):
        history.extend(updates[first])
        while sum(map(len, history)) > MAX_ROWS:
            history.pop(0)
        rows = [row for group in history for row in group]
        body = rf"{{\an7\pos({x+18},812)}}" + render_rows(rows, color)
        yield subtitle(1, first, last, body)


def main():
    parser = argparse.ArgumentParser(description="将酒诡对局日志做成左右滚动的 ASS 字幕，可选压入原始录屏。")
    parser.add_argument("match", type=Path, help="Mod 对局日志 match_*.jsonl")
    sync = parser.add_mutually_exclusive_group(required=True)
    sync.add_argument("--meta", type=Path, help="obs_recorder.py 生成的 recording_meta.json")
    sync.add_argument("--start", type=float, help="录屏起点的 Unix 时间戳（秒）")
    parser.add_argument("--player-events", nargs="+", type=Path, default=[], help="Pi 玩家 *_events.jsonl，可传多段")
    parser.add_argument("--player", default="玩家", help="左侧面板标题")
    parser.add_argument("--goddess", default="女神", help="右侧面板标题")
    parser.add_argument("--out-dir", type=Path, help="输出目录，默认与录屏元数据或对局日志同目录")
    parser.add_argument("--video", type=Path, help="用 FFmpeg 将面板压入指定视频，另存为 ai_log.mp4")
    args = parser.parse_args()

    try:
        start = args.start
        end = 3_599_999  # ASS 9:59:59.99 when no recording end was provided
        if args.meta:
            meta = json.loads(args.meta.read_text(encoding="utf-8-sig"))
            start = meta["record_start_wall_ts"]
            if "record_end_wall_ts" in meta:
                end = round((meta["record_end_wall_ts"] - start) * 100)
        if not math.isfinite(start) or end <= 0:
            parser.error("录屏时间无效")
        panels = collect(args.match, args.player_events)
        if not any(start <= e.ts < start + end / 100 for entries in panels.values() for e in entries):
            parser.error("录屏时间内没有可展示的事件，请检查录屏起点和对局日志")

        lines = [ASS_HEADER]
        for seat, title in (("player", args.player), ("goddess", args.goddess)):
            lines.extend(panel_lines(seat, title, panels[seat], start, end))
        out = args.out_dir or (args.meta or args.match).parent
        out.mkdir(parents=True, exist_ok=True)
        subtitles = out / "ai_log.ass"
        subtitles.write_text("\n".join(lines) + "\n", encoding="utf-8-sig")
        print(f"{subtitles}  玩家 {len(panels['player'])} 条，女神 {len(panels['goddess'])} 条")
        if args.video:
            subprocess.run(
                ["ffmpeg", "-hide_banner", "-n", "-i", str(args.video.resolve()),
                 "-vf", "ass=ai_log.ass", "-c:v", "libx264", "-preset", "fast", "-crf", "18",
                 "-c:a", "copy", "ai_log.mp4"],
                cwd=out, check=True,
            )
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        parser.error(str(exc))
    except KeyError as exc:
        parser.error(f"输入数据缺少字段或包含未知值 {exc}")


if __name__ == "__main__":
    main()
