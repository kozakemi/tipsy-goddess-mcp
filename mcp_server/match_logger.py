"""Lightweight A3 JSONL match logger for truth/bluff analysis & video material.

Zero gameplay blocking: every write is a tiny best-effort append that never raises
into the MCP turn loop.
"""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from mcp_server.protocol import (
    DIRECTIVE_EVENT_TYPES,
    HYPNOSIS_EFFECTS,
    GameEvent,
    RawStateSnapshot,
    Seat,
)

_CHEER_EVENT_TYPES: frozenset[str] = frozenset(
    {"glass_drunk", "cheer_reveal", "cheer", "glasses_selected"}
)
_MATCH_END_EVENT_TYPES: frozenset[str] = frozenset(
    {"round_result", "match_ended", "match_over"}
)


class MatchLogger:
    """Appends structured per-turn dialogue, peek, Cheer reveal, and match_ended records."""

    def __init__(self, log_dir: Path | None) -> None:
        self.log_dir = log_dir
        self._current_match_id: str | None = None
        self._current_turn_key: tuple[str | None, int, int] | None = None
        self._goddess_shuffle_dialogues: list[str] = []
        self._goddess_peeked_shuffle: bool = False
        self._goddess_peeked_select: bool = False
        self._shuffle_peek_snapshot: list[dict[str, Any]] | None = None
        self._logged_match_ends: set[str] = set()
        # v1.2: per-match directive statistics (effects, casts, dares, deals)
        self._directive_stats: dict[str, dict[str, Any]] = {}

    @property
    def enabled(self) -> bool:
        return self.log_dir is not None

    def _log_path(self, match_id: str | None) -> Path | None:
        if self.log_dir is None:
            return None
        safe_id = "".join(
            ch if (ch.isalnum() or ch in ("_", "-")) else "_"
            for ch in (match_id or "match")
        )
        return self.log_dir / f"{safe_id}.jsonl"

    def _append(self, match_id: str | None, record: dict[str, Any]) -> None:
        path = self._log_path(match_id)
        if path is None:
            return
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            line = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
            with path.open("a", encoding="utf-8") as fh:
                fh.write(line + "\n")
        except OSError:
            pass

    def _sync_turn(self, snap: RawStateSnapshot) -> None:
        key = (snap.game.match_id, snap.game.round_number, snap.game.turn_number)
        if self._current_match_id != snap.game.match_id:
            self._current_match_id = snap.game.match_id
        if self._current_turn_key != key:
            # Reset per-turn shuffle speech & peek flags when match/round/turn advances
            # (keep within the same round only while turn_number stays the same)
            if (
                self._current_turn_key is None
                or self._current_turn_key[0] != key[0]
                or self._current_turn_key[1] != key[1]
                or (
                    snap.game.phase == "player_turn"
                    and not snap.table.goddess_peeked_this_turn.shuffle
                    and not snap.table.goddess_peeked_this_turn.select
                )
            ):
                self._goddess_shuffle_dialogues = []
                self._goddess_peeked_shuffle = False
                self._goddess_peeked_select = False
                self._shuffle_peek_snapshot = None
            self._current_turn_key = key

        if snap.table.goddess_peeked_this_turn.shuffle:
            self._goddess_peeked_shuffle = True
        if snap.table.goddess_peeked_this_turn.select:
            self._goddess_peeked_select = True
        if snap.goddess.shuffle_peek_memory:
            glasses = snap.goddess.shuffle_peek_memory.get("glasses")
            if isinstance(glasses, list):
                self._shuffle_peek_snapshot = glasses

    def _emit_match_ended(
        self,
        snap: RawStateSnapshot,
        *,
        winner: str | None = None,
        reason: str | None = None,
    ) -> None:
        match_key = snap.game.match_id or f"seq_{snap.seq}"
        if match_key in self._logged_match_ends:
            return
        self._logged_match_ends.add(match_key)
        resolved_winner = winner or snap.game.winner
        self._append(
            snap.game.match_id,
            {
                "kind": "match_ended",
                "ts": round(time.time(), 3),
                "match_id": snap.game.match_id,
                "round": snap.game.round_number,
                "turn": snap.game.turn_number,
                "winner": resolved_winner,
                "reason": reason,
                "player_alcohol": snap.player.alcohol,
                "player_max_alcohol": snap.player.max_alcohol,
                "player_candles": snap.player.candles,
                "goddess_alcohol": snap.goddess.alcohol,
                "goddess_max_alcohol": snap.goddess.max_alcohol,
                "goddess_candles": snap.goddess.candles,
                "player_drink_history": [dict(d) for d in snap.player.drink_history],
                "goddess_drink_history": [dict(d) for d in snap.goddess.drink_history],
                "player_tricks_used": [dict(t) for t in snap.player.tricks_used],
                "active_rules": [
                    {"id": r.id, "name": r.name} for r in snap.goddess.active_rules
                ],
                "directive_stats": self.directive_stats(snap.game.match_id),
            },
        )

    # --- v1.2 directive statistics ---

    @staticmethod
    def _empty_directive_stats() -> dict[str, Any]:
        return {
            "hypnosis_effect_chosen": {effect: 0 for effect in (*HYPNOSIS_EFFECTS, "dialogue_only")},
            "hypnosis_cast": {"total": 0, "success": 0, "failure": 0},
            "dare_resolved": {},
            "deal_accepted": {"count": 0, "coins": 0, "by_kind": {}},
        }

    def directive_stats(self, match_id: str | None = None) -> dict[str, Any]:
        """Return a copy of the directive statistics of `match_id` (or the current match)."""
        key = match_id if match_id is not None else self._current_match_id
        stats = self._directive_stats.get(key or "")
        if stats is None:
            stats = self._empty_directive_stats()
        return json.loads(json.dumps(stats))

    def _update_directive_stats(self, match_id: str | None, ev: GameEvent) -> bool:
        stats = self._directive_stats.setdefault(match_id or "", self._empty_directive_stats())
        data = ev.data or {}
        if ev.type == "hypnosis_effect_chosen":
            effect = str(data.get("effect") or "unknown")
            dist = stats["hypnosis_effect_chosen"]
            dist[effect] = int(dist.get(effect, 0)) + 1
            return True
        if ev.type == "hypnosis_cast":
            cast = stats["hypnosis_cast"]
            cast["total"] += 1
            cast["success" if bool(data.get("success")) else "failure"] += 1
            return True
        if ev.type == "dare_resolved":
            outcome = str(data.get("outcome") or "unknown")
            stats["dare_resolved"][outcome] = int(stats["dare_resolved"].get(outcome, 0)) + 1
            return True
        if ev.type == "deal_accepted":
            deals = stats["deal_accepted"]
            deals["count"] += 1
            try:
                deals["coins"] += int(data.get("price") or 0)
            except (TypeError, ValueError):
                pass
            kind = str(data.get("kind") or "unknown")
            deals["by_kind"][kind] = int(deals["by_kind"].get(kind, 0)) + 1
            return True
        return False

    def record_command_dialogue(
        self,
        *,
        seat: Seat,
        action: str,
        text: str,
        voice_id: str | None,
        snap: RawStateSnapshot | None,
        in_shuffle_window: bool = False,
    ) -> None:
        if not self.enabled or not text.strip():
            return
        if snap is not None:
            self._sync_turn(snap)
        if seat == "goddess" and (
            in_shuffle_window
            or (
                snap is not None
                and snap.goddess_optional_window is not None
                and snap.goddess_optional_window.open
            )
            or (snap is not None and snap.game.active_seat == "player")
        ):
            self._goddess_shuffle_dialogues.append(text.strip())

        self._append(
            snap.game.match_id if snap else None,
            {
                "kind": "dialogue",
                "ts": round(time.time(), 3),
                "match_id": snap.game.match_id if snap else None,
                "round": snap.game.round_number if snap else 0,
                "turn": snap.game.turn_number if snap else 0,
                "seat": seat,
                "action": action,
                "text": text.strip(),
                "voice_id": voice_id,
                "in_shuffle_window": in_shuffle_window,
                "goddess_peeked_this_turn": {
                    "shuffle": self._goddess_peeked_shuffle,
                    "select": self._goddess_peeked_select,
                },
            },
        )

    def record_snapshot_events(
        self, snap: RawStateSnapshot, new_events: list[GameEvent]
    ) -> None:
        if not self.enabled:
            return
        self._sync_turn(snap)
        for ev in new_events:
            if ev.type == "goddess_peeked":
                window = str(ev.data.get("window", "unknown"))
                if window == "shuffle":
                    self._goddess_peeked_shuffle = True
                elif window == "select":
                    self._goddess_peeked_select = True
                self._append(
                    snap.game.match_id,
                    {
                        "kind": "goddess_peeked",
                        "ts": round(time.time(), 3),
                        "match_id": snap.game.match_id,
                        "round": snap.game.round_number,
                        "turn": snap.game.turn_number,
                        "window": window,
                        "peeked_glasses": [
                            {
                                "index": g.index,
                                "position": g.position,
                                "drink_id": g.drink_id,
                                "drink_name": g.drink_name,
                                "abv_default": (
                                    g.abv_default if g.abv_default is not None else g.abv
                                ),
                            }
                            for g in snap.table.glasses
                            if not g.consumed
                        ],
                    },
                )
            elif ev.type in _CHEER_EVENT_TYPES:
                actual_glasses = [
                    {
                        "index": g.index,
                        "position": g.position,
                        "consumed": g.consumed,
                        "drink_id": g.drink_id,
                        "drink_name": g.drink_name,
                        "abv_default": (
                            g.abv_default if g.abv_default is not None else g.abv
                        ),
                        "effective_abv": (
                            g.effective_abv if g.effective_abv is not None else g.abv
                        ),
                        "modifiers": list(g.modifiers),
                    }
                    for g in snap.table.glasses
                ]
                self._append(
                    snap.game.match_id,
                    {
                        "kind": "cheer_reveal",
                        "ts": round(time.time(), 3),
                        "match_id": snap.game.match_id,
                        "round": snap.game.round_number,
                        "turn": snap.game.turn_number,
                        "actor": ev.actor,
                        "event_type": ev.type,
                        "summary": ev.summary,
                        "data": dict(ev.data),
                        "player_alcohol": snap.player.alcohol,
                        "player_max_alcohol": snap.player.max_alcohol,
                        "goddess_alcohol": snap.goddess.alcohol,
                        "goddess_max_alcohol": snap.goddess.max_alcohol,
                        "truth_check": {
                            "goddess_peeked_shuffle": self._goddess_peeked_shuffle,
                            "goddess_peeked_select": self._goddess_peeked_select,
                            "goddess_shuffle_dialogues": list(
                                self._goddess_shuffle_dialogues
                            ),
                            "shuffle_peek_snapshot": self._shuffle_peek_snapshot,
                            "actual_glasses": actual_glasses,
                        },
                    },
                )
            elif ev.type in DIRECTIVE_EVENT_TYPES:
                # v1.2 directive system: dare / hypnosis / bar deals
                stats_changed = self._update_directive_stats(snap.game.match_id, ev)
                self._append(
                    snap.game.match_id,
                    {
                        "kind": "directive_event",
                        "ts": round(time.time(), 3),
                        "match_id": snap.game.match_id,
                        "round": snap.game.round_number,
                        "turn": snap.game.turn_number,
                        "deal_index": snap.directives.deal_index,
                        "cheers_count": snap.directives.cheers_count,
                        "event_type": ev.type,
                        "event_id": ev.event_id,
                        "actor": ev.actor,
                        "summary": ev.summary,
                        "data": dict(ev.data),
                        "player_coins": snap.player.coins,
                        "player_alcohol": snap.player.alcohol,
                        "goddess_alcohol": snap.goddess.alcohol,
                        "goddess_stage": snap.goddess.intoxication_stage,
                    },
                )
                if stats_changed:
                    self._append(
                        snap.game.match_id,
                        {
                            "kind": "directive_stats",
                            "ts": round(time.time(), 3),
                            "match_id": snap.game.match_id,
                            "event_type": ev.type,
                            "stats": self.directive_stats(snap.game.match_id),
                        },
                    )
            elif ev.type in _MATCH_END_EVENT_TYPES:
                self._emit_match_ended(
                    snap,
                    winner=(
                        str(ev.data["winner"])
                        if ev.data.get("winner") is not None
                        else snap.game.winner
                    ),
                    reason=(
                        str(ev.data["reason"])
                        if ev.data.get("reason") is not None
                        else ev.type
                    ),
                )

        # Also capture match_over / winner directly from snapshot state even if no event accompanied it
        if snap.game.phase == "match_over" or snap.game.winner is not None:
            self._emit_match_ended(snap)
