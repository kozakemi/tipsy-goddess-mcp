"""Snapshot checks for normal turn decisions and in-phase action completion."""

from collections.abc import Set
from typing import Any

from mcp_server.protocol import RawStateSnapshot, Seat


def action_mutation_signature(snap: RawStateSnapshot) -> tuple[Any, ...]:
    """Fingerprint state that actions can change while keeping the same decision ID."""
    pending_rule = snap.goddess.pending_rule_proposal
    directives = snap.directives
    hypnosis = directives.hypnosis
    effect = hypnosis.active_effect
    return (
        snap.game.decision_id,
        snap.game.phase,
        len(snap.player.hand),
        tuple(card.id for card in snap.player.hand),
        snap.player.alcohol,
        snap.player.coins,
        snap.goddess.alcohol,
        pending_rule.id if pending_rule is not None else None,
        len(snap.goddess.active_rules),
        tuple(
            (glass.consumed, glass.known_by_player, glass.known_by_goddess, glass.drink_id, glass.abv)
            for glass in snap.table.glasses
        ),
        # v1.2 directive state (Hypnosis may keep the same decision ID)
        hypnosis.mod_hand_count,
        hypnosis.pending_effect_choice,
        hypnosis.casts_this_deal,
        hypnosis.kiss_sync_used,
        (effect.effect, effect.stage, effect.goddess_position, effect.position) if effect is not None else None,
        directives.dare.status,
        tuple(directives.goddess_allowed_positions or ()),
    )


def turn_decision_candidate(
    snap: RawStateSnapshot,
    seat: Seat,
    *,
    timed_out_decisions: Set[str],
    exclude_decision_id: str | None,
    require_mutation_from: tuple[Any, ...] | None,
) -> tuple[str | None, bool]:
    """Return the candidate ID and whether it needs the same-decision grace period."""
    decision_id = snap.game.decision_id
    if (
        decision_id is None
        or not snap.game.in_match
        or snap.game.active_seat != seat
        or snap.takeover_control.is_seat_paused(seat)
        or decision_id in timed_out_decisions
    ):
        return None, False

    if require_mutation_from is None:
        return (None if decision_id == exclude_decision_id else decision_id), False
    if decision_id != require_mutation_from[0]:
        return decision_id, False
    if action_mutation_signature(snap) == require_mutation_from:
        return None, False
    return decision_id, True
