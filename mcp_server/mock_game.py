"""Faithful pure-protocol simulator of the RE-UE4SS Lua Bridge (docs/protocol.md).

Implements the exact file-IPC contract required of the Lua Bridge:
- Reads `control.json` for seat leases, heartbeats, `server_session_id`, and `debug.omniscient`
- Polls ordered per-seat `cmd_<server_session>_<seat>_<seq:08d>.json` without directory listing
- Atomically writes `state_<bridge_session>_<seq:08d>.json` via `.tmp` + `os.rename`
- Simulates the full tabletop drinking-duel loop (3 glasses, Fog of War visibility flags,
  trick cards, skill item selection, Femme Soule rule proposals & player responses,
  candles/alcohol/busts, dialogue widget injection, human_chat, hotkey pause, and fallback_turn)
- v1.2 directive system v2.0 (Python model of `directives.lua`, design §2-§4): 「这杯我敢留」
  (push_glass / kept / forced reverse-lock / cancelled_by_card), the mod Hypnosis card (stage
  chance 55/65/80%, ±10 per roll clamped to 30-90%, reset on stage change; four table
  effects or direct dialogue hypnosis) and bar deals
  (dialogue / dare, one counter-offer, 1 offer per deal, 2 accepted per match; dare deals become
  `dare.status="awaiting_push"` and are refunded when not carried through).
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import math
import os
import random
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Literal

from mcp_server.protocol import (
    PROTOCOL_VERSION,
    SUPPORTED_PROTOCOL_VERSIONS,
    DEAL_KINDS,
    DIRECTIVE_TEXT_MAX_CHARS,
    HYPNOSIS_CARD_ID,
    HYPNOSIS_EFFECTS,
    CommandAck,
    DareState,
    DirectiveEntry,
    DirectivesState,
    GameEvent,
    GameInfo,
    GlassState,
    GoddessState,
    HumanChatMessage,
    HypnosisActiveEffect,
    HypnosisState,
    LegalActionsBySeat,
    ModCard,
    NamedItem,
    OptionalDecisionWindow,
    PeekedThisTurn,
    PendingDeal,
    PlayerState,
    PukeyKissOutcome,
    PukeyKissState,
    RawStateSnapshot,
    RuleGauge,
    Seat,
    TableState,
    TakeoverControl,
    TrickCard,
    UISettingsSync,
    classify_dialogue_text,
)

logger = logging.getLogger(__name__)


_DRINK_POOL: list[tuple[str, str, int, list[str]]] = [
    ("DA_Drink_Water", "Sparkling Water", 0, ["sober"]),
    ("DA_Drink_Beer", "Craft Lager", 20, []),
    ("DA_Drink_Wine", "Crimson Wine", 35, []),
    ("DA_Drink_Gin", "Dry Gin", 45, ["sharp"]),
    ("DA_Drink_Tequila", "Tequila Shot", 55, ["high_proof"]),
    ("DA_Drink_Absinthe", "Demon Absinthe", 75, ["high_proof", "burn"]),
]

_RULE_POOL: list[NamedItem] = [
    NamedItem(
        id="DA_FamSkillItem_DoubleShot",
        name="Double Shot",
        description="Next high-proof glass adds +15 bonus ABV.",
    ),
    NamedItem(
        id="DA_FamSkillItem_BlindPour",
        name="Blind Pour",
        description="Hides an extra glass at the start of the round.",
    ),
    NamedItem(
        id="DA_FamSkillItem_NoWater",
        name="No Water Allowed",
        description="Water glasses still add +10 tipsy buzz.",
    ),
]

_SKILL_POOL: list[NamedItem] = [
    NamedItem(
        id="DA_SkillItemV2_Peek",
        name="Sly Peek",
        description="Reveal the contents of one unconsumed glass to Darling.",
    ),
    NamedItem(
        id="DA_SkillItemV2_SoberPill",
        name="Sobering Mint",
        description="Reduce Darling's alcohol by 25 immediately.",
    ),
    NamedItem(
        id="DA_SkillItemV2_Spill",
        name="Clumsy Spill",
        description="Discard one unconsumed glass from the table.",
    ),
]


# Fallback hand-overflow discard priority (LOWER = discarded first), keyed by numeric SkillItemID.
# Mirrors ue4ss_mod/TipsyGoddessMCP/Scripts/action_executor.lua `DISCARD_PRIORITY` (keep in sync):
# 烂醉 Bad Buzz first (only when discardable), spare 查验 copies, then low-impact cards; big swings
# (双杯双饮 / 恶魔的祝福 / 碎杯破局 / 呕吐之吻) kept longest; 恶魔之肝 last. Ties -> highest index first.
_DISCARD_PRIORITY: dict[int, int] = {
    201: 0, 202: 0, 203: 0, 204: 0,  # 烂醉 Bad Buzz (passive, negative)
    3: 20,  # 冷静 Cool Off
    10: 30,  # 重置一饮 Resetting Shot
    7: 35,  # 兴奋剂 Doping
    1: 40,  # 查验 Check (first copy)
    8: 50,  # 天堂地狱 Heaven or Hell
    5: 60,  # 错乱之钟 Bell of Confusion
    2: 70,  # 双杯双饮 Double-Fist
    4: 80,  # 恶魔的祝福 Demon's Blessing
    6: 85,  # 碎杯破局 Breakthrough
    9: 90,  # 呕吐之吻 Pukey Kiss
    101: 95, 102: 95, 103: 95, 104: 95,  # 恶魔之肝 Demon's Liver (passive, beneficial)
}
_DISCARD_PRIORITY_DUPLICATE_CHECK = 10
_DISCARD_PRIORITY_DEFAULT = 45


def _skill_item_numeric_id(card_id: str) -> int | None:
    tail = card_id.rsplit("_", 1)[-1]
    return int(tail) if tail.isdigit() else None


def _is_passive_card(card_id: str) -> bool:
    sid = _skill_item_numeric_id(card_id)
    return sid is not None and (101 <= sid <= 104 or 201 <= sid <= 204)


def pick_fallback_discards(
    hand: list[TrickCard], required: int, valid_indices: list[int]
) -> list[int]:
    """Pick `required` hand indices to discard using `_DISCARD_PRIORITY` (Lua-equivalent)."""

    def scored(indices: list[int]) -> list[tuple[int, int]]:
        seen_check = 0
        out: list[tuple[int, int]] = []
        for idx in sorted(indices):
            sid = _skill_item_numeric_id(hand[idx].id)
            score = _DISCARD_PRIORITY.get(sid, _DISCARD_PRIORITY_DEFAULT) if sid is not None else _DISCARD_PRIORITY_DEFAULT
            if sid == 1:
                if seen_check >= 1:
                    score = _DISCARD_PRIORITY_DUPLICATE_CHECK
                seen_check += 1
            out.append((score, idx))
        out.sort(key=lambda t: (t[0], -t[1]))
        return out

    picks: list[int] = []
    for _score, idx in scored(valid_indices):
        if len(picks) >= required:
            break
        picks.append(idx)
    if len(picks) < required:
        for _score, idx in scored(list(range(len(hand)))):
            if len(picks) >= required:
                break
            if idx not in picks:
                picks.append(idx)
    return picks


# --- Directive system v2.0 tables (mirror docs/directive_system_design.md §2-§4) ---
_POS_LABEL: dict[str, str] = {"left": "左边", "center": "中间", "right": "右边"}
_HYPNOSIS_STAGE_CHANCE: dict[str, float] = {"A": 0.55, "B": 0.65, "C": 0.80}
# Native cards that reorder / reassign glasses: mutually exclusive with goddess_first / force_glass
# (and no_drink_taunt, which additionally excludes 呕吐之吻 Pukey Kiss).
_GLASS_ORDER_CONFLICTS: tuple[str, ...] = (
    "DA_SkillItemV2_0002",
    "DA_SkillItemV2_0005",
    "DA_SkillItemV2_0006",
)
_PUKEY_KISS = "DA_SkillItemV2_0009"
_CHECK_CARD = "DA_SkillItemV2_0001"
_NATIVE_CHECK_CHANCES = (0.0, 0.30, 0.60, 0.90)
_HELL_CHECK_CHANCES = (0.0, 0.20, 0.35, 0.50)
_BAD_BUZZ_CARD = "DA_SkillItemV2_0201"
_LUST_DRINK_ID = "DA_Drink_0070"
_EFFECT_NAMES_ZH: dict[str, str] = {
    "goddess_first": "这回合你先选",
    "force_glass": "选这个",
    "kiss_sync": "吻我",
    "no_drink_taunt": "你别喝了",
    "dialogue_only": "台词",
}


def _intoxication_stage(alcohol: float | int, max_alcohol: float | int) -> str:
    ratio = alcohol / max(1, max_alcohol)
    if ratio < 0.35:
        return "A"
    if ratio < 0.70:
        return "B"
    return "C"


@dataclass
class MockGameOptions:
    max_candles: int = 2
    max_alcohol: int = 100
    difficulty: Literal["normal", "hard"] = "normal"
    starting_coins: int = 2
    seed: int = 42
    poll_interval: float = 0.015
    keepalive_interval: float = 0.8
    auto_native_ai_goddess: bool = False
    auto_native_ai_player: bool = False
    native_ai_delay: float = 0.15
    hand_limit: int = 6
    discard_coin_per_card: int = 10
    # v1.2 directive system v2.0 (numbers mirror directives.lua / design §2-§4)
    directives_enabled: bool = True
    dare_enabled: bool = True
    start_with_hypnosis: bool = False
    # Deterministic roll for tests: True/False forces the outcome; None rolls against the chance.
    hypnosis_success: bool | None = None
    hypnosis_min_alcohol: int = 8
    hypnosis_pity_after_cheers: int = 4
    lust_drink_grant_chance: float = 0.75
    force_glass_cap_ratio: float = 0.30
    no_drink_taunt_reward_coins: int = 200
    deal_min_price: int = 10
    deal_max_offers_per_deal: int = 1
    deal_max_accepted_per_match: int = 2
    deal_response_timeout_s: float = 20.0
    deal_counter_timeout_s: float = 15.0
    dare_push_timeout_s: float = 20.0


@dataclass
class MockLuaGameBridge:
    """Simulated Lua Bridge operating strictly through the docs/protocol.md files."""

    ipc_dir: Path
    options: MockGameOptions = field(default_factory=MockGameOptions)

    def __post_init__(self) -> None:
        self.ipc_dir = Path(self.ipc_dir).resolve()
        self.rng = random.Random(self.options.seed)
        self.bridge_session_id = (
            f"{int(time.time())}_{self.rng.randint(0, 0xFFFF):04x}"
        )

        # Protocol state mirrored from Lua
        self._running = False
        self._task: asyncio.Task[None] | None = None
        self._state_seq = 0
        self._server_session_id: str | None = None
        self._next_cmd_seq: dict[Seat, int] = {"player": 1, "goddess": 1}
        self._seat_claimed: dict[Seat, bool] = {"player": False, "goddess": False}
        self._omniscient: bool = False
        self._pure_battle_mode: bool = False
        self._pure_battle_difficulty: Literal["normal", "hard"] = "normal"
        self._fast_forward: bool = False
        self._goddess_can_peek: bool = False
        self._shuffle_window_hold_seconds: float = 0.0
        self._public_history: bool = True
        self._voice_enabled: bool = True
        self._ui_settings_seq: int = 0
        self._last_ui_settings_ack_seq: int = 0
        self._last_emit_monotonic: float = 0.0
        self._dirty: bool = True

        # Observable audit logs for tests
        self.dialogue_log: list[dict[str, Any]] = []
        self.voice_log: list[dict[str, Any]] = []
        self.peek_log: list[dict[str, Any]] = []
        self.fallback_log: list[dict[str, Any]] = []
        self.command_log: list[dict[str, Any]] = []
        self.discard_log: list[dict[str, Any]] = []

        # Event / chat / ack buffers pending next state emission
        self._event_counter = 0
        self._chat_counter = 0
        self._pending_events: list[GameEvent] = []
        self._pending_chats: list[HumanChatMessage] = []
        self._pending_acks: list[CommandAck] = []

        # Game state
        self.match_id = f"mock_match_{self.rng.randint(100, 999)}"
        self.round_number = 0
        self.turn_number = 0
        self.phase = "idle"
        self.active_seat: Seat | None = None
        self.decision_id: str | None = None
        self.decision_type: str | None = None
        self.winner: str | None = None
        self.goddess_optional_window: OptionalDecisionWindow | None = None
        self.goddess_peeked_this_turn = PeekedThisTurn()
        self.rule_selection_turn: bool = False
        self.reroll_cost: int = 100
        self.rule_change_cost: int = 1

        self.takeover_paused = False
        self.paused_seats: list[Seat] = []
        self._ui_goddess_disabled = False

        self.glasses: list[GlassState] = []
        self.player = PlayerState(
            alcohol=0,
            max_alcohol=self.options.max_alcohol,
            intoxication_stage="A",
            candles=self.options.max_candles,
            max_candles=self.options.max_candles,
            coins=self.options.starting_coins,
            souls=[
                NamedItem(
                    id="DA_Soul_SteadyHand",
                    name="Steady Hand",
                    description="Start each match with +1 trick card.",
                )
            ],
            hand=[],
            hand_limit=self.options.hand_limit,
            skill_item_choices=[],
        )
        self.goddess = GoddessState(
            alcohol=0,
            max_alcohol=self.options.max_alcohol,
            intoxication_stage="A",
            candles=self.options.max_candles,
            max_candles=self.options.max_candles,
            souls=[
                NamedItem(
                    id="DA_Soul_VelvetSmile",
                    name="Velvet Smile",
                    description="Femme Soule always inspects one glass per round.",
                )
            ],
            active_rules=[],
            rule_proposal_options=[],
            pending_rule_proposal=None,
        )
        self._turn_entered_at: float = 0.0

        # v1.2 directive system v2.0 state (Python model of directives.lua)
        self._init_directive_state()

        self._start_new_match()

    # --- Lifecycle ---

    async def start(self) -> None:
        if self._running:
            return
        self.ipc_dir.mkdir(parents=True, exist_ok=True)
        self._running = True
        self._emit_state_snapshot()
        self._task = asyncio.create_task(self._loop(), name="mock-lua-bridge")

    async def stop(self) -> None:
        if not self._running:
            return
        self._running = False
        if self._task is not None and not self._task.done():
            self._task.cancel()
            try:
                await self._task
            except asyncio.CancelledError:
                pass
        self._task = None

    async def _loop(self) -> None:
        while self._running:
            try:
                self.tick()
            except Exception:
                logger.exception("MockLuaGameBridge tick error")
            await asyncio.sleep(self.options.poll_interval)

    def tick(self) -> None:
        """Single synchronous Lua poll tick (can be called directly in unit tests)."""
        self._poll_control_file()
        self._drain_commands()
        self._tick_directives()
        self._maybe_run_native_ai()

        now = time.monotonic()
        if (
            self._dirty
            or self._pending_acks
            or self._pending_events
            or self._pending_chats
            or (now - self._last_emit_monotonic) >= self.options.keepalive_interval
        ):
            self._emit_state_snapshot()

    # --- External Test / Human Hooks ---

    def inject_human_chat(
        self, text: str, *, target_seat: str = "all"
    ) -> HumanChatMessage:
        """Simulate the human typing in the Lua-injected UMG EditableText widget."""
        self._chat_counter += 1
        msg = HumanChatMessage(
            chat_id=self._chat_counter,
            sender="human",
            text=text,
            target_seat=target_seat,  # type: ignore[arg-type]
            timestamp=time.time(),
        )
        self._pending_chats.append(msg)
        self._dirty = True
        return msg

    def set_takeover_paused(
        self, paused: bool, *, paused_seats: list[Seat] | None = None
    ) -> None:
        """Simulate toggling the in-game F8 pause/resume hotkey."""
        self.takeover_paused = paused
        self.paused_seats = list(paused_seats) if paused_seats is not None else []
        self._record_event(
            event_type="takeover_pause_toggled",
            actor="human",
            summary=f"Takeover pause set to {paused}.",
            data={"paused": paused, "paused_seats": self.paused_seats},
            visibility="public",
        )
        self._dirty = True

    def is_seat_actively_controlled_by_mcp(self, seat: Seat) -> bool:
        if not self._seat_claimed[seat]:
            return False
        return not self._is_seat_paused(seat)

    def _is_seat_paused(self, seat: Seat) -> bool:
        return (
            self.takeover_paused
            or seat in self.paused_seats
            or (seat == "goddess" and self._ui_goddess_disabled)
        )

    # --- Protocol I/O (Pure-Lua Equivalent) ---

    def apply_glass_modifier(
        self, glass_index: int, *, modifier: str = "multiplier_x2", multiplier: int = 2
    ) -> None:
        """Simulate player applying a card modifier (e.g. 恶魔的祝福 multiplier) to a glass."""
        g = self.glasses[glass_index]
        base = g.abv_default if g.abv_default is not None else (g.abv or 0)
        g.abv_default = base
        g.effective_abv = int(base) * multiplier
        g.abv = g.effective_abv
        if modifier not in g.modifiers:
            g.modifiers.append(modifier)
        self._dirty = True

    def click_ui_settings(
        self,
        *,
        goddess_disabled: bool | None = None,
        goddess_can_peek: bool | None = None,
        pure_battle_mode: bool | None = None,
        fast_forward: bool | None = None,
    ) -> int:
        """Simulate the user clicking in-game UMG control bar toggles (`ui_settings_seq`)."""
        if goddess_disabled is not None:
            self._ui_goddess_disabled = goddess_disabled
        if goddess_can_peek is not None:
            self._goddess_can_peek = bool(goddess_can_peek)
        self._sync_goddess_window()
        if pure_battle_mode is not None:
            self._pure_battle_mode = bool(pure_battle_mode)
        if fast_forward is not None:
            self._fast_forward = bool(fast_forward)
        self._ui_settings_seq += 1
        self._dirty = True
        return self._ui_settings_seq

    def _poll_control_file(self) -> None:
        ctrl_path = self.ipc_dir / "control.json"
        if not ctrl_path.is_file():
            return
        try:
            ctrl = json.loads(ctrl_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return
        if ctrl.get("protocol_version") not in SUPPORTED_PROTOCOL_VERSIONS:
            return

        srv_sess = ctrl.get("server_session_id")
        if srv_sess and srv_sess != self._server_session_id:
            self._server_session_id = srv_sess
            self._next_cmd_seq = {"player": 1, "goddess": 1}

        dbg = ctrl.get("debug") or {}
        new_omni = bool(dbg.get("omniscient", False))
        if new_omni != self._omniscient:
            self._omniscient = new_omni
            self._dirty = True

        # Anti-bounce-back: only accept control.json mode flags once Python has acked
        # our latest local in-game UMG click (`ui_settings_ack_seq >= _ui_settings_seq`).
        ctrl_ack_seq = int(ctrl.get("ui_settings_ack_seq", 0))
        self._last_ui_settings_ack_seq = ctrl_ack_seq
        if self._ui_settings_seq == 0 or (
            ctrl.get("ui_settings_bridge_id") == self.bridge_session_id
            and ctrl_ack_seq >= self._ui_settings_seq
        ):
            new_pure = bool(ctrl.get("pure_battle_mode", False))
            if new_pure != self._pure_battle_mode:
                self._pure_battle_mode = new_pure
                self._dirty = True
            pure_battle_config = ctrl.get("pure_battle") or {}
            difficulty = "hard" if pure_battle_config.get("difficulty") == "hard" else "normal"
            if difficulty != self._pure_battle_difficulty:
                self._pure_battle_difficulty = difficulty
                self._dirty = True

            new_ff = bool(ctrl.get("fast_forward", False))
            if new_ff != self._fast_forward:
                self._fast_forward = new_ff
                self._dirty = True

            new_peek = bool(ctrl.get("goddess_can_peek", False))
            if new_peek != self._goddess_can_peek:
                self._goddess_can_peek = new_peek
                self._dirty = True

        self._shuffle_window_hold_seconds = float(
            ctrl.get("shuffle_window_hold_seconds", 0.0)
        )
        self._public_history = bool(ctrl.get("public_history", True))
        self._voice_enabled = bool(ctrl.get("voice_enabled", True))

        seats_data = ctrl.get("seats") or {}
        now = time.time()
        for seat in ("player", "goddess"):
            s_info = seats_data.get(seat) or {}
            claimed_flag = bool(s_info.get("claimed", False))
            heartbeat_at = float(s_info.get("heartbeat_at", 0.0))
            ttl = float(s_info.get("ttl_seconds", 10.0))
            active = claimed_flag and ((now - heartbeat_at) <= ttl)
            if active != self._seat_claimed[seat]:
                self._seat_claimed[seat] = active
                self._dirty = True
        self._sync_goddess_window()

    def _drain_commands(self) -> None:
        if not self._server_session_id:
            return
        for seat in ("player", "goddess"):
            while True:
                seq = self._next_cmd_seq[seat]
                path = (
                    self.ipc_dir
                    / f"cmd_{self._server_session_id}_{seat}_{seq:08d}.json"
                )
                if not path.is_file():
                    break
                try:
                    cmd = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    break
                try:
                    path.unlink(missing_ok=True)
                except OSError:
                    pass
                self._next_cmd_seq[seat] = seq + 1
                self._handle_command(seat, cmd)

    def _emit_state_snapshot(self) -> None:
        self._state_seq += 1
        self._last_emit_monotonic = time.monotonic()
        self._dirty = False

        # Mirror Lua-side Fog-of-War source suppression when omniscient is false:
        # Note that the raw snapshot carries both known_by_player & known_by_goddess
        # so the MCP Server can project per seat without leaking between seats.
        seat_states = {
            "player": "mcp"
            if self.is_seat_actively_controlled_by_mcp("player")
            else "human",
            "goddess": "mcp"
            if self.is_seat_actively_controlled_by_mcp("goddess")
            else "native_ai",
        }

        player = self.player.model_copy(deep=True)
        player.hand.extend(self._hypnosis_trick_cards())
        snapshot = RawStateSnapshot(
            protocol_version=PROTOCOL_VERSION,
            bridge_session_id=self.bridge_session_id,
            seq=self._state_seq,
            sent_at=time.time(),
            game=GameInfo(
                in_match=(self.phase != "idle"),
                match_id=self.match_id,
                round_number=self.round_number,
                turn_number=self.turn_number,
                phase=self.phase,
                active_seat=self.active_seat,
                decision_id=self.decision_id,
                decision_type=self.decision_type,
                winner=self.winner,  # type: ignore[arg-type]
                difficulty=self._difficulty(),
                pure_battle_mode=self._pure_battle_mode,
                fast_forward=self._fast_forward,
            ),
            goddess_optional_window=(
                self.goddess_optional_window.model_copy(deep=True)
                if self.goddess_optional_window is not None
                else None
            ),
            ui_settings=(
                UISettingsSync(
                    seq=self._ui_settings_seq,
                    goddess_can_peek=self._goddess_can_peek,
                    pure_battle_mode=self._pure_battle_mode,
                    fast_forward=self._fast_forward,
                )
                if self._ui_settings_seq > 0
                else None
            ),
            takeover_control=TakeoverControl(
                paused=self.takeover_paused,
                hotkey="F8",
                paused_seats=(
                    [*self.paused_seats, "goddess"]
                    if self._ui_goddess_disabled and "goddess" not in self.paused_seats
                    else list(self.paused_seats)
                ),
                seat_states=seat_states,
            ),
            table=TableState(
                glasses=[g.model_copy(deep=True) for g in self.glasses],
                goddess_peeked_this_turn=self.goddess_peeked_this_turn.model_copy(
                    deep=True
                ),
                goddess_peek_blocked_reason=self._peek_blocked_reason(),
                reroll_cost=self.reroll_cost,
                reroll_count=getattr(self, "reroll_count", None),
                free_rerolls_per_turn=getattr(self, "free_rerolls_per_turn", None),
                reroll_cost_schedule=getattr(self, "reroll_cost_schedule", None),
                rule_change_cost=getattr(self, "rule_change_cost", None),
                rule_change_cost_schedule=getattr(self, "rule_change_cost_schedule", None),
                trick_tax_cost=getattr(self, "trick_tax_cost", None),
                dealt_drinks=getattr(self, "dealt_drinks", None),
            ),
            player=player,
            goddess=self.goddess.model_copy(deep=True),
            legal_actions=self._compute_legal_actions(),
            directives=self._directives_snapshot(),
            events=list(self._pending_events),
            human_chat_events=list(self._pending_chats),
            command_acks=list(self._pending_acks),
        )
        self._pending_events.clear()
        self._pending_chats.clear()
        self._pending_acks.clear()

        tmp_path = (
            self.ipc_dir
            / f"state_{self.bridge_session_id}_{self._state_seq:08d}.tmp"
        )
        dst_path = (
            self.ipc_dir
            / f"state_{self.bridge_session_id}_{self._state_seq:08d}.json"
        )
        raw = snapshot.model_dump_json().encode("utf-8")
        with tmp_path.open("wb") as fh:
            fh.write(raw)
            fh.flush()
        os.rename(tmp_path, dst_path)

        # Best-effort rolling cleanup (matches docs/protocol.md section 3.1)
        if self._state_seq > 30:
            old_path = (
                self.ipc_dir
                / f"state_{self.bridge_session_id}_{self._state_seq - 30:08d}.json"
            )
            try:
                old_path.unlink(missing_ok=True)
            except OSError:
                pass

    # --- Command Execution ---

    def _record_dialogue(
        self,
        seat: Seat,
        dialogue: dict[str, Any] | None,
        action: str,
        params: dict[str, Any] | None = None,
    ) -> None:
        voice_id = (dialogue or {}).get("voice_id") or (params or {}).get("voice_id")
        voice_path = (dialogue or {}).get("voice_asset_path") or (params or {}).get(
            "voice_asset_path"
        )
        if voice_id or voice_path:
            self.voice_log.append(
                {
                    "seat": seat,
                    "action": action,
                    "voice_id": voice_id,
                    "voice_asset_path": voice_path,
                    "timestamp": time.time(),
                }
            )
        if not dialogue:
            return
        text = str(dialogue.get("text", "")).strip()
        if not text:
            return
        emotion = dialogue.get("emotion")
        entry = {
            "seat": seat,
            "text": text,
            "emotion": emotion,
            "voice_id": voice_id,
            "voice_asset_path": voice_path,
            "action": action,
            "timestamp": time.time(),
        }
        self.dialogue_log.append(entry)
        if seat == "goddess":
            self._on_goddess_dialogue(text)
        self._record_event(
            event_type="dialogue",
            actor=seat,
            summary=f"{seat}: {text}",
            data={"text": text, "emotion": emotion},
            visibility="public",
        )

    def _ack(
        self,
        cmd: dict[str, Any],
        seat: Seat,
        status: str,
        *,
        error_code: str | None = None,
        message: str = "",
        data: dict[str, Any] | None = None,
    ) -> None:
        self._pending_acks.append(
            CommandAck(
                cmd_id=str(cmd.get("cmd_id", "")),
                seat=seat,
                seq=int(cmd.get("seq", 0)),
                status=status,  # type: ignore[arg-type]
                error_code=error_code,
                message=message,
                data=data,
            )
        )
        self._dirty = True

    def _handle_command(self, seat: Seat, cmd: dict[str, Any]) -> None:
        self.command_log.append({"seat": seat, "cmd": cmd})
        action = str(cmd.get("action", ""))
        params = cmd.get("params") or {}
        dialogue = cmd.get("dialogue")
        cmd_decision_id = cmd.get("decision_id")

        if seat == "goddess" and self._ui_goddess_disabled:
            self._ack(cmd, seat, "error", error_code="TAKEOVER_PAUSED", message="Native Goddess mode.")
            return

        if action == "say_dialogue":
            self._record_dialogue(
                seat,
                dialogue
                or {"text": params.get("text", ""), "emotion": params.get("emotion")},
                action="say_dialogue",
                params=params,
            )
            if seat == "goddess" and params.get("close_shuffle_window"):
                self._close_shuffle_window()
            self._ack(cmd, seat, "ok", message="Dialogue displayed in widget.")
            return

        if action == "pass_window" and seat == "goddess":
            self._close_shuffle_window()
            self._ack(cmd, seat, "ok", message="Passed post-shuffle perception window.")
            return

        if action == "peek" and seat == "goddess":
            self._handle_goddess_peek(cmd, params, dialogue)
            return

        if action in ("offer_deal", "respond_deal_counter", "respond_deal"):
            self._handle_deal_command(seat, cmd, action, params, dialogue)
            return

        if action == "push_glass":
            if seat != "goddess":
                self._ack(cmd, seat, "error", error_code="WRONG_PHASE", message="push_glass is goddess-only.")
                return
            self._handle_push_glass(cmd, params, dialogue)
            return

        if action == "fallback_turn":
            if cmd_decision_id != self.decision_id or self.active_seat != seat:
                self._ack(cmd, seat, "ok", message="Decision already resolved.")
                return
            self.fallback_log.append(
                {
                    "seat": seat,
                    "decision_id": cmd_decision_id,
                    "reason": params.get("reason", "turn_timeout"),
                    "timestamp": time.time(),
                }
            )
            self._execute_native_fallback(seat, reason=str(params.get("reason", "turn_timeout")))
            self._ack(cmd, seat, "ok", message="Executed native fallback turn.")
            return

        # Gameplay actions require active turn & unpaused takeover
        if self._is_seat_paused(seat):
            self._ack(
                cmd,
                seat,
                "error",
                error_code="TAKEOVER_PAUSED",
                message="Takeover is paused by in-game hotkey.",
            )
            return

        if self.active_seat != seat or cmd_decision_id != self.decision_id:
            self._ack(
                cmd,
                seat,
                "error",
                error_code="STALE_DECISION",
                message=(
                    f"Expected active_seat={self.active_seat}, decision_id={self.decision_id}."
                ),
            )
            return

        # Inline dialogue injection before/alongside action
        self._record_dialogue(seat, dialogue, action=action, params=params)

        if seat == "player":
            self._handle_player_action(cmd, action, params)
        else:
            self._handle_goddess_action(cmd, action, params)

    def set_rule_selection_turn(self, active: bool) -> None:
        """Toggle rule_selection_turn flag (blocks Goddess peek even if active_rules is empty)."""
        self.rule_selection_turn = bool(active)
        if self.rule_selection_turn:
            self._close_shuffle_window()
        self._dirty = True

    def _peek_blocked_reason(self) -> str | None:
        if self.no_peek:
            return "no_peek_deal"
        if self.rule_selection_turn:
            return "rule_selection_turn"
        if len(self.goddess.active_rules) > 0:
            return "rule_active_turn"
        return None

    def _open_shuffle_window(self) -> None:
        if self._goddess_mode() != "hell" or self._peek_blocked_reason() is not None:
            self.goddess_optional_window = None
            return
        self.goddess_optional_window = OptionalDecisionWindow(
            window="shuffle",
            window_id=(
                f"{self.match_id}_r{self.round_number}_t{self.turn_number}_goddess_shuffle_window"
            ),
            open=True,
            opened_at=time.time(),
            can_peek=True,
        )
        self._dirty = True

    def _sync_goddess_window(self) -> None:
        if self._goddess_mode() != "hell":
            self._close_shuffle_window()
        elif (
            self.phase == "player_turn"
            and self.goddess_optional_window is None
            and not self._cards_played_this_deal
            and not any(glass.consumed for glass in self.glasses)
        ):
            self._open_shuffle_window()

    def _close_shuffle_window(self) -> None:
        if self.goddess_optional_window is not None and self.goddess_optional_window.open:
            self.goddess_optional_window.open = False
            self.goddess_optional_window.can_peek = False
            for g in self.glasses:
                if not g.consumed:
                    g.peeked_by_goddess = False
            self._dirty = True

    def _handle_goddess_peek(
        self,
        cmd: dict[str, Any],
        params: dict[str, Any],
        dialogue: dict[str, Any] | None,
    ) -> None:
        if not self._goddess_can_peek:
            self._ack(
                cmd,
                "goddess",
                "error",
                error_code="PEEK_DISABLED",
                message="Goddess peek is disabled.",
            )
            return
        if self._is_seat_paused("goddess"):
            self._ack(
                cmd,
                "goddess",
                "error",
                error_code="TAKEOVER_PAUSED",
                message="Takeover is paused by in-game hotkey.",
            )
            return

        blocked_reason = self._peek_blocked_reason()
        if blocked_reason is not None:
            self._ack(
                cmd,
                "goddess",
                "error",
                error_code="PEEK_DISABLED_ON_RULE_TURN",
                message=f"Goddess peek is disabled on this turn ({blocked_reason}).",
            )
            return

        window = str(params.get("window", "shuffle"))
        cmd_did = cmd.get("decision_id")
        if window == "select" or self.phase == "goddess_turn":
            self._ack(
                cmd,
                "goddess",
                "error",
                error_code="PEEK_NOT_ALLOWED_IN_PHASE",
                message="Goddess can only peek once right after shuffle before player acts (not during goddess_turn).",
            )
            return
        if (
            self.goddess_optional_window is None
            or not self.goddess_optional_window.open
            or (cmd_did and cmd_did != self.goddess_optional_window.window_id)
        ):
            self._ack(
                cmd,
                "goddess",
                "error",
                error_code="WINDOW_CLOSED",
                message="Shuffle peek window already closed.",
            )
            return
        if self.goddess_peeked_this_turn.shuffle:
            self._ack(
                cmd,
                "goddess",
                "error",
                error_code="ALREADY_PEEKED_THIS_TURN",
                message="Goddess has already peeked once this turn.",
            )
            return

        window = "shuffle"
        self.goddess_peeked_this_turn.shuffle = True
        self.goddess_optional_window.can_peek = False

        self._record_dialogue("goddess", dialogue, action="peek", params=params)

        peeked_snapshot: list[dict[str, Any]] = []
        for g in self.glasses:
            if not g.consumed:
                g.peeked_by_goddess = True
                # Strictly base drink ONLY (never set effects_known_by_goddess)
                peeked_snapshot.append(
                    {
                        "index": g.index,
                        "position": g.position,
                        "drink_id": g.drink_id,
                        "drink_name": g.drink_name,
                        "abv_default": (
                            g.abv_default if g.abv_default is not None else g.abv
                        ),
                        "tp": g.tp,
                    }
                )

        self.goddess.shuffle_peek_memory = {
            "round": self.round_number,
            "turn": self.turn_number,
            "window_id": self.goddess_optional_window.window_id,
            "peeked_at": "shuffle",
            "glasses": peeked_snapshot,
        }

        self.peek_log.append(
            {
                "window": window,
                "round": self.round_number,
                "turn": self.turn_number,
                "glasses": peeked_snapshot,
                "timestamp": time.time(),
            }
        )
        self._record_event(
            event_type="goddess_peeked",
            actor="goddess",
            summary="Femme Soule peeked at the glasses (shuffle window).",
            data={"window": "shuffle"},
            visibility="public",
        )
        if params.get("close_shuffle_window"):
            self._close_shuffle_window()
        self._ack(cmd, "goddess", "ok", message="Goddess peeked (shuffle window).")

    def _handle_player_action(
        self, cmd: dict[str, Any], action: str, params: dict[str, Any]
    ) -> None:
        if action == "play_hypnosis":
            self._handle_play_hypnosis(cmd, params)
            return
        if action == "choose_hypnosis_effect":
            self._handle_choose_effect(cmd, params)
            return
        if action == "play_trick_card" and self.phase == "player_turn":
            self._close_shuffle_window()
            card_index = params.get("card_index")
            target_glass = params.get("target_glass")
            if not isinstance(card_index, int) or not (0 <= card_index < len(self.player.hand)):
                self._ack(
                    cmd, "player", "error", error_code="INVALID_ACTION", message="Invalid card_index."
                )
                return
            card = self.player.hand[card_index]
            if not card.playable or self.player.alcohol < card.min_alcohol:
                self._ack(
                    cmd, "player", "error", error_code="INVALID_ACTION", message="Card not playable."
                )
                return
            blocked = self._player_card_block(card.id)
            if blocked is not None:
                self._ack(cmd, "player", "error", error_code=blocked[0], message=blocked[1])
                return

            if card.requires_target_glass:
                if (
                    not isinstance(target_glass, int)
                    or not (0 <= target_glass < len(self.glasses))
                    or self.glasses[target_glass].consumed
                ):
                    self._ack(
                        cmd,
                        "player",
                        "error",
                        error_code="INVALID_ACTION",
                        message="Valid unconsumed target_glass required.",
                    )
                    return

            # Remove card & re-index hand
            played = self.player.hand.pop(card_index)
            for idx, c in enumerate(self.player.hand):
                c.index = idx
            self._on_player_card_played(played.id)

            # Record A4 public history (fog_of_war strips target_glass for Goddess)
            trick_rec: dict[str, Any] = {
                "round": self.round_number,
                "turn": self.turn_number,
                "card_id": played.id,
                "card_name": played.name,
            }
            if target_glass is not None:
                trick_rec["target_glass"] = target_glass
            self.player.tricks_used.append(trick_rec)

            if played.id in ("DA_SkillItemV2_Peek", _CHECK_CARD) and target_glass is not None:
                g = self.glasses[target_glass]
                g.known_by_player = True
                if played.id == _CHECK_CARD:
                    self._check_extra_reveal(played.rank or 1)
                self._record_event(
                    event_type="trick_card_played",
                    actor="player",
                    summary=f"Darling peeked at glass #{target_glass}: {g.drink_name} ({g.abv}% ABV).",
                    data={
                        "card_id": played.id,
                        "card_name": played.name,
                        "target_glass": target_glass,
                        "drink_id": g.drink_id,
                        "abv": g.abv,
                    },
                    visibility="public",
                )
            elif played.id == "DA_SkillItemV2_0004" and target_glass is not None:
                self.apply_glass_modifier(
                    target_glass, modifier="multiplier_x2", multiplier=2
                )
                self._record_event(
                    event_type="trick_card_played",
                    actor="player",
                    summary=f"Darling blessed glass #{target_glass} (x2 ABV).",
                    data={
                        "card_id": played.id,
                        "card_name": played.name,
                        "target_glass": target_glass,
                    },
                    visibility="public",
                )
            elif played.id == "DA_SkillItemV2_SoberPill":
                self.player.alcohol = max(0, self.player.alcohol - 25)
                self.player.intoxication_stage = _intoxication_stage(
                    self.player.alcohol, self.player.max_alcohol
                )
                self._record_event(
                    event_type="trick_card_played",
                    actor="player",
                    summary="Darling used Sobering Mint (-25 alcohol).",
                    data={
                        "card_id": played.id,
                        "card_name": played.name,
                        "alcohol": self.player.alcohol,
                    },
                    visibility="public",
                )
            elif played.id == "DA_SkillItemV2_Spill" and target_glass is not None:
                g = self.glasses[target_glass]
                g.consumed = True
                g.known_by_player = True
                g.known_by_goddess = True
                g.effects_known_by_goddess = True
                self._record_event(
                    event_type="trick_card_played",
                    actor="player",
                    summary=f"Darling spilled glass #{target_glass} ({g.drink_name}).",
                    data={
                        "card_id": played.id,
                        "card_name": played.name,
                        "target_glass": target_glass,
                    },
                    visibility="public",
                )
                if self._all_glasses_consumed():
                    self._settle_round()
                    self._ack(cmd, "player", "ok", message=f"Played {played.name}.")
                    return
            elif played.id == _PUKEY_KISS:
                self._pukey_kiss_pending = True
                self._pukey_kiss_clear_rank = played.rank or 1
                self._record_event(
                    event_type="trick_card_played",
                    actor="player",
                    summary=f"Darling played {played.name}.",
                    data={"card_id": played.id, "card_name": played.name},
                    visibility="public",
                )
                self._advance_decision("player_select_glass", "player", "select_glass")
                self._ack(cmd, "player", "ok", message=f"Played {played.name}.")
                return

            # Still player's turn to select a glass (advance decision_id!)
            self._advance_decision("player_turn", "player", "player_turn_action")
            self._ack(cmd, "player", "ok", message=f"Played {played.name}.")
            return

        if action == "select_glass" and self.phase in ("player_turn", "player_select_glass"):
            glass_index = params.get("glass_index")
            if (
                not isinstance(glass_index, int)
                or not (0 <= glass_index < len(self.glasses))
                or self.glasses[glass_index].consumed
            ):
                self._ack(
                    cmd, "player", "error", error_code="INVALID_ACTION", message="Invalid glass_index."
                )
                return
            blocked = self._player_select_block(glass_index)
            if blocked is not None:
                self._ack(cmd, "player", "error", error_code=blocked[0], message=blocked[1])
                return
            self._close_shuffle_window()
            self._drink_player_pick(glass_index)
            self._ack(cmd, "player", "ok", message=f"Player drank glass #{glass_index}.")
            return

        if action == "respond_rule_proposal" and self.phase == "player_respond_rule":
            decision = str(params.get("decision", "")).lower()
            proposal = self.goddess.pending_rule_proposal
            if decision not in ("accept", "reject", "reroll") or proposal is None:
                self._ack(
                    cmd, "player", "error", error_code="INVALID_ACTION", message="Invalid rule decision."
                )
                return
            if decision == "reroll":
                paid = self.rule_change_cost
                if self.player.coins < paid:
                    self._ack(
                        cmd,
                        "player",
                        "error",
                        error_code="INVALID_ACTION",
                        message="No coins available to reroll.",
                    )
                    return
                self.player.coins -= paid
                self._paid_rule_reroll = (proposal.id, paid)
                self._record_event(
                    event_type="rule_rerolled",
                    actor="player",
                    summary=f"Darling spent {paid} coin(s) to reroll '{proposal.name}'.",
                    data={"rule_id": proposal.id, "paid": paid, "coins_left": self.player.coins},
                    visibility="public",
                )
                self.goddess.pending_rule_proposal = None
                self._enter_goddess_propose_rule()
                self._ack(cmd, "player", "ok", message="Rule rerolled; Goddess proposes again.")
                return

            if decision == "accept":
                self.goddess.active_rules.append(proposal)
                self._record_event(
                    event_type="rule_accepted",
                    actor="player",
                    summary=f"Darling accepted rule '{proposal.name}'.",
                    data={"rule_id": proposal.id},
                    visibility="public",
                )
            else:
                self._record_event(
                    event_type="rule_rejected",
                    actor="player",
                    summary=f"Darling rejected rule '{proposal.name}'.",
                    data={"rule_id": proposal.id},
                    visibility="public",
                )
            self.goddess.pending_rule_proposal = None
            self._enter_player_choose_skill_item()
            self._ack(cmd, "player", "ok", message=f"Rule proposal {decision}ed.")
            return

        if action == "choose_skill_item" and self.phase == "player_choose_skill_item":
            item_index = params.get("item_index")
            if not isinstance(item_index, int) or not (
                0 <= item_index < len(self.player.skill_item_choices)
            ):
                self._ack(
                    cmd, "player", "error", error_code="INVALID_ACTION", message="Invalid item_index."
                )
                return
            chosen = self.player.skill_item_choices[item_index]
            self.player.skill_item_choices = []
            self._add_trick_card_to_hand(chosen)
            self._record_event(
                event_type="skill_item_chosen",
                actor="player",
                summary=f"Darling chose skill item '{chosen.name}'.",
                data={"item_id": chosen.id},
                visibility="player",
            )
            self._after_draw()
            self._ack(cmd, "player", "ok", message=f"Chose skill item '{chosen.name}'.")
            return

        if action == "discard_cards" and self.phase == "player_discard":
            raw = params.get("card_indices")
            required = self.player.discard_required
            valid = self._discard_valid_indices()
            if not isinstance(raw, list) or not all(
                isinstance(i, int) and not isinstance(i, bool) for i in raw
            ):
                self._ack(
                    cmd, "player", "error", error_code="INVALID_ARGUMENT",
                    message="card_indices must be a list of integers.",
                )
                return
            if len(set(raw)) != len(raw):
                self._ack(
                    cmd, "player", "error", error_code="DUPLICATE_CARD_INDEX",
                    message="card_indices must be distinct.",
                )
                return
            bad = [i for i in raw if i not in valid]
            if bad:
                self._ack(
                    cmd, "player", "error", error_code="INVALID_CARD_INDEX",
                    message=f"card index(es) {bad} not discardable (valid={valid}).",
                )
                return
            if len(raw) != required:
                self._ack(
                    cmd, "player", "error", error_code="WRONG_DISCARD_COUNT",
                    message=f"Must discard exactly {required} card(s); got {len(raw)}.",
                )
                return
            names = self._discard_cards(list(raw), source="mcp")
            self._start_round()
            self._ack(cmd, "player", "ok", message=f"Discarded {len(raw)} card(s): {', '.join(names)}")
            return

        self._ack(
            cmd,
            "player",
            "error",
            error_code="INVALID_ACTION",
            message=f"Action '{action}' invalid for phase '{self.phase}'.",
        )

    def _handle_goddess_action(
        self, cmd: dict[str, Any], action: str, params: dict[str, Any]
    ) -> None:
        if action == "select_glass" and self.phase == "goddess_turn":
            glass_index = params.get("glass_index")
            if (
                not isinstance(glass_index, int)
                or not (0 <= glass_index < len(self.glasses))
                or self.glasses[glass_index].consumed
            ):
                self._ack(
                    cmd, "goddess", "error", error_code="INVALID_ACTION", message="Invalid glass_index."
                )
                return
            allowed = self._goddess_allowed_positions()
            if allowed is not None and self.glasses[glass_index].position not in allowed:
                self._ack(
                    cmd,
                    "goddess",
                    "error",
                    error_code="DIRECTIVE_VIOLATION",
                    message=f"催眠/敢留约束：你只能选 {allowed} 位置的杯子。",
                )
                return
            message = self._resolve_goddess_pick(glass_index)
            self._ack(cmd, "goddess", "ok", message=message)
            return

        if action == "propose_rule" and self.phase == "goddess_propose_rule":
            rule_index = params.get("rule_index")
            rule_id = params.get("rule_id")
            chosen: NamedItem | None = None
            if isinstance(rule_index, int) and 0 <= rule_index < len(
                self.goddess.rule_proposal_options
            ):
                chosen = self.goddess.rule_proposal_options[rule_index]
            elif isinstance(rule_id, str):
                for opt in self.goddess.rule_proposal_options:
                    if opt.id == rule_id:
                        chosen = opt
                        break
            if chosen is None:
                self._ack(
                    cmd, "goddess", "error", error_code="INVALID_ACTION", message="Invalid rule choice."
                )
                return
            if self._directives_on() and self._paid_rule_reroll is None:
                self._cooling_rule_id = chosen.id
            self.goddess.rule_proposal_options = []
            self.goddess.pending_rule_proposal = chosen
            self._record_event(
                event_type="rule_proposed",
                actor="goddess",
                summary=f"Femme Soule proposed rule '{chosen.name}': {chosen.description}",
                data={"rule_id": chosen.id, "name": chosen.name},
                visibility="public",
            )
            self._refund_duplicate_rule(chosen.id)
            self._advance_decision(
                "player_respond_rule", "player", "respond_rule_proposal"
            )
            self._ack(cmd, "goddess", "ok", message=f"Proposed rule '{chosen.name}'.")
            return

        self._ack(
            cmd,
            "goddess",
            "error",
            error_code="INVALID_ACTION",
            message=f"Action '{action}' invalid for phase '{self.phase}'.",
        )

    # --- Core Tabletop Duel Simulation ---

    def _record_event(
        self,
        *,
        event_type: str,
        actor: str | None,
        summary: str,
        data: dict[str, Any],
        visibility: str = "public",
    ) -> None:
        self._event_counter += 1
        self._pending_events.append(
            GameEvent(
                event_id=self._event_counter,
                type=event_type,
                actor=actor,
                summary=summary,
                data=data,
                visibility=visibility,  # type: ignore[arg-type]
                timestamp=time.time(),
            )
        )
        self._dirty = True

    def _add_trick_card_to_hand(self, item: NamedItem) -> None:
        requires_target = item.id in ("DA_SkillItemV2_Peek", "DA_SkillItemV2_Spill", _CHECK_CARD)
        self.player.hand.append(
            TrickCard(
                index=len(self.player.hand),
                id=item.id,
                name=item.name,
                description=item.description,
                playable=True,
                requires_target_glass=requires_target,
                min_alcohol=0,
            )
        )

    # --- Hand overflow (mirrors Lua tick_hand_overflow / player_discard) ---

    def _discard_valid_indices(self) -> list[int]:
        required = max(1, self.player.discard_required)
        hand = [*self.player.hand, *self._hypnosis_trick_cards()]
        valid = [c.index for c in hand if not _is_passive_card(c.id)]
        if len(valid) < required:
            valid = [c.index for c in hand]
        return valid

    def _after_draw(self) -> None:
        """After a card draw: enter player_discard (MCP player) or auto-discard (native), then next round."""
        if self._pukey_kiss_clear_rank is not None:
            checks = [card for card in self.player.hand if card.id == _CHECK_CARD]
            self.player.hand = checks[: self._pukey_kiss_clear_rank - 1]
            for index, card in enumerate(self.player.hand):
                card.index = index
            self._pukey_kiss_clear_rank = None
        limit = self.player.hand_limit
        overflow = len(self.player.hand) + len(self.mod_hand) - limit if limit is not None else 0
        if overflow <= 0:
            self._start_round()
            return
        self.player.discard_required = overflow
        if self.is_seat_actively_controlled_by_mcp("player"):
            self._record_event(
                event_type="hand_overflow",
                actor="player",
                summary=f"Hand exceeds the limit: choose {overflow} card(s) to discard.",
                data={"phase": "player_discard", "required_count": overflow, "hand_limit": limit},
                visibility="player",
            )
            self._advance_decision("player_discard", "player", "discard_cards")
            return
        self._auto_discard(source="native_ai")
        self._start_round()

    def enter_hand_overflow(self, cards: list[tuple[str, str]], *, hand_limit: int | None = None) -> None:
        """Test helper: replace the hand with `cards` [(id, name), ...] and resolve the draw overflow."""
        if hand_limit is not None:
            self.player.hand_limit = hand_limit
        self.player.hand = []
        self.player.skill_item_choices = []
        for cid, name in cards:
            self._add_trick_card_to_hand(NamedItem(id=cid, name=name))
        self._close_shuffle_window()
        self._after_draw()

    def _auto_discard(self, *, source: str) -> list[str]:
        picks = pick_fallback_discards(
            [*self.player.hand, *self._hypnosis_trick_cards()],
            max(1, self.player.discard_required),
            self._discard_valid_indices(),
        )
        return self._discard_cards(picks, source=source)

    def _discard_cards(self, indices: list[int], *, source: str) -> list[str]:
        doomed = set(indices)
        hand = [*self.player.hand, *self._hypnosis_trick_cards()]
        names = [hand[i].name for i in sorted(doomed)]
        native_count = len(self.player.hand)
        self.mod_hand = [
            card_id for i, card_id in enumerate(self.mod_hand, native_count) if i not in doomed
        ]
        self.player.hand = [c for c in self.player.hand if c.index not in doomed]
        for idx, c in enumerate(self.player.hand):
            c.index = idx
        self.player.coins += self.options.discard_coin_per_card * (native_count - len(self.player.hand))
        self.player.discard_required = 0
        self.discard_log.append({"indices": sorted(doomed), "names": names, "source": source})
        self._record_event(
            event_type="hand_overflow_discarded",
            actor="player",
            summary=f"Darling discarded {len(doomed)} card(s) to the hand limit.",
            data={"count": len(doomed)},
            visibility="public",
        )
        self._record_event(
            event_type="hand_overflow_discarded_cards",
            actor="player",
            summary="Discarded: " + ", ".join(names),
            data={"card_indices": sorted(doomed), "card_names": names, "source": source},
            visibility="player",
        )
        return names

    def _start_new_match(self) -> None:
        self._add_trick_card_to_hand(_SKILL_POOL[0])  # Sly Peek
        self._add_trick_card_to_hand(_SKILL_POOL[1])  # Sobering Mint
        self._start_round()

    def _start_round(self) -> None:
        self.round_number += 1
        self.rule_selection_turn = False
        self._directives_on_deal_start()
        self.player.alcohol = 0
        self.player.intoxication_stage = "A"
        self.goddess.alcohol = 0
        self.goddess.intoxication_stage = "A"
        self.goddess_peeked_this_turn = PeekedThisTurn()
        self.goddess.shuffle_peek_memory = None

        # Generate 3 deterministic-seeded glasses with asymmetric Fog of War:
        # glass 0 (left) known by player only, glass 1 (center) known by goddess only,
        # glass 2 (right) unknown to both
        picks = [self.rng.choice(_DRINK_POOL) for _ in range(3)]
        # Guarantee at least one strong drink so matches conclude briskly
        picks[2] = _DRINK_POOL[-1]
        positions = ("left", "center", "right")
        self.glasses = [
            GlassState(
                index=0,
                position=positions[0],
                consumed=False,
                known_by_player=True,
                known_by_goddess=False,
                drink_id=picks[0][0],
                drink_name=picks[0][1],
                abv_default=picks[0][2],
                effective_abv=picks[0][2],
                abv=picks[0][2],
                tp=max(0, picks[0][2] // 10),
                effects=list(picks[0][3]),
                modifiers=[],
            ),
            GlassState(
                index=1,
                position=positions[1],
                consumed=False,
                known_by_player=False,
                known_by_goddess=True,
                drink_id=picks[1][0],
                drink_name=picks[1][1],
                abv_default=picks[1][2],
                effective_abv=picks[1][2],
                abv=picks[1][2],
                tp=max(0, picks[1][2] // 10),
                effects=list(picks[1][3]),
                modifiers=[],
            ),
            GlassState(
                index=2,
                position=positions[2],
                consumed=False,
                known_by_player=False,
                known_by_goddess=False,
                drink_id=picks[2][0],
                drink_name=picks[2][1],
                abv_default=picks[2][2],
                effective_abv=picks[2][2],
                abv=picks[2][2],
                tp=max(0, picks[2][2] // 10),
                effects=list(picks[2][3]),
                modifiers=[],
            ),
        ]
        self._record_event(
            event_type="round_started",
            actor=None,
            summary=f"Round {self.round_number} started with 3 fresh glasses.",
            data={"round_number": self.round_number},
            visibility="public",
        )
        self._advance_decision("player_turn", "player", "player_turn_action")
        self._open_shuffle_window()

    def _drink_player_pick(self, glass_index: int) -> None:
        effect = (self.hyp_active_effect or {}).get("effect")
        self._consume_glass(
            "player",
            glass_index,
            goddess_follow_up=self._on_player_lock_glass(glass_index),
            end_table=effect in ("goddess_first", "force_glass", "no_drink_taunt"),
        )

    def _resolve_goddess_pick(self, glass_index: int) -> str:
        effect = self.hyp_active_effect or {}
        if effect.get("effect") == "goddess_first" and effect.get("stage") == "awaiting_goddess":
            position = self.glasses[glass_index].position
            effect.update(stage="goddess_locked", goddess_position=position)
            self._goddess_first_glass = glass_index
            self.glasses[glass_index].known_by_player = True
            self.glasses[glass_index].known_by_goddess = True
            self._dir_event(
                "goddess_first_locked",
                f"梵先拿走了【{_POS_LABEL.get(position or '', '?')}】那杯。",
                {"position": position},
                actor="goddess",
            )
            self._advance_decision("player_select_glass", "player", "select_glass")
            return f"Goddess locked glass #{glass_index}."
        self._fallback_exact_lines()
        self._consume_glass("goddess", glass_index)
        return f"Goddess drank glass #{glass_index}."

    def _consume_glass(
        self,
        seat: Seat,
        glass_index: int,
        *,
        goddess_follow_up: int | None = None,
        end_table: bool = False,
    ) -> None:
        """Drink the selected glass and settle any preassigned Goddess pick."""
        g = self.glasses[glass_index]
        g.consumed = True
        g.known_by_player = True
        g.known_by_goddess = True
        g.effects_known_by_goddess = True
        abv = int(g.effective_abv if g.effective_abv is not None else (g.abv or 0))
        # Apply active rule bonuses
        active_ids = {r.id for r in self.goddess.active_rules}
        if "DA_FamSkillItem_DoubleShot" in active_ids and "high_proof" in g.effects:
            abv += 15
        if "DA_FamSkillItem_NoWater" in active_ids and abv == 0:
            abv += 10

        actor_state = self.player if seat == "player" else self.goddess
        if seat == "goddess":
            abv = self._adjust_goddess_gain(g, abv)
        elif self._pukey_kiss_pending:
            self._pukey_kiss_pending = False
            abv = self._settle_pukey_kiss(abv)
        actor_state.alcohol += abv
        actor_state.intoxication_stage = _intoxication_stage(
            actor_state.alcohol, actor_state.max_alcohol
        )
        history_entry = {
            "round": self.round_number,
            "turn": self.turn_number,
            "glass_index": glass_index,
            "position": g.position,
            "drink_id": g.drink_id,
            "drink_name": g.drink_name,
            "abv": abv,
        }
        if seat == "player":
            self.player.drink_history.append(history_entry)
            if g.drink_id and "high_proof" in g.effects and g.drink_id not in self.player.special_drinks_drunk:
                self.player.special_drinks_drunk.append(g.drink_id)
        else:
            self.goddess.drink_history.append(history_entry)

        self._record_event(
            event_type="glass_drunk",
            actor=seat,
            summary=f"{seat} drank glass #{glass_index} ({g.drink_name}, {abv}% ABV).",
            data={
                "glass_index": glass_index,
                "drink_id": g.drink_id,
                "drink_name": g.drink_name,
                "abv": abv,
                "new_alcohol": actor_state.alcohol,
            },
            visibility="public",
        )

        # Check bust (>= max_alcohol)
        if actor_state.alcohol >= actor_state.max_alcohol:
            actor_state.candles = max(0, actor_state.candles - 1)
            self._record_event(
                event_type="bust",
                actor=seat,
                summary=f"{seat} busted! Candles remaining: {actor_state.candles}.",
                data={"candles_left": actor_state.candles},
                visibility="public",
            )
            if end_table:
                if goddess_follow_up is not None:
                    self._fallback_exact_lines()
                    self._consume_glass("goddess", goddess_follow_up, end_table=True)
                    return
                self._on_cheers_settled()
            self._settle_round()
            return

        if seat == "player":
            self._on_player_drank(g)
        else:
            self._on_cheers_settled()

        if goddess_follow_up is not None and not self.glasses[goddess_follow_up].consumed:
            self._fallback_exact_lines()
            self._consume_glass("goddess", goddess_follow_up, end_table=end_table)
            return

        if end_table or self._all_glasses_consumed():
            if end_table and seat == "player":
                self._fallback_exact_lines()
                self._on_cheers_settled()
            self._settle_round()
            return

        # Alternate turns
        if seat == "player":
            self._advance_decision("goddess_turn", "goddess", "select_glass")
        else:
            self._advance_decision("player_turn", "player", "player_turn_action")

    def _all_glasses_consumed(self) -> bool:
        return all(g.consumed for g in self.glasses)

    def _settle_round(self) -> None:
        # If neither busted when all glasses are consumed, higher alcohol loses a candle
        if (
            self.player.alcohol < self.player.max_alcohol
            and self.goddess.alcohol < self.goddess.max_alcohol
        ):
            if self.player.alcohol > self.goddess.alcohol:
                self.player.candles = max(0, self.player.candles - 1)
            elif self.goddess.alcohol > self.player.alcohol:
                self.goddess.candles = max(0, self.goddess.candles - 1)
            else:
                # Tie on round end -> player gets 1 coin bonus
                self.player.coins += 1

        if self.player.candles <= 0 or self.goddess.candles <= 0:
            if self.player.candles <= 0 and self.goddess.candles <= 0:
                self.winner = "draw"
            elif self.player.candles <= 0:
                self.winner = "goddess"
            else:
                self.winner = "player"
            self.phase = "match_over"
            self.active_seat = None
            self.decision_id = None
            self.decision_type = None
            self._directives_on_match_end("match_ended")
            self._record_event(
                event_type="match_over",
                actor=self.winner,
                summary=f"Match ended! Winner: {self.winner}.",
                data={
                    "winner": self.winner,
                    "player_candles": self.player.candles,
                    "goddess_candles": self.goddess.candles,
                },
                visibility="public",
            )
            self._dirty = True
            return

        # Between rounds: Goddess proposes a rule -> Player responds -> Player chooses skill item
        self._enter_goddess_propose_rule()

    def _enter_goddess_propose_rule(self) -> None:
        self.rule_selection_turn = True
        self._close_shuffle_window()
        pool = _RULE_POOL
        if self._directives_on() and self._paid_rule_reroll is None:
            pool = [r for r in pool if r.id != self._cooling_rule_id] or _RULE_POOL
        self.goddess.rule_proposal_options = [
            NamedItem(
                index=idx,
                id=r.id,
                name=r.name,
                description=r.description,
            )
            for idx, r in enumerate(pool)
        ]
        self._advance_decision("goddess_propose_rule", "goddess", "propose_rule")

    def _refund_duplicate_rule(self, proposed_id: str) -> None:
        reroll = self._paid_rule_reroll
        self._paid_rule_reroll = None
        if reroll is None or not self._directives_on():
            return
        previous_id, paid = reroll
        refund = paid * 60 // 100
        if proposed_id == previous_id and refund > 0:
            self.player.coins += refund
            self._dir_event(
                "rule_reroll_refunded",
                f"重复提案 · 退还 {refund} 硬币",
                {"paid": paid, "refund": refund, "rule_id": proposed_id},
                actor="player",
            )

    def _enter_player_choose_skill_item(self) -> None:
        self.player.skill_item_choices = [
            NamedItem(
                index=idx,
                id=item.id,
                name=item.name,
                description=item.description,
            )
            for idx, item in enumerate(_SKILL_POOL[:2])
        ]
        self._advance_decision("player_choose_skill_item", "player", "choose_skill_item")

    def _advance_decision(
        self, phase: str, active_seat: Seat, decision_type: str
    ) -> None:
        self.turn_number += 1
        self.phase = phase
        self.active_seat = active_seat
        self.decision_type = decision_type
        self.decision_id = (
            f"{self.match_id}_r{self.round_number}_t{self.turn_number}_{phase}"
        )
        self._turn_entered_at = time.monotonic()
        self._dirty = True

    def _compute_legal_actions(self) -> LegalActionsBySeat:
        unconsumed = [g.index for g in self.glasses if not g.consumed]
        player_actions: list[dict[str, Any]] = []
        goddess_actions: list[dict[str, Any]] = []

        if self.active_seat == "player":
            if self.phase == "player_turn":
                playable = [
                    c.index
                    for c in self.player.hand
                    if c.playable and self.player.alcohol >= c.min_alcohol
                ]
                if playable:
                    targeted = [
                        c.index
                        for c in self.player.hand
                        if c.index in playable and c.requires_target_glass
                    ]
                    player_actions.append(
                        {
                            "tool": "play_trick_card",
                            "valid_card_indices": playable,
                            "cards_requiring_target_glass": targeted,
                            "valid_target_glasses": unconsumed,
                        }
                    )
                player_actions.append(
                    {"tool": "select_glass", "valid_glass_indices": unconsumed}
                )
            elif self.phase == "player_select_glass":
                player_actions.append(
                    {"tool": "select_glass", "valid_glass_indices": unconsumed}
                )
            elif self.phase == "player_respond_rule":
                decisions = ["accept", "reject"]
                if self.player.coins >= self.rule_change_cost:
                    decisions.append("reroll")
                player_actions.append(
                    {"tool": "respond_rule_proposal", "valid_decisions": decisions}
                )
            elif self.phase == "player_discard":
                player_actions.append(
                    {
                        "tool": "discard_cards",
                        "required_count": self.player.discard_required,
                        "valid_card_indices": self._discard_valid_indices(),
                        "hand_limit": self.player.hand_limit,
                    }
                )
            elif self.phase == "player_choose_skill_item":
                player_actions.append(
                    {
                        "tool": "choose_skill_item",
                        "valid_item_indices": list(
                            range(len(self.player.skill_item_choices))
                        ),
                    }
                )

        elif self.active_seat == "goddess":
            if self.phase == "goddess_turn":
                goddess_actions.append({"tool": "select_glass", "valid_glass_indices": unconsumed})
            elif self.phase == "goddess_propose_rule":
                goddess_actions.append(
                    {
                        "tool": "propose_rule",
                        "param": "rule_index_or_id",
                        "valid_rule_indices": list(
                            range(len(self.goddess.rule_proposal_options))
                        ),
                        "valid_rule_ids": [
                            r.id for r in self.goddess.rule_proposal_options
                        ],
                    }
                )

        self._apply_directive_legal(player_actions, goddess_actions)
        return LegalActionsBySeat(player=player_actions, goddess=goddess_actions)

    # --- v1.2 Directive System v2.0 (Python model of directives.lua; design §2-§4) ---

    def _init_directive_state(self) -> None:
        self.deal_index: int = 0
        self.cheers_count: int = 0
        # Hypnosis (table effects or direct dialogue)
        self.mod_hand: list[str] = [HYPNOSIS_CARD_ID] if self.options.start_with_hypnosis else []
        self.cheers_without_hypnosis = 0
        self.hyp_ever_granted: bool = bool(self.mod_hand)
        self.hyp_current_chance: float | None = None
        self.hyp_chance_stage: str = "A"
        self.hyp_pending_choice: bool = False
        self.hyp_available: list[str] = []
        self.hyp_kiss_used: bool = False
        self.pukey_kiss_last_outcome: PukeyKissOutcome | None = None
        self._pukey_kiss_pending = False
        self._pukey_kiss_clear_rank: int | None = None
        self.hyp_casts_this_deal: int = 0
        self.hyp_active_effect: dict[str, Any] | None = None
        self.rage_deals_remaining: int = 0
        self._rage_until_deal: int = 0
        self.no_peek = False
        self._paid_rule_reroll: tuple[str, int] | None = None
        self._cooling_rule_id: str | None = None
        self._goddess_first_glass: int | None = None
        self._cards_played_this_deal: list[str] = []
        # 「这杯我敢留」
        self._dare_used_stages: set[str] = set()
        self._dare_bonus_used = False
        self.dare_status: str = "none"
        self.dare_position: str | None = None
        self.dare_via_deal: bool = False
        self._dare_deal_price: int = 0
        self._dare_deal_id: str | None = None
        self._dare_deal_stage: str | None = None
        self._dare_push_deadline: float | None = None
        # Performance constraints + bar deals
        self.active_entries: list[dict[str, Any]] = []
        self._entry_counter: int = 0
        self.pending_deal: PendingDeal | None = None
        self.deals_this_deal: int = 0
        self.deals_accepted_this_match: int = 0
        self._deal_counter: int = 0
        self.directive_log: list[dict[str, Any]] = []

    # Enable gates (design §0 default mode boundaries)

    def _goddess_mcp(self) -> bool:
        return self.is_seat_actively_controlled_by_mcp("goddess")

    def _goddess_mode(self) -> Literal["native", "chaos", "hell"]:
        if not self._goddess_mcp():
            return "native"
        return "hell" if self._goddess_can_peek else "chaos"

    def _directives_on(self) -> bool:
        return self.options.directives_enabled and self._goddess_mcp()

    def _dare_enabled(self) -> bool:
        return (
            self._directives_on()
            and self.options.dare_enabled
            and self._goddess_mode() == "hell"
        )

    def _dare_stage_uses_remaining(self) -> int:
        return int(self.goddess.intoxication_stage not in self._dare_used_stages)

    def _dare_bonus_uses_remaining(self) -> int:
        return int(self.hyp_kiss_used and not self._dare_bonus_used)

    def _difficulty(self) -> Literal["normal", "hard"]:
        return self._pure_battle_difficulty if self._pure_battle_mode else self.options.difficulty

    def _dir_event(
        self, event_type: str, summary: str, data: dict[str, Any], actor: str = "system"
    ) -> None:
        self.directive_log.append({"event": event_type, "data": dict(data)})
        self._record_event(
            event_type=event_type, actor=actor, summary=summary, data=data, visibility="public"
        )

    # --- Test hooks ---

    def grant_hypnosis(self, source: str = "debug") -> bool:
        """Give the player the mod Hypnosis card (max 1 held)."""
        if len(self.mod_hand) >= 1:
            return False
        self.mod_hand.append(HYPNOSIS_CARD_ID)
        self.cheers_without_hypnosis = 0
        self.hyp_ever_granted = True
        self._dir_event(
            "hypnosis_granted", "Darling 获得了一张催眠卡。", {"source": source}, actor="player"
        )
        self._dirty = True
        return True

    # --- Hypnosis chance (design §3.2) ---

    @staticmethod
    def _stage_base_chance(stage: str) -> float:
        return _HYPNOSIS_STAGE_CHANCE.get(stage, _HYPNOSIS_STAGE_CHANCE["A"])

    def _hyp_chance(self) -> float:
        if self.hyp_current_chance is None:
            return self._stage_base_chance(self.goddess.intoxication_stage)
        return self.hyp_current_chance

    def _sync_hypnosis_stage(self) -> None:
        """Reset the ±10 modifier whenever the Goddess's real stage changed."""
        stage = self.goddess.intoxication_stage
        if stage == self.hyp_chance_stage:
            return
        self._cooling_rule_id = None
        self.hyp_chance_stage = stage
        self.hyp_current_chance = self._stage_base_chance(stage)
        self._dir_event(
            "hypnosis_chance_reset",
            f"梵的醉意阶段变为 {stage}，催眠成功率重置为 {round(self.hyp_current_chance * 100)}%。",
            {"stage": stage, "chance": self.hyp_current_chance},
        )

    def _hyp_unplayable(self) -> str | None:
        if not self.mod_hand:
            return "没卡：你手里没有催眠卡。"
        if not self._directives_on():
            return "催眠卡未启用（需要 MCP 女神）。"
        if self.phase != "player_turn" or self.active_seat != "player":
            return "非出牌阶段。"
        if self.hyp_pending_choice:
            return "先选择催眠效果。"
        if self.hyp_casts_this_deal >= 1:
            return "本桌已打过催眠卡。"
        if self.player.alcohol < self.options.hypnosis_min_alcohol:
            return f"醉酒度不足（需要 ≥ {self.options.hypnosis_min_alcohol}）。"
        return None

    def _hypnosis_trick_cards(self) -> list[TrickCard]:
        return [
            TrickCard(
                index=index,
                id=card_id,
                name="催眠",
                playable=self._hyp_unplayable() is None,
                min_alcohol=self.options.hypnosis_min_alcohol,
            )
            for index, card_id in enumerate(self.mod_hand, len(self.player.hand))
        ]

    def _available_effects(self) -> list[str]:
        effects = list(HYPNOSIS_EFFECTS)
        played = set(self._cards_played_this_deal)
        if self.hyp_kiss_used:
            effects.remove("kiss_sync")
        if played & set(_GLASS_ORDER_CONFLICTS):
            for e in ("goddess_first", "force_glass", "no_drink_taunt"):
                if e in effects:
                    effects.remove(e)
        if _PUKEY_KISS in played and "no_drink_taunt" in effects:
            effects.remove("no_drink_taunt")
        return effects

    def _conflicting_native_cards(self) -> list[str]:
        if not self._directives_on():
            return []
        eff = (self.hyp_active_effect or {}).get("effect")
        if eff in ("goddess_first", "force_glass"):
            return list(_GLASS_ORDER_CONFLICTS)
        if eff == "no_drink_taunt":
            return [*_GLASS_ORDER_CONFLICTS, _PUKEY_KISS]
        return []

    def _glass_by_position(self, position: Any) -> GlassState | None:
        return next((g for g in self.glasses if g.position == position), None)

    def _goddess_allowed_positions(self) -> list[str] | None:
        if not self._directives_on():
            return None
        unconsumed = [g.position for g in self.glasses if not g.consumed and g.position]
        eff = self.hyp_active_effect or {}
        if eff.get("effect") == "goddess_first" and eff.get("stage") == "awaiting_goddess":
            return unconsumed
        if eff.get("effect") == "force_glass" and eff.get("position") in unconsumed:
            return [eff["position"]]
        if self.dare_status == "forced" and self.dare_position in unconsumed:
            return [self.dare_position]
        return None

    # --- Lifecycle ---

    def _directives_on_deal_start(self) -> None:
        """New real drink deal (`deal_index` += 1): clear table-bound state (design §1)."""
        self.deal_index += 1
        if self.dare_status == "active":
            self._dir_event(
                "dare_resolved",
                "推杯承诺随着换桌失效。",
                {"outcome": "expired", "position": self.dare_position},
            )
        elif self.dare_status == "awaiting_push":
            self._refund_dare_deal("expired", "换桌了，她没来得及推杯")
        self.dare_status = "none"
        self.dare_position = None
        self.dare_via_deal = False
        if self.pending_deal is not None:
            self._close_deal("deal_cancelled", "新的一桌开始，交易撤单。", "new_deal")
        self.hyp_active_effect = None
        self.hyp_pending_choice = False
        self.hyp_available = []
        self.hyp_casts_this_deal = 0
        self.no_peek = False
        self._goddess_first_glass = None
        self._cards_played_this_deal = []
        self._pukey_kiss_pending = False
        self.deals_this_deal = 0
        for e in self.active_entries:
            if e["status"] == "active":
                e["status"] = "ended"
        self.active_entries = []
        if self.deal_index > self._rage_until_deal:
            self.rage_deals_remaining = 0

    def _directives_on_match_end(self, reason: str) -> None:
        if self.pending_deal is not None:
            self._close_deal("deal_cancelled", "对局结束，交易撤单。", reason)
        if self.dare_status == "awaiting_push":
            self._refund_dare_deal("expired", "对局结束")
        self._dare_used_stages.clear()
        self._dare_bonus_used = False
        self.dare_status = "none"
        self.dare_position = None
        self.dare_via_deal = False
        self.hyp_kiss_used = False
        self.pukey_kiss_last_outcome = None

    def _on_cheers_settled(self) -> None:
        """One cheers settled, including effects that skip drinking."""
        self.cheers_count += 1
        if not self._directives_on():
            return
        busted = self.player.alcohol >= self.player.max_alcohol
        if (self.hyp_active_effect or {}).get("effect") == "no_drink_taunt" and not busted:
            coins = self.options.no_drink_taunt_reward_coins
            self.player.coins += coins
            self._dir_event(
                "no_drink_taunt_reward",
                f"你的勇气连地狱的恶魔都为之震撼，赞助你 {coins} 金币选个体面的死法。",
                {"coins": coins},
                actor="player",
            )
        if not busted and not self.mod_hand:
            self.cheers_without_hypnosis += 1
            if 0 < self.options.hypnosis_pity_after_cheers <= self.cheers_without_hypnosis:
                self.grant_hypnosis("pity")
        self._sync_hypnosis_stage()

    def _on_player_drank(self, glass: GlassState) -> None:
        if (
            self._directives_on()
            and not self.mod_hand
            and glass.drink_id == _LUST_DRINK_ID
            and self.player.alcohol < self.player.max_alcohol
            and self.rng.random() < self.options.lust_drink_grant_chance
        ):
            self.grant_hypnosis("drink")

    def _check_extra_reveal(self, rank: int) -> None:
        hidden = [glass for glass in self.glasses if not glass.consumed and not glass.known_by_player]
        if not hidden:
            return
        hell = self._directives_on() and self._goddess_mode() == "hell"
        chances = _HELL_CHECK_CHANCES if hell else _NATIVE_CHECK_CHANCES
        chance = chances[rank - 1]
        revealed = chance > 0 and self.rng.random() < chance
        if revealed:
            self.rng.choice(hidden).known_by_player = True
        if hell:
            self._dir_event(
                "check_extra_reveal_adjusted",
                "查验多揭开了一杯。" if revealed else "查验没有多揭杯。",
                {"level": rank, "chance": chance, "revealed": revealed},
                actor="player",
            )

    def _adjust_goddess_gain(self, glass: GlassState, raw_gain: int) -> int:
        if not self._directives_on():
            return raw_gain
        eff = self.hyp_active_effect or {}
        if eff.get("effect") == "no_drink_taunt":
            return 0
        base = glass.abv_default
        if raw_gain > 0 and base is not None and self._difficulty() == "hard":
            floor_ratio = 0.03 if base >= 5 else 0.01 if base == 1 else 0
            floor = math.ceil(self.goddess.max_alcohol * floor_ratio)
            if floor > raw_gain:
                self._dir_event(
                    "hard_floor_applied",
                    f"酒度 {base}（梵饮用至少 +{floor}）",
                    {"raw_gain": raw_gain, "final_gain": floor, "floor": floor},
                )
                raw_gain = floor
        if (
            self._goddess_mode() == "hell"
            and eff.get("effect") == "force_glass"
            and eff.get("position") == glass.position
            and raw_gain > 0
        ):
            cap = int(self.goddess.max_alcohol * self.options.force_glass_cap_ratio)
            if raw_gain > cap:
                self._dir_event(
                    "force_glass_capped",
                    f"本能抗拒，强行呛出了一半！（+{raw_gain} → +{cap}）",
                    {"raw_gain": raw_gain, "capped_gain": cap},
                )
                return cap
        return raw_gain

    def _on_goddess_dialogue(self, text: str) -> None:
        for e in self.active_entries:
            if e["status"] != "active":
                continue
            if e["kind"] == "tone" or e["text"] in text:
                e["status"] = "fulfilled"

    def _fallback_exact_lines(self) -> None:
        """对白框兜底: speak owed exact lines for her before she drinks (design §3.3)."""
        for e in self.active_entries:
            if e["status"] == "active" and e["kind"] == "say_line":
                self.dialogue_log.append(
                    {
                        "seat": "goddess",
                        "text": e["text"],
                        "emotion": None,
                        "voice_id": None,
                        "voice_asset_path": None,
                        "action": "directive_fallback",
                        "timestamp": time.time(),
                    }
                )
                e["status"] = "fulfilled"

    def _tick_directives(self) -> None:
        now = time.time()
        deal = self.pending_deal
        mode = self._goddess_mode()
        if mode != "hell":
            if mode == "chaos" and deal is not None and deal.kind != "dialogue":
                self._close_deal("deal_cancelled", "模式已切换，交易撤单。", "target_invalid")
                deal = None
            if self.dare_status == "awaiting_push":
                self._refund_dare_deal("expired", "模式已切换")
            elif self.dare_status in ("active", "forced"):
                self.dare_status = "cancelled"
                self._dir_event(
                    "dare_resolved", "模式已切换，这场敢留作废。",
                    {"outcome": "expired", "position": self.dare_position},
                )
        if not self._directives_on():
            if deal is not None:
                self._close_deal(
                    "deal_cancelled", "她现在听不懂讨价还价，交易撤单。", "goddess_not_mcp"
                )
            self.hyp_active_effect = None
            self.hyp_pending_choice = False
            self.hyp_available = []
            self.rage_deals_remaining = 0
            self._goddess_first_glass = None
            for entry in self.active_entries:
                if entry["status"] == "active":
                    entry["status"] = "ended"
            return
        if deal is not None:
            if deal.deadline_at is not None and now > deal.deadline_at:
                self._close_deal("deal_expired", "交易超时作废。", "timeout")
        if (
            self.dare_status == "awaiting_push"
            and self._dare_push_deadline is not None
            and now > self._dare_push_deadline
        ):
            self._refund_dare_deal("expired", "她超时没推杯")

    # --- Card play / glass lock hooks ---

    def _on_player_card_played(self, card_id: str) -> None:
        self._cards_played_this_deal.append(card_id)
        if self.dare_status == "awaiting_push":
            self._refund_dare_deal("cancelled_by_card", "Darling 先出了牌")
            return
        if self.dare_status == "active":
            self.dare_status = "cancelled"
            gauge = self.goddess.rule_gauge or RuleGauge(value=0, max=3)
            spoiled = self.rng.random() < 0.30 and gauge.value < gauge.max
            if spoiled:
                gauge.value += 1
                self.goddess.rule_gauge = gauge
            self._dir_event(
                "dare_resolved",
                "「真扫兴。」梵诡进度 +1。" if spoiled else "Darling 先出了牌，推杯承诺解除。",
                {"outcome": "cancelled_by_card", "position": self.dare_position, "spoiled": spoiled},
            )

    def _player_card_block(self, card_id: str) -> tuple[str, str] | None:
        if not self._directives_on():
            return None
        if self.hyp_pending_choice:
            return ("WRONG_PHASE", "先选择催眠效果。")
        eff = self.hyp_active_effect or {}
        if eff.get("effect") == "goddess_first" and eff.get("stage") in (
            "awaiting_goddess",
            "goddess_locked",
        ):
            return ("WRONG_PHASE", "她已经先选了，不能再出牌。")
        if card_id in self._conflicting_native_cards():
            return ("EFFECT_NOT_ALLOWED", "这张牌与本桌的催眠效果互斥。")
        return None

    def _player_select_block(self, glass_index: int) -> tuple[str, str] | None:
        if not self._directives_on():
            return None
        if self.hyp_pending_choice:
            return ("WRONG_PHASE", "先选择催眠效果。")
        eff = self.hyp_active_effect or {}
        pos = self.glasses[glass_index].position
        if eff.get("effect") == "goddess_first":
            if eff.get("stage") == "awaiting_goddess":
                return ("WRONG_PHASE", "先等梵选杯。")
            if glass_index == self._goddess_first_glass:
                return ("EFFECT_NOT_ALLOWED", "这杯她已经抢先拿走了。")
        if eff.get("effect") == "force_glass" and eff.get("position") == pos:
            return ("EFFECT_NOT_ALLOWED", "这杯是留给她喝的。")
        return None

    def _on_player_lock_glass(self, glass_index: int) -> int | None:
        """Player locked a glass: cancel the pending deal, resolve the dare. Returns a glass the
        Goddess must drink right away (dare reverse-lock / goddess_first), if any."""
        if not self._directives_on():
            return None
        if self.pending_deal is not None:
            self._close_deal(
                "deal_cancelled", "Darling 直接锁了杯，交易撤单。", "player_locked_glass"
            )
        if self.dare_status == "awaiting_push":
            self._refund_dare_deal("expired", "Darling 先锁了杯")
        pos = self.glasses[glass_index].position
        if self.dare_status == "active":
            if pos == self.dare_position:
                self.dare_status = "kept"
                self._dir_event(
                    "dare_resolved",
                    "Darling 接下了她推的那杯。",
                    {"outcome": "kept", "position": self.dare_position},
                )
            else:
                self.dare_status = "forced"
                label = _POS_LABEL.get(self.dare_position or "", "?")
                self._dir_event(
                    "dare_resolved",
                    f"Darling 不信她，拿了别杯——她必须喝自己推出的【{label}】那杯！",
                    {"outcome": "forced", "position": self.dare_position},
                )
                g = self._glass_by_position(self.dare_position)
                return g.index if g is not None and not g.consumed else None
        eff = self.hyp_active_effect or {}
        if eff.get("effect") == "goddess_first" and self._goddess_first_glass is not None:
            glass = self._goddess_first_glass
            eff["stage"] = "done"
            self._goddess_first_glass = None
            return glass
        if eff.get("effect") == "force_glass":
            g = self._glass_by_position(eff.get("position"))
            if g is not None and not g.consumed:
                return g.index
        return None

    # --- Commands ---

    def _handle_play_hypnosis(self, cmd: dict[str, Any], params: dict[str, Any]) -> None:
        if not self._directives_on():
            self._ack(
                cmd, "player", "error", error_code="DIRECTIVES_DISABLED", message="催眠卡未启用。"
            )
            return
        reason = self._hyp_unplayable()
        if reason is not None:
            self._ack(cmd, "player", "error", error_code="HYPNOSIS_NOT_PLAYABLE", message=reason)
            return
        text = params.get("text")
        effects = self._available_effects()
        line = None
        if text is not None:
            line = text.strip() if isinstance(text, str) else ""
            if not line or len(line) > DIRECTIVE_TEXT_MAX_CHARS:
                self._ack(
                    cmd, "player", "error", error_code="EFFECT_NOT_ALLOWED",
                    message="台词需要 1~40 字。",
                )
                return
        elif not effects:
            self._ack(
                cmd, "player", "error", error_code="EFFECT_NOT_ALLOWED",
                message="本桌没有可选的战斗效果。",
            )
            return
        self._close_shuffle_window()
        self._on_player_card_played(HYPNOSIS_CARD_ID)
        chance = self._hyp_chance()
        forced = self.options.hypnosis_success
        roll = (0.0 if forced else 0.999) if forced is not None else self.rng.random()
        success = roll < chance
        self.mod_hand.pop(0)
        self.hyp_casts_this_deal += 1
        delta = -0.10 if success else 0.10
        next_chance = round(min(0.90, max(0.30, chance + delta)), 2)
        self.hyp_current_chance = next_chance
        grant_card = None
        if not success:
            grant_card = _BAD_BUZZ_CARD
            self.player.hand.append(
                TrickCard(
                    index=len(self.player.hand),
                    id=_BAD_BUZZ_CARD,
                    name="烂醉 Lv.1",
                    description="Bad Buzz (passive).",
                    playable=False,
                )
            )
        cast = {
            "success": success,
            "chance": chance,
            "roll": round(roll, 4),
            "next_chance": next_chance,
            "grant_card": grant_card,
            "grant_count": 1 if grant_card else 0,
        }
        self._dir_event(
            "hypnosis_cast",
            (
                f"催眠成功（{round(chance * 100)}%）：她的眼神失焦了……"
                if success
                else f"催眠失败（{round(chance * 100)}%）：她晃了晃脑袋，Darling 吃下一张烂醉。"
            ),
            cast,
            actor="player",
        )
        message = "Hypnosis failed."
        if success and line is not None:
            mode, performance = classify_dialogue_text(line)
            self.hyp_active_effect = {"effect": "dialogue_only", "mode": mode, "text": performance}
            self._add_entry("hypnosis", mode, performance)
            self._record_hypnosis_effect(self.hyp_active_effect)
            message = "Dialogue Hypnosis applied."
        elif success:
            self.hyp_pending_choice = True
            self.hyp_available = effects
            message = "Hypnosis succeeded: choose an effect."
        self._advance_decision("player_turn", "player", "player_turn_action")
        self._ack(
            cmd,
            "player",
            "ok",
            message=message,
            data={"cast": cast},
        )

    def _handle_choose_effect(self, cmd: dict[str, Any], params: dict[str, Any]) -> None:
        def err(code: str, message: str) -> None:
            self._ack(cmd, "player", "error", error_code=code, message=message)

        if not self._directives_on():
            err("DIRECTIVES_DISABLED", "催眠卡未启用。")
            return
        if self.phase != "player_turn":
            err("WRONG_PHASE", "只能在出牌阶段选择催眠效果。")
            return
        if not self.hyp_pending_choice:
            err("HYPNOSIS_NO_PENDING_CHOICE", "没有待选择的催眠效果。")
            return
        effect = str(params.get("effect") or "")
        if effect not in self.hyp_available:
            err("EFFECT_NOT_ALLOWED", f"效果 {effect} 现在不可用。")
            return
        ev_data: dict[str, Any] = {"effect": effect}
        if effect == "goddess_first":
            self.hyp_active_effect = {"effect": effect, "stage": "awaiting_goddess"}
        elif effect == "force_glass":
            pos = params.get("target_position")
            g = self._glass_by_position(pos)
            if g is None or g.consumed:
                err("EFFECT_NOT_ALLOWED", "杯位非法。")
                return
            self.hyp_active_effect = {"effect": effect, "position": pos}
            ev_data["position"] = pos
        elif effect == "kiss_sync":
            self.hyp_kiss_used = True
            self.hyp_active_effect = {"effect": effect}
        elif effect == "no_drink_taunt":
            self._cooling_rule_id = None
            self.hyp_active_effect = {"effect": effect}
            gauge_max = 3
            self.goddess.rule_gauge = RuleGauge(value=gauge_max, max=gauge_max)
            self.rage_deals_remaining = 1
            self._rage_until_deal = self.deal_index + 1
            self._dir_event(
                "goddess_rage",
                "亲爱的命令酒之恶魔“不准喝酒”——她暴走了！",
                {"deals_remaining": 1},
                actor="goddess",
            )
        self.hyp_pending_choice = False
        self.hyp_available = []
        self._record_hypnosis_effect(ev_data)
        if effect == "goddess_first":
            self._advance_decision("goddess_turn", "goddess", "select_glass")
        elif effect == "kiss_sync":
            self._apply_kiss_sync()
            self._fallback_exact_lines()
            self._on_cheers_settled()
            self._enter_goddess_propose_rule()
        else:
            self._advance_decision("player_select_glass", "player", "select_glass")
        self._ack(cmd, "player", "ok", message=f"Effect {effect} applied.")

    def _record_hypnosis_effect(self, data: dict[str, Any]) -> None:
        self._dir_event(
            "hypnosis_effect_chosen",
            f"Darling 选择了催眠效果：{_EFFECT_NAMES_ZH[data['effect']]}。",
            data,
            actor="player",
        )

    def _apply_kiss_sync(self) -> None:
        """Raise the lower ratio to the higher one, rounded up, with one point of headroom."""
        p, g = self.player, self.goddess
        p_before, g_before = p.alcohol, g.alcohol
        player_scaled = p.alcohol * g.max_alcohol
        goddess_scaled = g.alcohol * p.max_alcohol
        if player_scaled > goddess_scaled:
            target = math.ceil(player_scaled / p.max_alcohol)
            g.alcohol = max(g.alcohol, min(target, g.max_alcohol - 1))
        elif goddess_scaled > player_scaled:
            target = math.ceil(goddess_scaled / g.max_alcohol)
            p.alcohol = max(p.alcohol, min(target, p.max_alcohol - 1))
        p.intoxication_stage = _intoxication_stage(p.alcohol, p.max_alcohol)
        g.intoxication_stage = _intoxication_stage(g.alcohol, g.max_alcohol)
        self._dir_event(
            "kiss_sync_applied",
            "一个吻，把两个人的醉意拉齐了。",
            {
                "player_before": p_before,
                "player_after": p.alcohol,
                "goddess_before": g_before,
                "goddess_after": g.alcohol,
            },
            actor="player",
        )
        self._sync_hypnosis_stage()

    def _pukey_kiss_adjustment_active(self) -> bool:
        return self.hyp_kiss_used and self._directives_on()

    def _settle_pukey_kiss(self, raw_gain: int) -> int:
        if raw_gain < 0:
            return raw_gain
        if self._pukey_kiss_adjustment_active():
            split = self.rng.random() >= 0.5
            goddess_gain = raw_gain // 2 if split else raw_gain
            self.pukey_kiss_last_outcome = PukeyKissOutcome(
                outcome="split" if split else "success",
                player_gain=raw_gain - goddess_gain,
                goddess_gain=goddess_gain,
                raw_gain=raw_gain,
                deal_index=self.deal_index,
                cheers_count=self.cheers_count + 1,
            )
            summary = "呕吐之吻平分了玩家的增醉。" if split else "呕吐之吻将玩家的增醉全部转给了梵。"
            self._dir_event(
                "pukey_kiss_adjusted", summary, self.pukey_kiss_last_outcome.model_dump(), actor="player"
            )
        else:
            goddess_gain = raw_gain
        self.goddess.alcohol += goddess_gain
        self.goddess.intoxication_stage = _intoxication_stage(
            self.goddess.alcohol, self.goddess.max_alcohol
        )
        return raw_gain - goddess_gain

    def _handle_push_glass(
        self, cmd: dict[str, Any], params: dict[str, Any], dialogue: dict[str, Any] | None
    ) -> None:
        def err(code: str, message: str) -> None:
            self._ack(cmd, "goddess", "error", error_code=code, message=message)

        if not self._dare_enabled():
            err("DARE_NOT_ALLOWED", "「这杯我敢留」未启用（需要地狱模式 + MCP 女神）。")
            return
        if self._is_seat_paused("goddess"):
            err("TAKEOVER_PAUSED", "Takeover is paused by in-game hotkey.")
            return
        via_deal = self.dare_status == "awaiting_push"
        if not via_deal:
            if not (self._dare_stage_uses_remaining() or self._dare_bonus_uses_remaining()):
                err("DARE_NOT_ALLOWED", "本阶段已没有可用的敢留次数。")
                return
            if self.dare_status != "none":
                err("DARE_NOT_ALLOWED", "这桌已经推过杯了。")
                return
            win = self.goddess_optional_window
            if win is None or not win.open or not self.goddess_peeked_this_turn.shuffle:
                err("WRONG_PHASE", "只能在洗杯后的感知窗口里、偷看之后推杯。")
                return
        if (self.hyp_active_effect or {}).get("effect") in ("force_glass", "goddess_first"):
            err("DARE_NOT_ALLOWED", "本桌已生效强制杯位效果。")
            return
        idx = params.get("glass_index")
        if (
            isinstance(idx, bool)
            or not isinstance(idx, int)
            or not (0 <= idx < len(self.glasses))
            or self.glasses[idx].consumed
        ):
            err("DARE_NOT_ALLOWED", "杯位非法。")
            return
        self._record_dialogue("goddess", dialogue, action="push_glass", params=params)
        if via_deal:
            self._dare_deal_price = 0
            self._dare_deal_id = None
            self._dare_deal_stage = None
        elif self._dare_stage_uses_remaining():
            self._dare_used_stages.add(self.goddess.intoxication_stage)
        else:
            self._dare_bonus_used = True
        self.dare_status = "active"
        self.dare_position = self.glasses[idx].position
        self.dare_via_deal = via_deal
        self._dare_push_deadline = None
        label = _POS_LABEL.get(self.dare_position or "", "?")
        self._dir_event(
            "dare_pushed",
            f"她把【{label}】那杯推给了 Darling：这杯我敢留。",
            {"position": self.dare_position, "via_deal": via_deal},
            actor="goddess",
        )
        if params.get("close_shuffle_window") and not via_deal:
            self._close_shuffle_window()
        self._ack(cmd, "goddess", "ok", message=f"Pushed glass #{idx}.")

    def _add_entry(self, source: str, mode: str, text: str) -> None:
        self._entry_counter += 1
        prefix = "h" if source == "hypnosis" else "c"
        self.active_entries.append(
            {
                "id": f"{prefix}{self._entry_counter}",
                "source": source,
                "kind": "say_line" if mode == "exact" else "tone",
                "text": text,
                "status": "active",
            }
        )

    def _close_deal(self, event_type: str, summary: str, reason: str) -> None:
        deal = self.pending_deal
        if deal is None:
            return
        self.pending_deal = None
        self._dir_event(event_type, summary, {"deal_id": deal.deal_id, "reason": reason})
        self._dirty = True

    def _refund_dare_deal(self, outcome: str, why: str) -> None:
        """Refund an unpushed paid dare and restore its original stage's quota."""
        refund = self._dare_deal_price
        stage = self._dare_deal_stage
        assert stage is not None
        self.player.coins += refund
        self._dare_used_stages.remove(stage)
        self.deals_accepted_this_match = max(0, self.deals_accepted_this_match - 1)
        self.dare_status = "cancelled"
        self._dare_deal_price = 0
        self._dare_push_deadline = None
        self._dir_event(
            "dare_resolved",
            f"{why}，推杯交易作废，退还 {refund} 硬币。",
            {
                "outcome": outcome,
                "position": None,
                "refund": refund,
                "deal_id": self._dare_deal_id,
            },
        )
        self._dare_deal_id = None
        self._dare_deal_stage = None

    def _dare_deal_block(self) -> str | None:
        if not self._dare_enabled():
            return "「这杯我敢留」需要地狱模式。"
        if not self._dare_stage_uses_remaining():
            return "她当前阶段的普通敢留已经用掉了。"
        if self.dare_status != "none":
            return "她这桌已经推过杯了。"
        if self._cards_played_this_deal:
            return "你已经出过牌了。"
        if (self.hyp_active_effect or {}).get("effect") in ("force_glass", "goddess_first"):
            return "本桌已生效强制杯位效果。"
        return None

    def _can_buy_no_peek(self) -> bool:
        return (
            self.phase == "player_choose_drinks"
            and self._goddess_mode() == "hell"
            and not self._peek_blocked_reason()
        )

    def _deal_offer_block(self) -> tuple[str, str] | None:
        if not self._directives_on():
            return ("DIRECTIVES_DISABLED", "吧台交易未启用。")
        if self.active_seat != "player" or (self.phase != "player_turn" and not self._can_buy_no_peek()):
            return ("WRONG_PHASE", "请在酒组确认前或出牌阶段开价。")
        if self.pending_deal is not None:
            return ("DEAL_NOT_ALLOWED", "还有一笔交易在等回应。")
        if self.deals_this_deal >= self.options.deal_max_offers_per_deal:
            return ("DEAL_NOT_ALLOWED", "这桌已经开过价了。")
        if self.deals_accepted_this_match >= self.options.deal_max_accepted_per_match:
            return ("DEAL_NOT_ALLOWED", "本局成交次数已满。")
        return None

    def _handle_deal_command(
        self,
        seat: Seat,
        cmd: dict[str, Any],
        action: str,
        params: dict[str, Any],
        dialogue: dict[str, Any] | None,
    ) -> None:
        def err(code: str, message: str) -> None:
            self._ack(cmd, seat, "error", error_code=code, message=message)

        expected = "goddess" if action == "respond_deal" else "player"
        if seat != expected:
            err("WRONG_PHASE", f"'{action}' is not allowed for seat '{seat}'.")
            return
        if not self._directives_on():
            err("DIRECTIVES_DISABLED", "吧台交易未启用。")
            return
        if self.phase in ("idle", "match_over"):
            err("WRONG_PHASE", "对局未进行。")
            return
        if self._is_seat_paused(seat):
            err("TAKEOVER_PAUSED", "Takeover is paused by in-game hotkey.")
            return

        if action == "offer_deal":
            blocked = self._deal_offer_block()
            if blocked is not None:
                err(*blocked)
                return
            kind = params.get("deal_kind")
            if kind not in DEAL_KINDS or (kind == "no_peek") != self._can_buy_no_peek():
                err("DEAL_NOT_ALLOWED", "此时无法进行这笔交易。")
                return
            price = params.get("price")
            if (
                isinstance(price, bool)
                or not isinstance(price, int)
                or price < self.options.deal_min_price
            ):
                err("INVALID_PRICE", f"价格至少 {self.options.deal_min_price} 硬币。")
                return
            if price > self.player.coins:
                err("INSUFFICIENT_COINS", "硬币不足。")
                return
            text: str | None = None
            if kind == "dialogue":
                text = " ".join(str(params.get("text") or "").split())
                if not text or len(text) > DIRECTIVE_TEXT_MAX_CHARS:
                    err("DEAL_NOT_ALLOWED", "台词需要 1~40 字。")
                    return
            elif kind == "dare":
                why = self._dare_deal_block()
                if why is not None:
                    err("DARE_NOT_ALLOWED", why)
                    return
            self._deal_counter += 1
            self.deals_this_deal += 1
            self.pending_deal = PendingDeal(
                deal_id=f"deal_{self._deal_counter:03d}",
                kind=kind,
                price=price,
                text=text,
                state="awaiting_goddess",
                deadline_at=time.time() + self.options.deal_response_timeout_s,
                deal_index=self.deal_index,
            )
            self._record_dialogue(seat, dialogue, action=action, params=params)
            what = {"dare": "挑衅她推一杯", "no_peek": "让她这桌闭眼"}.get(kind, f"买一句「{text}」")
            self._dir_event(
                "deal_offered",
                f"Darling 拍出 {price} 硬币，想{what}。",
                {"deal_id": self.pending_deal.deal_id, "kind": kind, "price": price, "text": text},
                actor="player",
            )
            self._ack(
                cmd, seat, "ok", message="Deal offered.", data={"deal": self.pending_deal.model_dump()}
            )
            return

        deal = self.pending_deal
        deal_id = str(params.get("deal_id") or "")

        if action == "respond_deal":
            if deal is None or deal.deal_id != deal_id or deal.state != "awaiting_goddess":
                err("DEAL_NOT_FOUND", "这笔交易不存在或已结束。")
                return
            decision = params.get("decision")
            if decision == "accept":
                self._record_dialogue(seat, dialogue, action=action, params=params)
                self._accept_deal(cmd, seat, deal.price)
                return
            if decision == "reject":
                self._record_dialogue(seat, dialogue, action=action, params=params)
                self._close_deal("deal_rejected", "她干脆地拒绝了这笔交易。", "goddess_rejected")
                self._ack(cmd, seat, "ok", message="Deal rejected.")
                return
            if decision == "counter":
                counter = params.get("counter_price")
                if (
                    isinstance(counter, bool)
                    or not isinstance(counter, int)
                    or counter <= deal.price
                ):
                    err("INVALID_PRICE", "还价必须高于原价。")
                    return
                if deal.counter_price is not None:
                    err("DEAL_NOT_ALLOWED", "只能还价一次。")
                    return
                self._record_dialogue(seat, dialogue, action=action, params=params)
                deal.counter_price = counter
                deal.state = "awaiting_player"
                deal.deadline_at = time.time() + self.options.deal_counter_timeout_s
                self._dir_event(
                    "deal_countered",
                    f"她把价码抬到了 {counter} 硬币。",
                    {"deal_id": deal.deal_id, "counter_price": counter},
                    actor="goddess",
                )
                self._ack(
                    cmd,
                    seat,
                    "ok",
                    message=f"Countered at {counter}.",
                    data={"deal": deal.model_dump()},
                )
                return
            err("DEAL_NOT_ALLOWED", "decision must be accept/reject/counter.")
            return

        if action == "respond_deal_counter":
            if deal is None or deal.deal_id != deal_id or deal.state != "awaiting_player":
                err("DEAL_NOT_FOUND", "这笔交易不存在或已结束。")
                return
            self._record_dialogue(seat, dialogue, action=action, params=params)
            if params.get("accept") is True:
                self._accept_deal(cmd, seat, int(deal.counter_price or deal.price))
                return
            self._close_deal("deal_rejected", "Darling 嫌贵，交易作罢。", "player_rejected_counter")
            self._ack(cmd, seat, "ok", message="Counter rejected.")

    def _accept_deal(self, cmd: dict[str, Any], seat: Seat, price: int) -> None:
        """Atomic settlement: same deal, still affordable, target still legal (design §4.2)."""
        deal = self.pending_deal
        assert deal is not None
        if deal.deal_index != self.deal_index or price > self.player.coins:
            self._close_deal("deal_cancelled", "条件已变，交易干净撤单。", "atomic_check_failed")
            self._ack(
                cmd, seat, "error", error_code="INSUFFICIENT_COINS", message="Darling 付不起了。"
            )
            return
        if deal.kind == "no_peek" and not self._can_buy_no_peek():
            self._close_deal("deal_cancelled", "本桌已不能买她闭眼。", "peek_unavailable")
            self._ack(cmd, seat, "error", error_code="DEAL_NOT_ALLOWED", message="已过开价时间。")
            return
        if deal.kind == "dare" and self._dare_deal_block() is not None:
            self._close_deal("deal_cancelled", "推杯已不可能，交易干净撤单。", "atomic_check_failed")
            self._ack(
                cmd, seat, "error", error_code="DARE_NOT_ALLOWED", message="现在已经不能推杯了。"
            )
            return
        self.player.coins -= price
        self.deals_accepted_this_match += 1
        self.pending_deal = None
        if deal.kind == "no_peek":
            self.no_peek = True
        elif deal.kind == "dare":
            self._dare_deal_stage = self.goddess.intoxication_stage
            self._dare_used_stages.add(self._dare_deal_stage)
            self.dare_status = "awaiting_push"
            self.dare_via_deal = True
            self._dare_deal_price = price
            self._dare_deal_id = deal.deal_id
            self._dare_push_deadline = time.time() + self.options.dare_push_timeout_s
        else:
            mode, line = classify_dialogue_text(deal.text or "")
            self._add_entry("deal", mode, line)
        self._dir_event(
            "deal_accepted",
            f"交易成立 · 钱我收了（{price} 硬币）。",
            {"deal_id": deal.deal_id, "kind": deal.kind, "price": price, "text": deal.text},
            actor=seat,
        )
        self._ack(
            cmd,
            seat,
            "ok",
            message=f"Deal accepted at {price} coins.",
            data={"deal": deal.model_dump()},
        )

    # --- Legal actions & snapshot ---

    def _apply_directive_legal(
        self, player_actions: list[dict[str, Any]], goddess_actions: list[dict[str, Any]]
    ) -> None:
        if not self._directives_on():
            return
        unconsumed = [g.index for g in self.glasses if not g.consumed]
        eff = self.hyp_active_effect or {}
        if self.active_seat == "player" and self.phase in ("player_turn", "player_select_glass", "player_choose_drinks"):
            if self.hyp_pending_choice:
                player_actions.clear()
                player_actions.append(
                    {
                        "tool": "choose_hypnosis_effect",
                        "valid_effects": list(self.hyp_available),
                        "valid_target_positions": [self.glasses[i].position for i in unconsumed],
                    }
                )
                return
            blocked: set[int] = set()
            if eff.get("effect") == "force_glass":
                g = self._glass_by_position(eff.get("position"))
                if g is not None:
                    blocked.add(g.index)
            if self._goddess_first_glass is not None:
                blocked.add(self._goddess_first_glass)
            conflicts = set(self._conflicting_native_cards())
            for entry in list(player_actions):
                if entry.get("tool") == "select_glass":
                    entry["valid_glass_indices"] = [
                        i for i in entry.get("valid_glass_indices", []) if i not in blocked
                    ]
                    if eff.get("effect") == "goddess_first" and eff.get("stage") == "awaiting_goddess":
                        player_actions.remove(entry)
                elif entry.get("tool") == "play_trick_card":
                    valid = [
                        c.index
                        for c in self.player.hand
                        if c.index in entry.get("valid_card_indices", []) and c.id not in conflicts
                    ]
                    if eff.get("effect") == "goddess_first" and eff.get("stage") == "goddess_locked":
                        valid = []
                    if valid:
                        entry["valid_card_indices"] = valid
                    else:
                        player_actions.remove(entry)
            if self.phase == "player_turn" and self._hyp_unplayable() is None:
                player_actions.append(
                    {"tool": "play_hypnosis", "success_chance": self._hyp_chance()}
                )
            if (
                self._deal_offer_block() is None
                and self.player.coins >= self.options.deal_min_price
            ):
                kinds = ["no_peek"] if self._can_buy_no_peek() else ["dialogue"]
                if self.phase == "player_turn" and self._dare_deal_block() is None:
                    kinds.append("dare")
                player_actions.append(
                    {
                        "tool": "offer_deal",
                        "valid_deal_kinds": kinds,
                        "min_price": self.options.deal_min_price,
                        "max_price": self.player.coins,
                    }
                )
        if self.pending_deal is not None and self.pending_deal.state == "awaiting_player":
            player_actions.append(
                {
                    "tool": "respond_deal_counter",
                    "deal_id": self.pending_deal.deal_id,
                    "counter_price": self.pending_deal.counter_price,
                }
            )

        allowed = self._goddess_allowed_positions()
        for entry in goddess_actions:
            if entry.get("tool") == "select_glass" and allowed is not None:
                entry["valid_glass_indices"] = [
                    g.index for g in self.glasses if not g.consumed and g.position in allowed
                ]
        dare_push = self.dare_status == "awaiting_push" or (
            self.dare_status == "none"
            and (self._dare_stage_uses_remaining() or self._dare_bonus_uses_remaining())
            and self.goddess_optional_window is not None
            and self.goddess_optional_window.open
            and self.goddess_peeked_this_turn.shuffle
        )
        if (
            self._dare_enabled()
            and dare_push
            and eff.get("effect") not in ("force_glass", "goddess_first")
        ):
            goddess_actions.append(
                {
                    "tool": "push_glass",
                    "valid_glass_indices": unconsumed,
                    "via_deal": self.dare_status == "awaiting_push",
                }
            )
        if self.pending_deal is not None and self.pending_deal.state == "awaiting_goddess":
            goddess_actions.append(
                {
                    "tool": "respond_deal",
                    "deal_id": self.pending_deal.deal_id,
                    "deal_kind": self.pending_deal.kind,
                    "price": self.pending_deal.price,
                    "text": self.pending_deal.text,
                }
            )

    def _directives_snapshot(self) -> DirectivesState:
        reason = self._hyp_unplayable()
        mod_hand = [
            ModCard(
                index=i,
                id=cid,
                name="催眠",
                playable=reason is None,
                unplayable_reason=reason,
                min_alcohol=self.options.hypnosis_min_alcohol,
                success_chance=self._hyp_chance(),
            )
            for i, cid in enumerate(self.mod_hand)
        ]
        return DirectivesState(
            enabled=self._directives_on(),
            mode=self._goddess_mode(),
            goddess_is_mcp=self._goddess_mcp(),
            deal_index=self.deal_index,
            cheers_count=self.cheers_count,
            dare=DareState(
                enabled=self._dare_enabled(),
                uses_remaining=self._dare_stage_uses_remaining(),
                bonus_uses_remaining=self._dare_bonus_uses_remaining(),
                active_position=self.dare_position,
                status=self.dare_status,
                via_deal=self.dare_via_deal,
                awaiting_push=self.dare_status == "awaiting_push",
                push_deadline_at=self._dare_push_deadline,
            ),
            hypnosis=HypnosisState(
                enabled=self._directives_on(),
                mod_hand=mod_hand,
                mod_hand_count=len(mod_hand),
                current_chance=self._hyp_chance(),
                chance_stage=self.goddess.intoxication_stage,
                pending_effect_choice=self.hyp_pending_choice,
                available_effects=list(self.hyp_available),
                kiss_sync_used=self.hyp_kiss_used,
                pukey_kiss=PukeyKissState(
                    active=self._pukey_kiss_adjustment_active(),
                    last_outcome=self.pukey_kiss_last_outcome,
                ),
                ever_granted=self.hyp_ever_granted,
                casts_this_deal=self.hyp_casts_this_deal,
                active_effect=(
                    HypnosisActiveEffect(**self.hyp_active_effect)
                    if self.hyp_active_effect is not None
                    else None
                ),
                rage_deals_remaining=self.rage_deals_remaining,
            ),
            goddess_allowed_positions=self._goddess_allowed_positions(),
            conflicting_native_cards=self._conflicting_native_cards(),
            active=[DirectiveEntry(**e) for e in self.active_entries],
            pending_deal=self.pending_deal.model_copy(deep=True) if self.pending_deal else None,
            deals_this_deal=self.deals_this_deal,
            deals_accepted_this_match=self.deals_accepted_this_match,
            deal_enabled=self._directives_on(),
        )

    # --- Native AI & Fallback ---

    def _maybe_run_native_ai(self) -> None:
        if self.active_seat is None or self.phase == "match_over":
            return
        seat = self.active_seat
        if self.is_seat_actively_controlled_by_mcp(seat):
            return
        auto = (
            self.options.auto_native_ai_goddess
            if seat == "goddess"
            else self.options.auto_native_ai_player
        )
        if not auto:
            return
        if (time.monotonic() - self._turn_entered_at) < self.options.native_ai_delay:
            return
        self._execute_native_fallback(seat, reason="native_ai")

    def _execute_native_fallback(self, seat: Seat, *, reason: str) -> None:
        self._record_event(
            event_type="fallback_executed",
            actor=seat,
            summary=f"Executed native fallback for {seat} ({reason}).",
            data={"reason": reason, "phase": self.phase},
            visibility="public",
        )
        unconsumed = [g.index for g in self.glasses if not g.consumed]
        if seat == "player":
            if self.phase == "player_turn" and unconsumed:
                self._drink_player_pick(unconsumed[0])
            elif self.phase == "player_select_glass":
                glass_index = next((i for i in unconsumed if self._player_select_block(i) is None), None)
                if glass_index is not None:
                    self._drink_player_pick(glass_index)
            elif self.phase == "player_respond_rule":
                if self.goddess.pending_rule_proposal is not None:
                    self.goddess.active_rules.append(self.goddess.pending_rule_proposal)
                    self.goddess.pending_rule_proposal = None
                self._enter_player_choose_skill_item()
            elif self.phase == "player_choose_skill_item" and self.player.skill_item_choices:
                chosen = self.player.skill_item_choices[0]
                self.player.skill_item_choices = []
                self._add_trick_card_to_hand(chosen)
                self._after_draw()
            elif self.phase == "player_discard":
                self._auto_discard(source=reason)
                self._start_round()
        else:
            if self.phase == "goddess_turn" and unconsumed:
                allowed = self._goddess_allowed_positions()
                glass_index = next(
                    (i for i in unconsumed if allowed is None or self.glasses[i].position in allowed),
                    None,
                )
                if glass_index is not None:
                    self._resolve_goddess_pick(glass_index)
            elif self.phase == "goddess_propose_rule" and self.goddess.rule_proposal_options:
                chosen = self.goddess.rule_proposal_options[0]
                self.goddess.rule_proposal_options = []
                self.goddess.pending_rule_proposal = chosen
                self._refund_duplicate_rule(chosen.id)
                self._advance_decision(
                    "player_respond_rule", "player", "respond_rule_proposal"
                )


async def _run_standalone(args: argparse.Namespace) -> None:
    opts = MockGameOptions(
        max_candles=args.max_candles,
        seed=args.seed,
        auto_native_ai_goddess=args.auto_native_ai_goddess,
        auto_native_ai_player=args.auto_native_ai_player,
    )
    mock = MockLuaGameBridge(Path(args.ipc_dir), options=opts)
    await mock.start()
    logger.info("MockLuaGameBridge running in %s (match=%s)", mock.ipc_dir, mock.match_id)
    try:
        while mock.phase != "match_over":
            await asyncio.sleep(0.1)
        # Keep emitting final match_over state briefly so clients read it
        await asyncio.sleep(1.0)
    finally:
        await mock.stop()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="tipsy-goddess-mock-game",
        description="Standalone mock Lua Bridge simulator for Tipsy Goddess MCP IPC.",
    )
    parser.add_argument("--ipc-dir", required=True, help="Shared IPC directory.")
    parser.add_argument("--max-candles", type=int, default=2)
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--auto-native-ai-goddess", action="store_true")
    parser.add_argument("--auto-native-ai-player", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO)
    asyncio.run(_run_standalone(args))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
