import json
import sys

import pytest

from scripts.recording import make_ai_log


def write_match(path, events):
    path.write_text(
        "".join(json.dumps({"match_id": "game", **event}) + "\n" for event in events),
        encoding="utf-8",
    )


def test_ass_sync_and_reveals(tmp_path, monkeypatch):
    match = tmp_path / "match_1.jsonl"
    meta = tmp_path / "recording_meta.json"
    meta.write_text('{"record_start_wall_ts": 100, "record_end_wall_ts": 110}')
    reveal = {"kind": "cheer_reveal", "turn": 0}
    write_match(match, [
        {"kind": "goddess_peeked", "ts": 101, "peeked_glasses": [{"drink_name": "不能公开"}]},
        {"kind": "dialogue", "ts": 102, "seat": "player", "action": "select_glass",
         "text": "我选左边。"},
        {**reveal, "round": 1, "ts": 103},
        {**reveal, "round": 2, "ts": 106},
        {**reveal, "round": 2, "ts": 106.1},
        {"kind": "match_ended", "ts": 109, "player_drink_history": [],
         "goddess_drink_history": [{"round": 2, "turn": 0, "drink_name": "梅酒", "abv": 5}]},
    ])
    monkeypatch.setattr(sys, "argv", ["make_ai_log", str(match), "--meta", str(meta)])
    make_ai_log.main()
    ass = (tmp_path / "ai_log.ass").read_text(encoding="utf-8-sig")
    assert "不能公开" not in ass
    assert "偷看了酒杯" in ass and "我选左边。" in ass
    assert ass.count("喝下 梅酒") == 1
    assert "0:00:07.50,0:00:10.00" in next(line for line in ass.splitlines() if "喝下 梅酒" in line)


def test_pi_dialogue_is_shown_once_and_only_as_text(tmp_path, monkeypatch):
    match = tmp_path / "match_1.jsonl"
    pi = tmp_path / "player.jsonl"
    text = r"左边{\pos(0,0)}\N"
    write_match(match, [
        {"kind": "dialogue", "ts": 102, "seat": "player", "action": "select_glass", "text": text},
    ])
    message = {
        "role": "assistant", "timestamp": 101250,
        "content": [
            {"type": "text", "text": "不展示的回复"},
            {"type": "toolCall", "id": "a", "name": "mcp__tipsy_player__select_glass",
             "arguments": {"glass_index": 0, "dialogue": text}},
        ],
    }
    pi.write_text(json.dumps({"type": "message_end", "message": message}))
    monkeypatch.setattr(sys, "argv", ["make_ai_log", str(match), "--start", "100", "--player-events", str(pi)])
    make_ai_log.main()
    ass = (tmp_path / "ai_log.ass").read_text(encoding="utf-8-sig")
    assert "0:00:01.25" in ass
    assert ass.count("左边") == 1
    assert "不展示的回复" not in ass and r"{\pos(0,0)}" not in ass


@pytest.mark.parametrize("match_id,omniscient", [("another", False), ("game", True)])
def test_reject_unrelated_or_omniscient_snapshot(tmp_path, match_id, omniscient):
    match = tmp_path / "match_1.jsonl"
    pi = tmp_path / "player.jsonl"
    write_match(match, [{"kind": "goddess_peeked", "ts": 101}])
    state = {"game": {"match_id": match_id}, "perspective": "player", "omniscient_debug": omniscient}
    message = {
        "role": "toolResult", "timestamp": 101000, "isError": False,
        "content": [{"type": "text", "text": json.dumps({"state": state})}],
    }
    pi.write_text(json.dumps({"type": "message_end", "message": message}))
    with pytest.raises(ValueError, match="同一局的非全知玩家日志"):
        make_ai_log.collect(match, [pi])


def test_public_effects_share_a_timestamp_and_keep_private_data_out(tmp_path):
    match = tmp_path / "match_1.jsonl"
    event = {"kind": "directive_event", "ts": 105, "actor": "player", "data": {}}
    write_match(match, [
        {**event, "event_type": "deal_countered", "actor": "goddess", "summary": "梵还价。",
         "data": {"counter_price": 40}},
        {**event, "event_type": "hypnosis_effect_chosen", "summary": "催眠生效：吻我！"},
        {**event, "event_type": "kiss_sync_applied", "summary": "一吻之后，两人的醉意看齐了。",
         "data": {"player_before": 53, "player_after": 53, "goddess_before": 26, "goddess_after": 231}},
        {**event, "event_type": "hypnosis_chance_reset", "actor": None,
         "summary": "梵进入 C 阶段，催眠成功率重置为 80%。", "data": {"roll": 0.123456}},
    ])
    panels = make_ai_log.collect(match, [])
    player = list(make_ai_log.panel_lines("player", "玩家", panels["player"], 100, 1000))[-1]
    goddess = list(make_ai_log.panel_lines("goddess", "女神", panels["goddess"], 100, 1000))[-1]
    assert "梵还价 40 币" in goddess and "还价" not in player
    assert "催眠生效：吻我" in player and "梵的醉意 26 → 231" in player
    assert "催眠成功率重置为 80%" in player and "0.123456" not in player


def test_drink_effects_wait_for_reveal_and_use_actual_amounts(tmp_path):
    match = tmp_path / "match_1.jsonl"
    event = {"kind": "directive_event", "round": 1, "turn": 2, "ts": 103, "summary": "结算", "data": {}}
    write_match(match, [
        {**event, "event_type": "force_glass_capped", "actor": "goddess",
         "data": {"raw_gain": 81, "capped_gain": 75}},
        {**event, "event_type": "pukey_kiss_adjusted", "actor": "player",
         "data": {"outcome": "split", "player_gain": 13, "goddess_gain": 12}},
        {"kind": "cheer_reveal", "ts": 104, "round": 1, "turn": 2},
    ])
    panels = make_ai_log.collect(match, [])
    for seat, expected in (("player", "玩家 +13，梵 +12"), ("goddess", "+81 → +75")):
        lines = make_ai_log.panel_lines(seat, seat, panels[seat], 100, 1000)
        first = next(line for line in lines if line.startswith("Dialogue: 1,"))
        assert first.startswith("Dialogue: 1,0:00:05.50,")
        assert expected in first


def test_hard_floor_distinguishes_glass_strength_from_actual_gain(tmp_path):
    match = tmp_path / "match_1.jsonl"
    drink = {"round": 1, "turn": 0, "drink_name": "撒旦伏特加", "abv": 5}
    write_match(match, [
        {"kind": "cheer_reveal", "ts": 104, "round": 1, "turn": 0},
        {"kind": "directive_event", "event_type": "hard_floor_applied", "ts": 108,
         "round": 1, "turn": 0, "actor": None, "summary": "酒度 5（梵饮用至少 +8）",
         "data": {"raw_gain": 5, "final_gain": 8, "floor": 8}},
        {"kind": "match_ended", "ts": 109, "player_drink_history": [], "goddess_drink_history": [drink]},
    ])
    entries = make_ai_log.collect(match, [])["goddess"]
    reveal, result = [line for line in make_ai_log.panel_lines("goddess", "女神", entries, 100, 1000)
                      if line.startswith("Dialogue: 1,")]
    assert "撒旦伏特加（酒度 5）" in reveal and "+8" not in reveal
    assert "0:00:08.00" in result and "加浓保底" in result and "原本 +5 → 实际 +8" in result


def test_deal_final_price_and_refund_are_separate_from_the_offer(tmp_path):
    match = tmp_path / "match_1.jsonl"
    base = {"kind": "directive_event", "actor": "player", "summary": "交易"}
    write_match(match, [
        {**base, "ts": 101, "event_type": "deal_offered", "data": {"kind": "dare", "price": 20}},
        {**base, "ts": 102, "event_type": "deal_countered", "actor": "goddess", "data": {"counter_price": 40}},
        {**base, "ts": 103, "event_type": "deal_accepted", "data": {"kind": "dare", "price": 40}},
        {**base, "ts": 104, "event_type": "dare_resolved", "actor": None, "data": {"refund": 40}},
    ])
    panels = make_ai_log.collect(match, [])
    player = list(make_ai_log.panel_lines("player", "玩家", panels["player"], 100, 1000))[-1]
    goddess = list(make_ai_log.panel_lines("goddess", "女神", panels["goddess"], 100, 1000))[-1]
    assert "推杯交易 · 玩家开价 20 币" in player and "推杯成交 · 玩家支付 40 币" in player
    assert "梵还价 40 币" in goddess and "退还玩家 40 币" in goddess


def test_pi_card_description_fits_with_dialogue(tmp_path):
    match = tmp_path / "match_1.jsonl"
    pi = tmp_path / "player.jsonl"
    write_match(match, [{"kind": "goddess_peeked", "ts": 101}])
    card = {"index": 1, "name": "新卡", "description": "额外揭开一杯。" + "长描述" * 31}
    state = {"game": {"match_id": "game"}, "perspective": "player", "omniscient_debug": False,
             "player": {"hand": [card]}, "goddess": {}, "glasses": []}
    messages = [
        {"role": "toolResult", "timestamp": 101000, "isError": False, "toolCallId": "wait",
         "content": [{"type": "text", "text": json.dumps({"state": state})}]},
        {"role": "assistant", "timestamp": 102000,
         "content": [{"type": "toolCall", "id": "play", "name": "play_trick_card",
                      "arguments": {"card_index": 1, "dialogue": "现在轮到我出牌了，我要再看看杯子。"}}]},
    ]
    pi.write_text("".join(json.dumps({"type": "message_end", "message": m}) + "\n" for m in messages))
    entries = make_ai_log.collect(match, [pi])["player"]
    body = list(make_ai_log.panel_lines("player", "玩家", entries, 100, 1000))[-1]
    assert "新卡" in body and "额外揭开一杯" in body and "…" in body
    assert "「现在轮到我" in body and "子。」" in body and body.count(r"\N") < 8
