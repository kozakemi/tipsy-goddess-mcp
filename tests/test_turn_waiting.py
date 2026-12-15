from pathlib import Path

import pytest

from mcp_server.config import AppConfig, IPCSection, LoggingSection
from mcp_server.ipc_bridge import IPCBridge
from mcp_server.protocol import GameInfo, PlayerState, RawStateSnapshot
from mcp_server.turn_decision import action_mutation_signature


@pytest.mark.asyncio
async def test_wait_after_in_phase_action_requires_changed_state_or_decision(tmp_path: Path) -> None:
    bridge = IPCBridge(AppConfig(
        ipc=IPCSection(dir=str(tmp_path)),
        logging=LoggingSection(match_log_dir=""),
    ))
    await bridge.claim_seat("player", "turn-wait-test")
    initial = RawStateSnapshot(
        bridge_session_id="turn-wait-test",
        seq=1,
        sent_at=1.0,
        game=GameInfo(in_match=True, phase="player_turn", active_seat="player", decision_id="d1"),
    )
    before_action = action_mutation_signature(initial)

    async def wait_for_action(grace_period: float):
        return await bridge.wait_for_turn(
            "player",
            timeout_seconds=0.01,
            require_mutation_from=before_action,
            same_decision_fallback_seconds=grace_period,
        )

    bridge._ingest_snapshot(initial)
    bridge._ingest_snapshot(initial.model_copy(update={"seq": 2}))
    assert (await wait_for_action(0.0))["status"] == "timeout"

    changed_in_place = initial.model_copy(update={"seq": 3, "player": PlayerState(coins=50)})
    bridge._ingest_snapshot(changed_in_place)
    assert (await wait_for_action(60.0))["status"] == "timeout"
    result = await wait_for_action(0.0)
    assert result["status"] == "your_turn"
    assert result["decision_id"] == "d1"
    assert result["state"]["player"]["coins"] == 50

    next_game = initial.game.model_copy(update={"decision_id": "d2"})
    bridge._ingest_snapshot(initial.model_copy(update={"seq": 4, "game": next_game}))
    result = await wait_for_action(60.0)
    assert result["status"] == "your_turn"
    assert result["decision_id"] == "d2"
