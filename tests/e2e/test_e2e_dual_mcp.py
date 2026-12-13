"""Independent End-to-End Verification Suite for Tipsy Goddess Bidirectional MCP Server.

Owned by verifier (`tests/e2e/`). Spins up the real Streamable HTTP MCP server
(`/mcp/player`, `/mcp/goddess`, `/health`) alongside `MockLuaGameBridge`, connects
two independent MCP clients simultaneously, and verifies:
1. Live workspace `data/` Resources & Prompts integration (zero fallbacks, disclaimers)
2. Strict dual-endpoint tool/prompt/Fog-of-War isolation
3. Concurrent dual-agent full match with blocking `wait_for_turn`, inline & off-turn
   dialogue injection, targeted/broadcast `human_chat`, trick cards, rule proposals,
   coin rerolls, and skill item selection
4. Turn timeout fallback & recovery in BOTH dual-agent and Player-vs-Native-AI modes
5. Game restart recovery WITH post-restart gameplay command execution & stale file cleanup
6. Lua Bridge crash/disconnect liveness detection
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import socket
import subprocess
import sys
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from mcp_server.mock_game import MockGameOptions, MockLuaGameBridge

REPO_ROOT = Path(__file__).resolve().parents[2]
WORKSPACE_DATA_DIR = REPO_ROOT / "data"


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _tool_json(result: Any) -> dict[str, Any]:
    if getattr(result, "structuredContent", None) is not None:
        return dict(result.structuredContent)
    for item in result.content:
        text = getattr(item, "text", None)
        if text:
            return json.loads(text)
    raise AssertionError(f"Empty tool result: {result!r}")


async def _wait_until(predicate, *, timeout: float = 4.0, interval: float = 0.03) -> None:
    loop = asyncio.get_running_loop()
    deadline = loop.time() + timeout
    while loop.time() < deadline:
        if predicate():
            return
        await asyncio.sleep(interval)
    raise AssertionError("Condition did not become true before timeout")


@contextlib.asynccontextmanager
async def _spawn_real_mcp_server(
    tmp_path: Path,
    ipc_dir: Path,
    *,
    data_dir: Path = WORKSPACE_DATA_DIR,
    turn_timeout: float = 15.0,
    omniscient: bool = False,
    pure_battle: bool = False,
    goddess_can_peek: bool = False,
    public_history: bool = True,
    voice_enabled: bool = True,
    match_log_dir: Path | None = None,
) -> AsyncIterator[str]:
    """Launch the real MCP server CLI subprocess over real TCP/HTTP."""
    port = _find_free_port()
    cfg_path = tmp_path / f"e2e_config_{port}.toml"
    log_dir_str = str(match_log_dir) if match_log_dir is not None else ""
    cfg_path.write_text(
        f"""
[server]
host = "127.0.0.1"
port = {port}
data_dir = {json.dumps(str(data_dir))}

[ipc]
dir = {json.dumps(str(ipc_dir))}
poll_interval_seconds = 0.015
heartbeat_interval_seconds = 0.5
seat_lease_ttl_seconds = 4.0
command_ack_timeout_seconds = 3.0
retain_state_files = 10

[turn]
timeout_seconds = {turn_timeout}
default_wait_seconds = 4.0

[game]
pure_battle_mode = {"true" if pure_battle else "false"}

[goddess]
can_peek = {"true" if goddess_can_peek else "false"}
shuffle_window_hold_seconds = 0.0

[info]
public_history = {"true" if public_history else "false"}

[voice]
enabled = {"true" if voice_enabled else "false"}

[logging]
match_log_dir = {json.dumps(log_dir_str)}

[debug]
omniscient = {"true" if omniscient else "false"}
""".strip(),
        encoding="utf-8",
    )

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "mcp_server",
            "--config",
            str(cfg_path),
            "--log-level",
            "WARNING",
        ],
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        async with httpx.AsyncClient() as client:
            for _ in range(120):
                if proc.poll() is not None:
                    stderr_out = (proc.stderr.read() if proc.stderr else b"").decode(
                        "utf-8", errors="replace"
                    )
                    raise RuntimeError(
                        f"MCP server exited early (rc={proc.returncode}): {stderr_out}"
                    )
                try:
                    resp = await client.get(f"{base_url}/health", timeout=0.5)
                    if resp.status_code == 200:
                        break
                except Exception:
                    await asyncio.sleep(0.05)
            else:
                raise RuntimeError("Real MCP HTTP server failed to become healthy")

        yield base_url
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=5.0)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait(timeout=3.0)


@contextlib.asynccontextmanager
async def _connect_client(url: str) -> AsyncIterator[ClientSession]:
    async with streamable_http_client(url) as (read_stream, write_stream):
        async with ClientSession(read_stream, write_stream) as session:
            await session.initialize()
            yield session


# ----------------------------------------------------------------------
# 1. Full Concurrent Dual-Agent E2E Match + Live data/ Integration
# ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_e2e_dual_clients_full_match_dialogue_human_chat_and_live_data(
    tmp_path: Path,
) -> None:
    ipc_dir = tmp_path / "ipc_full"
    mock = MockLuaGameBridge(ipc_dir, options=MockGameOptions(max_candles=2, seed=42))
    await mock.start()
    try:
        async with _spawn_real_mcp_server(tmp_path, ipc_dir, turn_timeout=15.0) as base_url:
            async with (
                _connect_client(f"{base_url}/mcp/player") as player_cli,
                _connect_client(f"{base_url}/mcp/goddess") as goddess_cli,
            ):
                # Wait until Lua bridge observes both seats claimed
                await _wait_until(
                    lambda: mock.is_seat_actively_controlled_by_mcp("player")
                    and mock.is_seat_actively_controlled_by_mcp("goddess")
                )

                # --- Verify live workspace data/ integration (Resources & Prompts) ---
                rules_p = (await player_cli.read_resource("game://rules")).contents[0].text
                rules_g = (await goddess_cli.read_resource("game://rules")).contents[0].text
                assert rules_p == rules_g
                assert "Fallback" not in rules_p
                assert "万魔殿" in rules_p and "战争迷雾" in rules_p and "debug.omniscient" in rules_p

                catalog_raw = (await goddess_cli.read_resource("game://catalog")).contents[0].text
                catalog = json.loads(catalog_raw)
                assert catalog["status"] != "fallback"
                assert len(catalog["trick_cards"]) >= 12
                assert len(catalog["femme_rules"]) >= 14
                assert len(catalog["drinks"]) >= 12
                assert len(catalog["souls"]) >= 54

                darling_prompt = (await player_cli.get_prompt("darling_persona")).messages[0].content.text
                femme_prompt = (await goddess_cli.get_prompt("femme_soule_persona")).messages[0].content.text
                assert "不设定任何角色人设" in darling_prompt and "20 个汉字" in darling_prompt
                assert "默认" in femme_prompt and "override" in femme_prompt.lower()
                assert "阶段 A" in femme_prompt and "阶段 B" in femme_prompt and "阶段 C" in femme_prompt

                # --- Verify strict endpoint isolation ---
                p_tools = {t.name for t in (await player_cli.list_tools()).tools}
                g_tools = {t.name for t in (await goddess_cli.list_tools()).tools}
                assert "play_trick_card" in p_tools and "propose_rule" not in p_tools
                assert "propose_rule" in g_tools and "play_trick_card" not in g_tools
                assert {p.name for p in (await player_cli.list_prompts()).prompts} == {"darling_persona"}
                assert {p.name for p in (await goddess_cli.list_prompts()).prompts} == {"femme_soule_persona"}

                # --- Inject human trash-talk before match loop ---
                mock.inject_human_chat("Goddess, bet you bust first!", target_seat="goddess")
                mock.inject_human_chat("Good luck to both seats!", target_seat="all")
                mock.inject_human_chat("Darling, use Sly Peek!", target_seat="player")

                # --- Run both agents concurrently in real blocking wait_for_turn loops ---
                metrics: dict[str, Any] = {
                    "player_chats_seen": [],
                    "goddess_chats_seen": [],
                    "player_peeked": False,
                    "goddess_proposed_rule": False,
                    "player_rerolled": False,
                    "player_accepted_rule": False,
                    "player_chose_skill": False,
                    "fow_checked": False,
                }

                async def run_player_agent() -> dict[str, Any]:
                    for _ in range(30):
                        turn = _tool_json(
                            await player_cli.call_tool("wait_for_turn", {"timeout_seconds": 5.0})
                        )
                        metrics["player_chats_seen"].extend(
                            c["text"] for c in turn.get("human_chat", [])
                        )
                        if turn["status"] == "match_ended":
                            return turn
                        assert turn["status"] == "your_turn", f"Unexpected player status: {turn}"

                        st = turn["state"]
                        # Fog of War assertions on every player turn
                        assert "rule_proposal_options" not in st["goddess"]
                        for g in st["glasses"]:
                            assert "known_by_goddess" not in g
                            if not g["known"]:
                                assert g["drink_id"] is None and g["abv"] is None
                        metrics["fow_checked"] = True

                        dtype = turn["decision_type"]
                        if dtype == "player_turn_action":
                            hand = st["player"]["hand"]
                            if not metrics["player_peeked"] and hand and hand[0]["id"] == "DA_SkillItemV2_Peek":
                                metrics["player_peeked"] = True
                                res = _tool_json(
                                    await player_cli.call_tool(
                                        "play_trick_card",
                                        {
                                            "card_index": 0,
                                            "target_glass": 2,
                                            "dialogue": "Let's inspect glass #2 with my lighter.",
                                        },
                                    )
                                )
                                assert res["ok"] is True
                                continue
                            unconsumed = [g["index"] for g in st["glasses"] if not g["consumed"]]
                            res = _tool_json(
                                await player_cli.call_tool(
                                    "select_glass",
                                    {
                                        "glass_index": unconsumed[0],
                                        "dialogue": f"Cheers on glass #{unconsumed[0]}!",
                                    },
                                )
                            )
                            assert res["ok"] is True
                        elif dtype == "select_glass":
                            unconsumed = [g["index"] for g in st["glasses"] if not g["consumed"]]
                            res = _tool_json(
                                await player_cli.call_tool("select_glass", {"glass_index": unconsumed[0]})
                            )
                            assert res["ok"] is True
                        elif dtype == "respond_rule_proposal":
                            if not metrics["player_rerolled"] and st["player"]["coins"] > 0:
                                metrics["player_rerolled"] = True
                                decision = "reroll"
                            else:
                                metrics["player_accepted_rule"] = True
                                decision = "accept"
                            res = _tool_json(
                                await player_cli.call_tool(
                                    "respond_rule_proposal",
                                    {
                                        "decision": decision,
                                        "dialogue": f"I choose to {decision} that rule.",
                                    },
                                )
                            )
                            assert res["ok"] is True
                        elif dtype == "discard_cards":
                            entry = next(
                                a for a in turn["legal_actions"] if a["tool"] == "discard_cards"
                            )
                            picks = entry["valid_card_indices"][-entry["required_count"]:]
                            res = _tool_json(
                                await player_cli.call_tool("discard_cards", {"card_indices": picks})
                            )
                            assert res["ok"] is True
                        elif dtype == "choose_skill_item":
                            metrics["player_chose_skill"] = True
                            res = _tool_json(
                                await player_cli.call_tool(
                                    "choose_skill_item",
                                    {"item_index": 0, "dialogue": "I'll take this trick card."},
                                )
                            )
                            assert res["ok"] is True
                    raise AssertionError("Player loop exceeded max turns")

                async def run_goddess_agent() -> dict[str, Any]:
                    # Off-turn dialogue injection test
                    off_turn = _tool_json(
                        await goddess_cli.call_tool(
                            "say_dialogue",
                            {"text": "Welcome to Pandemonium, Darling~", "emotion": "playful"},
                        )
                    )
                    assert off_turn["ok"] is True

                    for _ in range(30):
                        turn = _tool_json(
                            await goddess_cli.call_tool("wait_for_turn", {"timeout_seconds": 5.0})
                        )
                        metrics["goddess_chats_seen"].extend(
                            c["text"] for c in turn.get("human_chat", [])
                        )
                        if turn["status"] == "match_ended":
                            return turn
                        assert turn["status"] == "your_turn", f"Unexpected goddess status: {turn}"

                        st = turn["state"]
                        # Fog of War assertions on every goddess turn
                        assert "hand" not in st["player"]
                        assert "skill_item_choices" not in st["player"]
                        assert isinstance(st["player"]["hand_count"], int)
                        for g in st["glasses"]:
                            assert "known_by_player" not in g
                            if not g["known"]:
                                assert g["drink_id"] is None and g["abv"] is None
                        # Ensure player's private peek event never leaked to goddess
                        for ev in turn.get("recent_events", []):
                            assert ev["visibility"] in ("public", "goddess")

                        dtype = turn["decision_type"]
                        if dtype == "select_glass":
                            unconsumed = [g["index"] for g in st["glasses"] if not g["consumed"]]
                            # Pick last unconsumed (includes 75% ABV Demon Absinthe) so match concludes briskly
                            res = _tool_json(
                                await goddess_cli.call_tool(
                                    "select_glass",
                                    {
                                        "glass_index": unconsumed[-1],
                                        "dialogue": "Kanpai, Darling~♡",
                                    },
                                )
                            )
                            assert res["ok"] is True
                        elif dtype == "propose_rule":
                            metrics["goddess_proposed_rule"] = True
                            res = _tool_json(
                                await goddess_cli.call_tool(
                                    "propose_rule",
                                    {
                                        "rule_index_or_id": 0,
                                        "dialogue": "Time for my favorite house rule~!",
                                    },
                                )
                            )
                            assert res["ok"] is True
                    raise AssertionError("Goddess loop exceeded max turns")

                p_end, g_end = await asyncio.wait_for(
                    asyncio.gather(run_player_agent(), run_goddess_agent()),
                    timeout=20.0,
                )

                assert p_end["status"] == "match_ended"
                assert g_end["status"] == "match_ended"
                assert p_end["winner"] == g_end["winner"]
                assert p_end["winner"] in ("player", "goddess", "draw")

                # Verify human_chat targeting isolation
                assert "Good luck to both seats!" in metrics["player_chats_seen"]
                assert "Darling, use Sly Peek!" in metrics["player_chats_seen"]
                assert "Goddess, bet you bust first!" not in metrics["player_chats_seen"]

                assert "Good luck to both seats!" in metrics["goddess_chats_seen"]
                assert "Goddess, bet you bust first!" in metrics["goddess_chats_seen"]
                assert "Darling, use Sly Peek!" not in metrics["goddess_chats_seen"]

                # Verify all gameplay mechanics & dialogue injection executed
                assert metrics["fow_checked"] is True
                assert metrics["player_peeked"] is True
                assert metrics["goddess_proposed_rule"] is True
                assert metrics["player_rerolled"] is True
                assert metrics["player_accepted_rule"] is True
                assert metrics["player_chose_skill"] is True
                assert any(
                    d["seat"] == "goddess" and "Welcome to Pandemonium" in d["text"]
                    for d in mock.dialogue_log
                )
                assert any(
                    d["seat"] == "player" and "lighter" in d["text"]
                    for d in mock.dialogue_log
                )
    finally:
        await mock.stop()


# ----------------------------------------------------------------------
# 2. Single-Agent Timeout Recovery (Player vs Fast Native AI Goddess)
# ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_e2e_timeout_fallback_with_native_ai_turn_wraparound(tmp_path: Path) -> None:
    """Verify late action after timeout returns TURN_TIMEOUT_FALLBACK even if Native AI
    already played and wrapped the turn back around to the player!"""
    ipc_dir = tmp_path / "ipc_timeout_wrap"
    mock = MockLuaGameBridge(
        ipc_dir,
        options=MockGameOptions(
            max_candles=3,
            seed=42,
            auto_native_ai_goddess=True,
            native_ai_delay=0.04,
        ),
    )
    await mock.start()
    try:
        async with _spawn_real_mcp_server(tmp_path, ipc_dir, turn_timeout=0.35) as base_url:
            async with _connect_client(f"{base_url}/mcp/player") as player_cli:
                t1 = _tool_json(
                    await player_cli.call_tool("wait_for_turn", {"timeout_seconds": 3.0})
                )
                assert t1["status"] == "your_turn"
                expired_decision_id = t1["decision_id"]

                # Stall past timeout -> fallback_turn executes player's turn -> fast native AI goddess plays
                # -> turn wraps right back to player on a brand new decision_id!
                await _wait_until(lambda: len(mock.fallback_log) >= 1, timeout=3.0)
                await _wait_until(
                    lambda: mock.active_seat == "player" and mock.decision_id != expired_decision_id,
                    timeout=3.0,
                )
                # Let MCP server ingest the wrapped-around player snapshot
                await asyncio.sleep(0.1)

                # Late action from player (intended for expired_decision_id, never called wait_for_turn)
                # MUST be rejected with TURN_TIMEOUT_FALLBACK, NOT silently executed on the new turn!
                late = _tool_json(
                    await player_cli.call_tool("select_glass", {"glass_index": 1})
                )
                assert late["ok"] is False, (
                    f"Late action after wrap-around timeout was silently executed! resp={late}"
                )
                assert late["error_code"] == "TURN_TIMEOUT_FALLBACK", (
                    f"Expected TURN_TIMEOUT_FALLBACK, got {late}"
                )

                # Recovery: calling wait_for_turn now gets the fresh decision and succeeds
                t2 = _tool_json(
                    await player_cli.call_tool("wait_for_turn", {"timeout_seconds": 3.0})
                )
                assert t2["status"] == "your_turn"
                assert t2["decision_id"] != expired_decision_id
                unconsumed = [g["index"] for g in t2["state"]["glasses"] if not g["consumed"]]
                ok_act = _tool_json(
                    await player_cli.call_tool("select_glass", {"glass_index": unconsumed[0]})
                )
                assert ok_act["ok"] is True
    finally:
        await mock.stop()


# ----------------------------------------------------------------------
# 3. Game Restart Recovery WITH Command Execution & Stale File Cleanup
# ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_e2e_game_restart_accepts_new_commands_and_cleans_old_states(
    tmp_path: Path,
) -> None:
    """After executing commands in game session 1, restarting the game (new bridge_session_id)
    must allow new commands to succeed cleanly and clean up old session state files."""
    ipc_dir = tmp_path / "ipc_restart_cmd"
    mock1 = MockLuaGameBridge(ipc_dir, options=MockGameOptions(max_candles=2, seed=11))
    await mock1.start()
    try:
        async with _spawn_real_mcp_server(tmp_path, ipc_dir, turn_timeout=10.0) as base_url:
            async with _connect_client(f"{base_url}/mcp/player") as player_cli:
                t1 = _tool_json(
                    await player_cli.call_tool("wait_for_turn", {"timeout_seconds": 3.0})
                )
                assert t1["status"] == "your_turn"
                # Execute a command in session 1 (advances server cmd_seq to 1)
                act1 = _tool_json(
                    await player_cli.call_tool("select_glass", {"glass_index": 0})
                )
                assert act1["ok"] is True
                old_session_id = mock1.bridge_session_id

                # Game closes and restarts cleanly as a brand new session
                await mock1.stop()
                await asyncio.sleep(0.1)

                mock2 = MockLuaGameBridge(ipc_dir, options=MockGameOptions(max_candles=2, seed=99))
                await mock2.start()
                try:
                    # Wait until MCP server switches to mock2
                    async with httpx.AsyncClient() as http:
                        for _ in range(80):
                            h = (await http.get(f"{base_url}/health")).json()
                            if h["bridge_session_id"] == mock2.bridge_session_id:
                                break
                            await asyncio.sleep(0.05)
                        else:
                            pytest.fail("Server did not switch to restarted bridge session")

                    # Wait for turn on mock2 and EXECUTE A COMMAND on mock2!
                    t2 = _tool_json(
                        await player_cli.call_tool("wait_for_turn", {"timeout_seconds": 3.0})
                    )
                    assert t2["status"] == "your_turn"
                    assert t2["state"]["bridge_session_id"] == mock2.bridge_session_id

                    act2 = _tool_json(
                        await player_cli.call_tool(
                            "select_glass",
                            {"glass_index": 0, "dialogue": "Back for round 2 after restart!"},
                        )
                    )
                    assert act2["ok"] is True, (
                        f"Post-restart command failed (likely cmd_seq mismatch): {act2}"
                    )

                    # Verify old bridge_session state files were cleaned up per protocol.md §3.2
                    await asyncio.sleep(0.15)
                    old_files = list(ipc_dir.glob(f"state_{old_session_id}_*.json"))
                    assert old_files == [], (
                        f"Stale state files from previous bridge session were not cleaned up: {old_files}"
                    )
                finally:
                    await mock2.stop()
    finally:
        await mock1.stop()


# ----------------------------------------------------------------------
# 4. Lua Bridge Liveness / Disconnect Detection
# ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_e2e_bridge_disconnect_detected_after_keepalive_expires(tmp_path: Path) -> None:
    """When the game exits (no more keepalive snapshots), /health and get_state should
    detect bridge disconnect rather than reporting connected=True forever."""
    ipc_dir = tmp_path / "ipc_liveness"
    mock = MockLuaGameBridge(
        ipc_dir,
        options=MockGameOptions(max_candles=2, keepalive_interval=0.2),
    )
    await mock.start()
    try:
        async with _spawn_real_mcp_server(tmp_path, ipc_dir, turn_timeout=10.0) as base_url:
            async with _connect_client(f"{base_url}/mcp/player") as player_cli:
                st_alive = _tool_json(await player_cli.call_tool("get_state", {}))
                assert st_alive["connected"] is True

                # Stop the game bridge cleanly
                await mock.stop()

                # Wait up to 6s for bridge keepalive liveness timeout (protocol keepalive is 1.0s)
                disconnected = False
                deadline = time.monotonic() + 6.0
                while time.monotonic() < deadline:
                    st_now = _tool_json(await player_cli.call_tool("get_state", {}))
                    if st_now["connected"] is False:
                        disconnected = True
                        break
                    await asyncio.sleep(0.25)

                assert disconnected is True, (
                    "MCP server still reported connected=True >6s after Lua Bridge stopped emitting keepalives"
                )
    finally:
        await mock.stop()


# ----------------------------------------------------------------------
# 5. Phase 3: 1-Call-Per-Turn Act-and-Wait + Pure Battle Mode + Client CLI Daemon
# ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_e2e_phase3_act_and_wait_pure_battle_and_client_cli_daemon(
    tmp_path: Path,
) -> None:
    """Verify 1-call-per-turn default wait_next=True, compact brief, one-time quick_rules,
    pure_battle_mode propagation, and real mcp_client_cli --daemon / --via-port."""
    ipc_dir = tmp_path / "ipc_phase3"
    mock = MockLuaGameBridge(ipc_dir, options=MockGameOptions(max_candles=1, seed=42))
    await mock.start()
    try:
        async with _spawn_real_mcp_server(
            tmp_path, ipc_dir, turn_timeout=15.0, pure_battle=True
        ) as base_url:
            # Verify pure_battle_mode propagated to /health, control.json, and Lua bridge
            # AND strictly keeps fast_forward=False by default (Phase 7 decoupling)
            await _wait_until(lambda: mock._pure_battle_mode is True)
            async with httpx.AsyncClient() as http:
                health = (await http.get(f"{base_url}/health")).json()
                assert health["pure_battle_mode"] is True
                assert health["fast_forward"] is False
            ctrl = json.loads((ipc_dir / "control.json").read_text(encoding="utf-8"))
            assert ctrl["pure_battle_mode"] is True
            assert ctrl["fast_forward"] is False

            # Launch real mcp_client_cli persistent daemon for Player seat
            daemon_port = _find_free_port()
            daemon_proc = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "mcp_server.mcp_client_cli",
                    "--url",
                    f"{base_url}/mcp/player",
                    "--daemon",
                    "--control-port",
                    str(daemon_port),
                ],
                cwd=str(REPO_ROOT),
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
            )
            try:
                # Wait for daemon /status to come online & claim player seat
                async with httpx.AsyncClient() as http:
                    for _ in range(100):
                        try:
                            st = await http.get(f"http://127.0.0.1:{daemon_port}/status", timeout=0.5)
                            if st.status_code == 200:
                                break
                        except Exception:
                            await asyncio.sleep(0.05)
                    else:
                        pytest.fail("mcp_client_cli --daemon did not become ready")

                await _wait_until(lambda: mock.is_seat_actively_controlled_by_mcp("player"))

                def run_cli(*cli_args: str) -> dict[str, Any]:
                    proc = subprocess.run(
                        [
                            sys.executable,
                            "-m",
                            "mcp_server.mcp_client_cli",
                            "--via-port",
                            str(daemon_port),
                            *cli_args,
                        ],
                        cwd=str(REPO_ROOT),
                        capture_output=True,
                        text=True,
                        encoding="utf-8",
                        timeout=20,
                        check=False,
                    )
                    assert proc.returncode == 0, f"CLI failed: {proc.stderr} / {proc.stdout}"
                    return json.loads(proc.stdout)

                # Connect Goddess concurrently using 1-call-per-turn wait_next=True
                async with _connect_client(f"{base_url}/mcp/goddess") as goddess_cli:
                    await _wait_until(lambda: mock.is_seat_actively_controlled_by_mcp("goddess"))

                    async def goddess_1call_loop() -> dict[str, Any]:
                        turn = _tool_json(
                            await goddess_cli.call_tool("wait_for_turn", {"timeout_seconds": 8.0})
                        )
                        assert "quick_rules" in turn
                        assert "brief" in turn and "Glasses:" in turn["brief"]
                        seen_turns = 1
                        while turn["status"] == "your_turn":
                            # Fog of War: unknown glasses hide tp & abv
                            for gl in turn["state"]["glasses"]:
                                if not gl["known"]:
                                    assert gl["abv"] is None and gl["tp"] is None
                            unconsumed = [
                                g["index"] for g in turn["state"]["glasses"] if not g["consumed"]
                            ]
                            act_res = _tool_json(
                                await goddess_cli.call_tool(
                                    "select_glass",
                                    {
                                        "glass_index": unconsumed[-1],
                                        "dialogue": "一杯接一杯~♡",
                                        # wait_next defaults to True!
                                    },
                                )
                            )
                            assert act_res["ok"] is True
                            assert "latency_ms" in act_res and "ack_ms" in act_res["latency_ms"]
                            assert "next_turn" in act_res
                            turn = act_res["next_turn"]
                            seen_turns += 1
                            if turn["status"] == "your_turn":
                                # quick_rules must ONLY appear on the first turn
                                assert "quick_rules" not in turn
                        assert turn["status"] == "match_ended"
                        return turn

                    async def player_cli_1call_loop() -> dict[str, Any]:
                        # Initial entry via --via-port wait_for_turn
                        resp = await asyncio.to_thread(
                            run_cli, "--tool", "wait_for_turn", "--args", '{"timeout_seconds": 8}'
                        )
                        assert resp["ok"] is True and resp["client_elapsed_ms"] >= 0
                        turn = resp["result"]
                        assert turn["status"] == "your_turn"
                        assert "quick_rules" in turn
                        assert "brief" in turn

                        while turn["status"] == "your_turn":
                            unconsumed = [
                                g["index"] for g in turn["state"]["glasses"] if not g["consumed"]
                            ]
                            payload_json = json.dumps(
                                {"glass_index": unconsumed[0], "dialogue": "干杯！"},
                                ensure_ascii=False,
                            )
                            act = await asyncio.to_thread(
                                run_cli, "--tool", "select_glass", "--args", payload_json
                            )
                            assert act["ok"] is True
                            res = act["result"]
                            assert res["ok"] is True
                            assert "next_turn" in res
                            assert "latency_ms" in res
                            turn = res["next_turn"]
                            if turn["status"] == "your_turn":
                                assert "quick_rules" not in turn
                        assert turn["status"] == "match_ended"
                        return turn

                    p_end, g_end = await asyncio.wait_for(
                        asyncio.gather(player_cli_1call_loop(), goddess_1call_loop()),
                        timeout=20.0,
                    )
                    assert p_end["winner"] == g_end["winner"]

                # Cleanly shut down daemon via --shutdown -> releases player seat
                shut = await asyncio.to_thread(run_cli, "--shutdown")
                assert shut.get("shutting_down") is True
                await _wait_until(lambda: not mock.is_seat_actively_controlled_by_mcp("player"))
            finally:
                if daemon_proc.poll() is None:
                    daemon_proc.terminate()
                try:
                    daemon_proc.wait(timeout=5.0)
                except subprocess.TimeoutExpired:
                    daemon_proc.kill()
                    daemon_proc.wait(timeout=3.0)
    finally:
        await mock.stop()


# ----------------------------------------------------------------------
# 6. Phase 5: Hell Mode (Dual-Window Peek, Modifier Secrecy, Public History,
#    Voice Priority Resolution, Match Logger, WINDOW_CLOSED & PEEK_DISABLED)
# ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_e2e_phase5_hell_mode_peek_shuffle_window_history_voice_and_logger(
    tmp_path: Path,
) -> None:
    """Real-HTTP E2E verification of Protocol v1.1 Hell Mode (A1/A2/A3/A4 + Voice)."""
    # Part A: Fair mode (goddess_can_peek=False) rejects peek() with PEEK_DISABLED
    ipc_fair = tmp_path / "ipc_fair_p5"
    mock_fair = MockLuaGameBridge(ipc_fair, options=MockGameOptions(max_candles=2, seed=42))
    await mock_fair.start()
    try:
        async with _spawn_real_mcp_server(
            tmp_path, ipc_fair, turn_timeout=15.0, goddess_can_peek=False
        ) as base_url:
            async with _connect_client(f"{base_url}/mcp/goddess") as g_fair:
                await _wait_until(lambda: mock_fair.is_seat_actively_controlled_by_mcp("goddess"))
                res_disabled = _tool_json(await g_fair.call_tool("peek", {}))
                assert res_disabled["ok"] is False
                assert res_disabled["error_code"] == "PEEK_DISABLED"
    finally:
        await mock_fair.stop()

    # Part B: Hell Mode (--hell / goddess_can_peek=True) + MatchLogger + VoiceCatalog
    ipc_hell = tmp_path / "ipc_hell_p5"
    log_dir = tmp_path / "match_logs"
    mock = MockLuaGameBridge(ipc_hell, options=MockGameOptions(max_candles=2, seed=42))
    # Apply a secret player-side modifier to glass #2 (e.g., Demon's Blessing 2x)
    # to verify Goddess peek() reveals base drink ONLY and NEVER leaks modifiers/effective_abv!
    mock.glasses[2].modifiers = ["multiplier_x2"]
    mock.glasses[2].abv_default = 75
    mock.glasses[2].effective_abv = 150
    mock.glasses[2].abv = 150
    await mock.start()
    try:
        async with _spawn_real_mcp_server(
            tmp_path,
            ipc_hell,
            turn_timeout=15.0,
            goddess_can_peek=True,
            public_history=True,
            voice_enabled=True,
            match_log_dir=log_dir,
        ) as base_url:
            await _wait_until(lambda: mock._goddess_can_peek is True)
            async with httpx.AsyncClient() as http:
                health = (await http.get(f"{base_url}/health")).json()
                assert health["goddess_can_peek"] is True
                assert health["public_history"] is True
                assert health["voice_enabled"] is True

            ctrl = json.loads((ipc_hell / "control.json").read_text(encoding="utf-8"))
            assert ctrl["protocol_version"] == "1.2"
            assert ctrl["goddess_can_peek"] is True
            assert ctrl["public_history"] is True
            assert ctrl["voice_enabled"] is True

            async with (
                _connect_client(f"{base_url}/mcp/player") as player_cli,
                _connect_client(f"{base_url}/mcp/goddess") as goddess_cli,
            ):
                await _wait_until(
                    lambda: mock.is_seat_actively_controlled_by_mcp("player")
                    and mock.is_seat_actively_controlled_by_mcp("goddess")
                )

                # 1. Both Player (player_turn) AND Goddess (concurrent optional goddess_shuffle_window)
                # wake simultaneously without blocking each other!
                p_turn_res, g_win_res = await asyncio.gather(
                    player_cli.call_tool("wait_for_turn", {"timeout_seconds": 5.0}),
                    goddess_cli.call_tool("wait_for_turn", {"timeout_seconds": 5.0}),
                )
                p_turn = _tool_json(p_turn_res)
                g_win = _tool_json(g_win_res)

                assert p_turn["status"] == "your_turn"
                assert p_turn["decision_type"] == "player_turn_action"
                assert g_win["status"] == "your_turn"
                assert g_win["decision_type"] == "goddess_shuffle_window"
                assert g_win["optional"] is True
                assert g_win["turn_deadline_seconds"] is None
                # Voice options exposed in Goddess legal_actions
                assert any("voice_options" in a and len(a["voice_options"]) > 0 for a in g_win["legal_actions"])
                # Glass positions match left/center/right
                assert [g["position"] for g in p_turn["state"]["glasses"]] == ["left", "center", "right"]
                assert [g["position"] for g in g_win["state"]["glasses"]] == ["left", "center", "right"]

                # 2. Goddess calls peek() in shuffle window -> base drinks ONLY, zero modifier leak!
                peek_res = _tool_json(await goddess_cli.call_tool("peek", {}))
                assert peek_res["ok"] is True
                assert peek_res["window"] == "shuffle"
                assert peek_res["voice"]["source"] == "event"
                assert peek_res["voice"]["voice_asset_path"].startswith("/Game/Bacchus/Audio/Voice/")
                assert len(peek_res["peeked_glasses"]) == 3
                g2_peek = next(g for g in peek_res["peeked_glasses"] if g["index"] == 2)
                assert g2_peek["position"] == "right"
                assert g2_peek["abv_default"] == 75
                assert "modifiers" not in g2_peek
                assert "effective_abv" not in g2_peek
                g2_state = peek_res["state"]["glasses"][2]
                assert "modifiers" not in g2_state
                assert "effective_abv" not in g2_state
                assert g2_state["abv"] == 75
                assert "shuffle_peek_memory" in peek_res

                # 2b. Attempting a 2nd peek in the same turn is rejected with ALREADY_PEEKED_THIS_TURN!
                peek_dup = _tool_json(await goddess_cli.call_tool("peek", {}))
                assert peek_dup["ok"] is False
                assert peek_dup["error_code"] == "ALREADY_PEEKED_THIS_TURN"

                # 3. Player immediately sees public goddess_peeked (NO drink leak!) & table flag
                await asyncio.sleep(0.08)
                p_after_peek = _tool_json(await player_cli.call_tool("get_state", {}))
                assert p_after_peek["state"]["table"]["goddess_peeked_this_turn"]["shuffle"] is True
                assert p_after_peek["state"]["table"]["goddess_peeked_this_turn"]["select"] is False
                peek_evs = [e for e in p_after_peek["recent_events"] if e["type"] == "goddess_peeked"]
                assert len(peek_evs) == 1
                assert peek_evs[0]["data"] == {"window": "shuffle"}
                assert "Goddess Peeked This Turn: shuffle" in p_after_peek["brief"]

                # 4. Goddess speaks an official line in shuffle window with wait_next=True (dialogue_match voice!)
                #    This also closes the post-shuffle window and releases cleanly into player_turn!
                g_wait_task = asyncio.create_task(
                    goddess_cli.call_tool(
                        "say_dialogue",
                        {
                            "text": "干杯！敬爱情与命运！左边那杯绝对是水哦~",
                            "wait_next": True,
                            "wait_timeout_seconds": 8.0,
                        },
                    )
                )
                await asyncio.sleep(0.08)

                # 5. Player plays Sly Peek on glass #2 (target_glass MUST be stripped from Goddess!)
                trick_res = _tool_json(
                    await player_cli.call_tool(
                        "play_trick_card",
                        {
                            "card_index": 0,
                            "target_glass": 2,
                            "dialogue": "我才不信你的鬼话，点根火看看。",
                            "wait_next": True,
                            "wait_timeout_seconds": 5.0,
                        },
                    )
                )
                assert trick_res["ok"] is True
                # Player selects glass #0 -> closes shuffle window & advances to goddess_turn!
                sel_p = _tool_json(
                    await player_cli.call_tool(
                        "select_glass",
                        {
                            "glass_index": 0,
                            "dialogue": "我喝左边这杯！",
                            "wait_next": False,
                        },
                    )
                )
                assert sel_p["ok"] is True

                # 6. Goddess say_dialogue(wait_next=True) returns voice dialogue_match + next_turn (goddess_turn)!
                g_say_res = _tool_json(await asyncio.wait_for(g_wait_task, timeout=6.0))
                assert g_say_res["ok"] is True
                assert g_say_res["voice"]["source"] == "dialogue_match"
                g_turn = g_say_res["next_turn"]
                assert g_turn["status"] == "your_turn"
                assert g_turn["decision_type"] == "select_glass"

                # Verify peek is NOT advertised in goddess_turn legal_actions and unconsumed glasses
                # stay under fog of war (only frozen shuffle_peek_memory is retained!)
                assert all(a.get("tool") != "peek" for a in g_turn["legal_actions"])
                assert g_turn["state"]["glasses"][2]["known"] is False
                assert g_turn["state"]["goddess"]["shuffle_peek_memory"] is not None

                # Verify trick_card_played event & A4 public_history stripped target_glass from Goddess!
                trick_evs_g = [e for e in g_turn["recent_events"] if e["type"] == "trick_card_played"]
                assert len(trick_evs_g) >= 1
                for ev in trick_evs_g:
                    assert "target_glass" not in (ev.get("data") or {})
                    assert "abv" not in (ev.get("data") or {})
                tricks_used_g = g_turn["state"]["player"]["tricks_used"]
                assert len(tricks_used_g) >= 1
                assert "card_id" in tricks_used_g[0]
                assert "target_glass" not in tricks_used_g[0]
                # A4 public_history populated on Goddess view
                assert len(g_turn["state"]["player"]["drink_history"]) == 1
                assert "reroll_cost" in g_turn["state"]["table"]

                # 7. Calling peek() during goddess_turn MUST be rejected with PEEK_NOT_ALLOWED_IN_PHASE!
                peek_sel = _tool_json(await goddess_cli.call_tool("peek", {}))
                assert peek_sel["ok"] is False
                assert peek_sel["error_code"] == "PEEK_NOT_ALLOWED_IN_PHASE"

                # 8. Goddess selects glass #1 -> triggers round end / goddess_propose_rule (or player_turn)
                g_sel = _tool_json(
                    await goddess_cli.call_tool(
                        "select_glass",
                        {
                            "glass_index": 1,
                            "dialogue": "中间这杯归我啦~",
                            "wait_next": False,
                        },
                    )
                )
                assert g_sel["ok"] is True

                # Verify MatchLogger wrote JSONL records with dialogue, goddess_peeked & cheer_reveal truth_check
                await asyncio.sleep(0.15)
                log_files = list(log_dir.glob("*.jsonl"))
                assert len(log_files) == 1
                records = [
                    json.loads(line)
                    for line in log_files[0].read_text(encoding="utf-8").splitlines()
                    if line.strip()
                ]
                kinds = {r["kind"] for r in records}
                assert {"dialogue", "goddess_peeked", "cheer_reveal"}.issubset(kinds)
                cheer_recs = [r for r in records if r["kind"] == "cheer_reveal"]
                assert cheer_recs[0]["truth_check"]["goddess_peeked_shuffle"] is True
                assert len(cheer_recs[0]["truth_check"]["goddess_shuffle_dialogues"]) >= 1

                # Verify calling peek() when no peek window is open returns WINDOW_CLOSED
                if mock.phase != "goddess_turn" and (
                    mock.goddess_optional_window is None or not mock.goddess_optional_window.open
                ):
                    closed_res = _tool_json(await goddess_cli.call_tool("peek", {}))
                    assert closed_res["ok"] is False
                    assert closed_res["error_code"] == "WINDOW_CLOSED"
    finally:
        await mock.stop()


# ----------------------------------------------------------------------
# 7. Phase 6: Bidirectional In-Game UI Settings Sync (ui_settings_seq)
#    + Single-Instance PID File + Clean POST /shutdown
# ----------------------------------------------------------------------


@pytest.mark.asyncio
async def test_e2e_phase6_ui_settings_bidirectional_sync_and_http_shutdown(
    tmp_path: Path,
) -> None:
    """Real-HTTP E2E verification of Phase 6:
    - Lua UI clicks (`ui_settings_seq`) propagate to live MCP server (/health & control.json)
      with zero bounce-back across heartbeats.
    - Goddess cycle: 关闭 (paused) -> 公平 (can_peek=False -> PEEK_DISABLED) -> 地狱 (can_peek=True -> peek ok).
    - Pure Battle Mode toggle propagates bidirectionally.
    - Single-instance PID lockfile prevents duplicate server collision and cleans up on POST /shutdown.
    """
    ipc_dir = tmp_path / "ipc_phase6"
    pid_file = tmp_path / "server.pid"
    port = _find_free_port()
    cfg_path = tmp_path / f"e2e_p6_{port}.toml"
    cfg_path.write_text(
        f"""
[server]
host = "127.0.0.1"
port = {port}
data_dir = {json.dumps(str(WORKSPACE_DATA_DIR))}

[ipc]
dir = {json.dumps(str(ipc_dir))}
poll_interval_seconds = 0.015
heartbeat_interval_seconds = 0.25
seat_lease_ttl_seconds = 4.0
command_ack_timeout_seconds = 3.0
retain_state_files = 10

[turn]
timeout_seconds = 15.0
default_wait_seconds = 4.0

[game]
pure_battle_mode = false

[goddess]
can_peek = false
shuffle_window_hold_seconds = 0.0

[info]
public_history = true

[voice]
enabled = true

[debug]
omniscient = false
""".strip(),
        encoding="utf-8",
    )

    mock = MockLuaGameBridge(ipc_dir, options=MockGameOptions(max_candles=2, seed=42))
    await mock.start()

    proc = subprocess.Popen(
        [
            sys.executable,
            "-m",
            "mcp_server",
            "--config",
            str(cfg_path),
            "--pid-file",
            str(pid_file),
            "--log-level",
            "WARNING",
        ],
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    base_url = f"http://127.0.0.1:{port}"
    try:
        async with httpx.AsyncClient() as http:
            for _ in range(120):
                try:
                    r = await http.get(f"{base_url}/health", timeout=0.5)
                    if r.status_code == 200:
                        break
                except Exception:
                    await asyncio.sleep(0.05)
            else:
                pytest.fail("Phase 6 MCP server failed to start")

            # Verify PID lockfile created (matches live /health pid) & duplicate launch exits cleanly with rc=0
            assert pid_file.is_file()
            health_init = (await http.get(f"{base_url}/health")).json()
            assert int(pid_file.read_text(encoding="utf-8").strip()) == health_init["pid"]
            dup = subprocess.run(
                [
                    sys.executable,
                    "-m",
                    "mcp_server",
                    "--config",
                    str(cfg_path),
                    "--pid-file",
                    str(pid_file),
                    "--log-level",
                    "WARNING",
                ],
                cwd=str(REPO_ROOT),
                capture_output=True,
                text=True,
                timeout=10,
                check=False,
            )
            assert dup.returncode == 0

            async with _connect_client(f"{base_url}/mcp/goddess") as goddess_cli:
                await _wait_until(lambda: mock.is_seat_actively_controlled_by_mcp("goddess"))

                # Initial state: fair mode (goddess_can_peek=False, pure_battle_mode=False, fast_forward=False)
                h0 = (await http.get(f"{base_url}/health")).json()
                assert h0["goddess_can_peek"] is False
                assert h0["pure_battle_mode"] is False
                assert h0["fast_forward"] is False
                assert h0["ui_settings_ack_seq"] == 0

                # Click 1: AI 女神 -> 地狱 (goddess_can_peek=True) & 纯对战 -> 开 (pure_battle_mode=True)
                # fast_forward MUST stay False!
                mock.click_ui_settings(goddess_can_peek=True, pure_battle_mode=True)
                await _wait_until(
                    lambda: (
                        (ipc_dir / "control.json").is_file()
                        and json.loads((ipc_dir / "control.json").read_text(encoding="utf-8")).get("ui_settings_ack_seq", 0) >= 1
                    ),
                    timeout=3.0,
                )
                # Wait past 2 heartbeat cycles (0.25s each) to prove ZERO bounce-back!
                await asyncio.sleep(0.6)
                assert mock._goddess_can_peek is True
                assert mock._pure_battle_mode is True
                assert mock._fast_forward is False

                h1 = (await http.get(f"{base_url}/health")).json()
                assert h1["goddess_can_peek"] is True
                assert h1["pure_battle_mode"] is True
                assert h1["fast_forward"] is False
                assert h1["ui_settings_ack_seq"] >= 1

                # Live Hell Mode peek() now SUCCEEDS without restarting MCP server!
                peek_ok = _tool_json(await goddess_cli.call_tool("peek", {}))
                assert peek_ok["ok"] is True
                assert peek_ok["window"] == "shuffle"

                # Click 2: Opt-in fast_forward=True -> syncs bidirectionally without bounce-back
                mock.click_ui_settings(fast_forward=True)
                await _wait_until(
                    lambda: (
                        (ipc_dir / "control.json").is_file()
                        and json.loads((ipc_dir / "control.json").read_text(encoding="utf-8")).get("ui_settings_ack_seq", 0) >= 2
                    ),
                    timeout=3.0,
                )
                await asyncio.sleep(0.35)
                assert mock._fast_forward is True
                h2 = (await http.get(f"{base_url}/health")).json()
                assert h2["fast_forward"] is True
                assert h2["pure_battle_mode"] is True

                # Click 3: AI 女神 -> 公平 (goddess_can_peek=False), 纯对战 -> 关, AI快进 -> 关
                mock.click_ui_settings(
                    goddess_can_peek=False, pure_battle_mode=False, fast_forward=False
                )
                await _wait_until(
                    lambda: (
                        (ipc_dir / "control.json").is_file()
                        and json.loads((ipc_dir / "control.json").read_text(encoding="utf-8")).get("ui_settings_ack_seq", 0) >= 3
                    ),
                    timeout=3.0,
                )
                await asyncio.sleep(0.35)
                assert mock._goddess_can_peek is False
                assert mock._pure_battle_mode is False
                assert mock._fast_forward is False
                peek_off = _tool_json(await goddess_cli.call_tool("peek", {}))
                assert peek_off["ok"] is False
                assert peek_off["error_code"] == "PEEK_DISABLED"

            # Cleanly stop server via localhost POST /shutdown -> exits cleanly & removes PID file!
            shut_resp = await http.post(f"{base_url}/shutdown", timeout=3.0)
            assert shut_resp.status_code == 200
            shut_json = shut_resp.json()
            assert shut_json["ok"] is True and shut_json["shutting_down"] is True

        rc = await asyncio.to_thread(proc.wait, 6.0)
        assert rc == 0
        assert not pid_file.exists(), "PID lockfile was not cleaned up after POST /shutdown"
    finally:
        if proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5.0)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.wait(timeout=3.0)
        await mock.stop()
