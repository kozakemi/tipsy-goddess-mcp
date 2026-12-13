"""IPC Protocol v1.2 schemas and constants (docs/protocol.md + docs/directive_system_design.md §7)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

PROTOCOL_VERSION = "1.2"
SUPPORTED_PROTOCOL_VERSIONS: frozenset[str] = frozenset({"1.0", "1.1", "1.2"})

Seat = Literal["player", "goddess"]
VALID_SEATS: tuple[Seat, ...] = ("player", "goddess")
GlassPosition = Literal["left", "center", "right"]


def _as_dict(value: Any) -> Any:
    """Lenient JSON-object coercion for Lua payloads (`null` / empty `[]` -> `{}`)."""
    if value is None:
        return {}
    if isinstance(value, list) and not value:
        return {}
    return value


def _as_list(value: Any) -> Any:
    """Lenient JSON-array coercion for Lua payloads (`null` / untagged empty `{}` -> `[]`)."""
    if value is None:
        return []
    if isinstance(value, dict) and not value:
        return []
    return value


def _as_optional_dict(value: Any) -> Any:
    """`[]` / `{}` -> None for optional object fields (Lua cannot encode an empty table as null)."""
    if isinstance(value, (list, dict)) and not value:
        return None
    return value


# --- Control File (MCP Server -> Lua Bridge) ---


class DebugControl(BaseModel):
    omniscient: bool = False


class PureBattleControl(BaseModel):
    """Synchronized True Pure Battle Mode loadout parameters."""

    difficulty: Literal["normal", "hard"] = "normal"
    goddess_hp_mode: Literal["fixed", "endless"] = "fixed"
    goddess_fixed_hp: int = 108
    endless_start_hp: int = 108
    endless_start_round: int = 0
    virtue_souls_count: int = 0
    gold_silver_souls_count: int = 0
    temp_souls: list[str] = Field(default_factory=list)
    starting_coins: int = 300
    reset_hand_on_rematch: bool = True


class SeatLease(BaseModel):
    claimed: bool = False
    client_id: str | None = None
    heartbeat_at: float = 0.0
    ttl_seconds: float = 10.0
    latest_cmd_seq: int = 0


class ControlSeats(BaseModel):
    player: SeatLease = Field(default_factory=SeatLease)
    goddess: SeatLease = Field(default_factory=SeatLease)


class ControlFile(BaseModel):
    protocol_version: str = PROTOCOL_VERSION
    server_session_id: str
    updated_at: float
    pure_battle_mode: bool = False
    fast_forward: bool = False
    goddess_can_peek: bool = False
    shuffle_window_hold_seconds: float = 0.0
    public_history: bool = True
    voice_enabled: bool = True
    ui_settings_bridge_id: str | None = None
    ui_settings_ack_seq: int = 0
    pure_battle: PureBattleControl = Field(default_factory=PureBattleControl)
    debug: DebugControl = Field(default_factory=DebugControl)
    seats: ControlSeats = Field(default_factory=ControlSeats)


# --- Command Envelope (MCP Server -> Lua Bridge) ---


class DialoguePayload(BaseModel):
    text: str
    emotion: str | None = None
    voice_id: str | None = None
    voice_asset_path: str | None = None


class CommandEnvelope(BaseModel):
    protocol_version: str = PROTOCOL_VERSION
    cmd_id: str
    server_session_id: str
    seat: Seat
    seq: int
    sent_at: float
    decision_id: str | None = None
    action: str
    params: dict[str, Any] = Field(default_factory=dict)
    dialogue: DialoguePayload | None = None


# --- State Snapshot (Lua Bridge -> MCP Server) ---


class PureBattleSnapshotInfo(BaseModel):
    """Active True Pure Battle Mode parameters exposed in GameInfo when pure_battle_mode is true."""

    difficulty: Literal["normal", "hard"] = "normal"
    goddess_hp_mode: Literal["fixed", "endless"] = "fixed"
    goddess_fixed_hp: int | None = None
    endless_round: int | None = None
    virtue_souls_count: int = 0
    gold_silver_souls_count: int = 0
    temp_souls: list[str] = Field(default_factory=list)


class GameInfo(BaseModel):
    in_match: bool = False
    match_id: str | None = None
    round_number: int = 0
    turn_number: int = 0
    phase: str = "idle"
    active_seat: Seat | None = None
    decision_id: str | None = None
    decision_type: str | None = None
    winner: Literal["player", "goddess", "draw"] | None = None
    difficulty: Literal["normal", "hard"] = "normal"
    pure_battle_mode: bool = False
    fast_forward: bool = False
    pure_battle_config: PureBattleSnapshotInfo | None = None


class OptionalDecisionWindow(BaseModel):
    """Non-blocking optional decision window (e.g. Hell Mode shuffle window)."""

    window: Literal["shuffle"] = "shuffle"
    window_id: str
    open: bool = False
    opened_at: float = 0.0
    can_peek: bool = True


class TakeoverControl(BaseModel):
    paused: bool = False
    hotkey: str = "F8"
    paused_seats: list[Seat] = Field(default_factory=list)
    seat_states: dict[str, str] = Field(
        default_factory=lambda: {"player": "human", "goddess": "native_ai"}
    )

    def is_seat_paused(self, seat: Seat) -> bool:
        return self.paused or seat in self.paused_seats


class GlassState(BaseModel):
    index: int
    position: GlassPosition | None = None
    consumed: bool = False
    known_by_player: bool = False
    known_by_goddess: bool = False
    peeked_by_goddess: bool = False
    effects_known_by_goddess: bool = False
    # Base drink (visible to Goddess on peek)
    drink_id: str | None = None
    drink_name: str | None = None
    abv_default: float | int | None = None
    tp: float | int | None = None
    # Effective / player-applied effects (hidden from Goddess on peek)
    effective_abv: float | int | None = None
    abv: float | int | None = None
    effects: list[str] = Field(default_factory=list)
    modifiers: list[str] = Field(default_factory=list)


class PeekedThisTurn(BaseModel):
    shuffle: bool = False
    select: bool = False


class TableState(BaseModel):
    glasses: list[GlassState] = Field(default_factory=list)
    goddess_peeked_this_turn: PeekedThisTurn = Field(default_factory=PeekedThisTurn)
    goddess_peek_blocked_reason: str | None = None
    reroll_cost: int | None = None
    reroll_count: int | None = None
    free_rerolls_per_turn: int | None = None
    reroll_cost_schedule: list[int] | None = None
    rule_change_cost: int | None = None
    rule_change_cost_schedule: list[int] | None = None
    trick_tax_cost: int | None = None
    dealt_drinks: list[dict[str, Any]] | None = None


class NamedItem(BaseModel):
    id: str
    name: str
    description: str = ""
    index: int | None = None
    extra: dict[str, Any] = Field(default_factory=dict)


class TrickCard(BaseModel):
    index: int
    id: str
    name: str
    description: str = ""
    rank: int | None = None
    playable: bool = True
    requires_target_glass: bool = False
    min_alcohol: float | int = 0


class PlayerState(BaseModel):
    alcohol: float | int = 0
    max_alcohol: float | int = 100
    intoxication_stage: str = "A"
    candles: int = 3
    max_candles: int = 3
    coins: int = 0
    level: int | None = None
    initial_hand_count: int | None = None
    souls: list[NamedItem] = Field(default_factory=list)
    hand: list[TrickCard] = Field(default_factory=list)
    # Max hand size (UBCS_PlayerProgressSubsystem:GetHandLimit(); player-level dependent) and the
    # number of cards that must be discarded while phase == "player_discard" (0 otherwise).
    # Both are Player-only information (stripped from the Goddess projection).
    hand_limit: int | None = None
    discard_required: int = 0
    skill_item_choices: list[NamedItem] = Field(default_factory=list)
    # A4 Public History fields
    drink_history: list[dict[str, Any]] = Field(default_factory=list)
    special_drinks_drunk: list[str] = Field(default_factory=list)
    tricks_used: list[dict[str, Any]] = Field(default_factory=list)


class RuleGauge(BaseModel):
    """`goddess.rule_gauge` = `{value: FamRuleGauge, max: FamRuleGaugeMax}` (public to both seats)."""

    model_config = ConfigDict(extra="allow")

    value: float | int = 0
    max: float | int = 0


class GoddessState(BaseModel):
    alcohol: float | int = 0
    max_alcohol: float | int = 100
    intoxication_stage: str = "A"
    candles: int = 3
    max_candles: int = 3
    souls: list[NamedItem] = Field(default_factory=list)
    active_rules: list[NamedItem] = Field(default_factory=list)
    rule_proposal_options: list[NamedItem] = Field(default_factory=list)
    pending_rule_proposal: NamedItem | None = None
    # A4 Public History & A1 Shuffle Peek Memory
    drink_history: list[dict[str, Any]] = Field(default_factory=list)
    shuffle_peek_memory: dict[str, Any] | None = None
    # v1.2: Femme rule gauge `{ "value": FamRuleGauge, "max": FamRuleGaugeMax }` (public to both seats)
    rule_gauge: RuleGauge | None = None

    @field_validator("rule_gauge", mode="before")
    @classmethod
    def _coerce_rule_gauge(cls, value: Any) -> Any:
        return _as_optional_dict(value)


def _coerce_legal_entries(value: Any) -> Any:
    """Accept `{"tool": ...}` dicts and bare action-name strings (v1.2 tokens) alike."""
    value = _as_list(value)
    if not isinstance(value, list):
        return value
    out: list[dict[str, Any]] = []
    for entry in value:
        if isinstance(entry, str) and entry.strip():
            out.append({"tool": entry.strip()})
        elif isinstance(entry, dict):
            out.append(entry)
    return out


class LegalActionsBySeat(BaseModel):
    player: list[dict[str, Any]] = Field(default_factory=list)
    goddess: list[dict[str, Any]] = Field(default_factory=list)

    @field_validator("player", "goddess", mode="before")
    @classmethod
    def _coerce_entries(cls, value: Any) -> Any:
        return _coerce_legal_entries(value)


class GameEvent(BaseModel):
    event_id: int
    type: str
    actor: str | None = None
    summary: str = ""
    data: dict[str, Any] = Field(default_factory=dict)
    visibility: Literal["public", "player", "goddess"] = "public"
    timestamp: float = 0.0


class HumanChatMessage(BaseModel):
    chat_id: int
    sender: str = "human"
    text: str
    target_seat: Literal["all", "player", "goddess"] = "all"
    timestamp: float = 0.0


class CommandAck(BaseModel):
    cmd_id: str
    seat: Seat
    seq: int
    status: Literal["ok", "error"]
    error_code: str | None = None
    message: str = ""
    # v1.2 (optional): structured result payload, e.g. the `hypnosis_cast` roll for
    # `play_hypnosis` or `{deal: ...}` for deal commands. Absent on v1.0/v1.1 bridges.
    data: dict[str, Any] | None = None

    @field_validator("data", mode="before")
    @classmethod
    def _coerce_data(cls, value: Any) -> Any:
        return _as_optional_dict(value)


# --- v1.2 Directive System v2.0 (docs/directive_system_design.md §7 + shared contract §3) ---
#
# All fields have defaults and the models accept unknown extra keys, so older bridges (no
# `directives` block at all) and newer/partial Lua payloads never break snapshot parsing
# (a parse failure would stall state ingestion).

GLASS_POSITIONS: tuple[str, ...] = ("left", "center", "right")
POSITION_LABELS_ZH: dict[str, str] = {"left": "左边", "center": "中间", "right": "右边"}

HYPNOSIS_EFFECTS: tuple[str, ...] = (
    "goddess_first",
    "force_glass",
    "kiss_sync",
    "no_drink_taunt",
)
HYPNOSIS_CARD_ID = "MOD_HYPNOSIS"
DEAL_KINDS: tuple[str, ...] = ("dialogue", "dare", "no_peek")
DEAL_DECISIONS: tuple[str, ...] = ("accept", "reject", "counter")

# Numeric limits mirrored from config.lua `directives` (Lua stays authoritative).
DIRECTIVE_TEXT_MAX_CHARS = 40  # dialogue_only / deal dialogue text (tone mode)
EXACT_LINE_MAX_CHARS = 20  # quoted exact-line mode
DEAL_MIN_PRICE = 10
DEAL_MAX_ACCEPTED_PER_MATCH = 2
DEAL_MAX_OFFERS_PER_DEAL = 1

# legal_actions tokens added by v1.2 (contract §1).
DIRECTIVE_PLAYER_ACTIONS: tuple[str, ...] = (
    "play_hypnosis",
    "choose_hypnosis_effect",
    "offer_deal",
    "respond_deal_counter",
)
DIRECTIVE_GODDESS_ACTIONS: tuple[str, ...] = ("push_glass", "respond_deal")

# ACK `error_code`s of the directive system (contract §2).
DIRECTIVE_ERROR_CODES: frozenset[str] = frozenset(
    {
        "DIRECTIVES_DISABLED",
        "HYPNOSIS_NOT_PLAYABLE",
        "HYPNOSIS_NO_PENDING_CHOICE",
        "EFFECT_NOT_ALLOWED",
        "DARE_NOT_ALLOWED",
        "DEAL_NOT_ALLOWED",
        "DEAL_NOT_FOUND",
        "INVALID_PRICE",
        "INSUFFICIENT_COINS",
        "BOARD_STATE_UNSETTLED",
        "DIRECTIVE_VIOLATION",
        "WRONG_PHASE",
    }
)

_QUOTE_PAIRS: tuple[tuple[str, str], ...] = (
    ("“", "”"),
    ("「", "」"),
    ("『", "』"),
    ("‘", "’"),
    ('"', '"'),
    ("'", "'"),
)


def classify_dialogue_text(text: str) -> tuple[str, str]:
    """Return `(mode, line)` for a dialogue_only / deal-dialogue text.

    Contract §1: a text containing a pair of quotes whose content is 1..20 chars is "exact" mode
    (`line` = the quoted content the Goddess must say verbatim); anything else is "tone" mode
    (`line` = the whole text, a tone / form-of-address the Goddess answers with next).
    """
    cleaned = text.strip()
    for left, right in _QUOTE_PAIRS:
        start = cleaned.find(left)
        if start < 0:
            continue
        end = cleaned.find(right, start + len(left))
        if end < 0:
            continue
        inner = cleaned[start + len(left) : end].strip()
        if inner and len(inner) <= EXACT_LINE_MAX_CHARS:
            return "exact", inner
    return "tone", cleaned


class ModCard(BaseModel):
    model_config = ConfigDict(extra="allow")

    index: int = 0
    id: str = ""
    name: str = ""
    playable: bool = False
    unplayable_reason: str | None = None
    min_alcohol: float | int = 0
    success_chance: float | None = None


class DareState(BaseModel):
    """「这杯我敢留」 (Goddess Dare / Push)."""

    model_config = ConfigDict(extra="allow")

    enabled: bool = False
    uses_remaining: int = 0  # ordinary uses for the current intoxication stage
    bonus_uses_remaining: int = 0  # active push only, available after Kiss Sync
    active_position: str | None = None
    # none | awaiting_push (dare deal accepted, she must push) | active | kept | forced | cancelled
    status: str = "none"
    via_deal: bool = False
    # P1 extras (outside contract §3; optional): mirror of status == "awaiting_push" + push deadline.
    awaiting_push: bool = False
    push_deadline_at: float | None = None

    @field_validator("push_deadline_at", mode="before")
    @classmethod
    def _coerce_deadline(cls, value: Any) -> Any:
        return None if isinstance(value, (list, dict)) else value


class HypnosisActiveEffect(BaseModel):
    """The resolved effect of a successful Hypnosis roll (lives for the current deal)."""

    model_config = ConfigDict(extra="allow")

    effect: str = ""
    # goddess_first
    stage: str | None = None  # awaiting_goddess | goddess_locked
    goddess_position: str | None = None
    # force_glass
    position: str | None = None
    # dialogue_only
    mode: str | None = None  # exact | tone
    text: str | None = None


class PukeyKissOutcome(BaseModel):
    outcome: Literal["success", "split"]
    player_gain: int
    goddess_gain: int
    raw_gain: int
    deal_index: int
    cheers_count: int


class PukeyKissState(BaseModel):
    active: bool = False
    last_outcome: PukeyKissOutcome | None = None

    @field_validator("last_outcome", mode="before")
    @classmethod
    def _coerce_outcome(cls, value: Any) -> Any:
        return _as_optional_dict(value)


class HypnosisState(BaseModel):
    model_config = ConfigDict(extra="allow")

    enabled: bool = False
    mod_hand: list[ModCard] = Field(default_factory=list)
    mod_hand_count: int = 0
    current_chance: float | None = None
    chance_stage: str | None = None
    pending_effect_choice: bool = False
    available_effects: list[str] = Field(default_factory=list)
    kiss_sync_used: bool = False
    pukey_kiss: PukeyKissState = Field(default_factory=PukeyKissState)
    ever_granted: bool = False
    casts_this_deal: int = 0
    active_effect: HypnosisActiveEffect | None = None
    rage_deals_remaining: int = 0

    @field_validator("mod_hand", "available_effects", mode="before")
    @classmethod
    def _coerce_lists(cls, value: Any) -> Any:
        return _as_list(value)

    @field_validator("active_effect", mode="before")
    @classmethod
    def _coerce_effect(cls, value: Any) -> Any:
        return _as_optional_dict(value)

    @field_validator("pukey_kiss", mode="before")
    @classmethod
    def _coerce_pukey_kiss(cls, value: Any) -> Any:
        return _as_dict(value)

    @model_validator(mode="after")
    def _default_hand_count(self) -> "HypnosisState":
        if self.mod_hand and self.mod_hand_count < len(self.mod_hand):
            self.mod_hand_count = len(self.mod_hand)
        return self


class DirectiveEntry(BaseModel):
    """One performance constraint in `directives.active` (from hypnosis dialogue_only or a deal)."""

    model_config = ConfigDict(extra="allow")

    id: str = ""
    source: str = "hypnosis"  # hypnosis | deal
    kind: str = "say_line"  # say_line | tone
    text: str = ""
    status: str = "active"  # active | fulfilled | ended


class PendingDeal(BaseModel):
    model_config = ConfigDict(extra="allow")

    deal_id: str = ""
    kind: str = "dialogue"  # dialogue | dare | no_peek
    price: int = 0
    counter_price: int | None = None
    text: str | None = None
    state: str = "awaiting_goddess"  # awaiting_goddess | awaiting_player
    deadline_at: float | None = None
    deal_index: int | None = None


class DirectivesState(BaseModel):
    """Top-level `directives` snapshot block (contract §3). Defaults represent pre-v1.2 bridges."""

    model_config = ConfigDict(extra="allow")

    enabled: bool = False
    mode: Literal["native", "chaos", "hell"] | None = None
    goddess_is_mcp: bool = False
    deal_index: int = 0
    cheers_count: int = 0
    dare: DareState = Field(default_factory=DareState)
    hypnosis: HypnosisState = Field(default_factory=HypnosisState)
    goddess_allowed_positions: list[str] | None = None
    conflicting_native_cards: list[str] = Field(default_factory=list)
    active: list[DirectiveEntry] = Field(default_factory=list)
    pending_deal: PendingDeal | None = None
    deals_this_deal: int = 0
    deals_accepted_this_match: int = 0
    deal_enabled: bool = False
    forced_rule_proposal: str | None = None

    @field_validator("forced_rule_proposal", mode="before")
    @classmethod
    def _coerce_forced_rule(cls, value: Any) -> Any:
        if isinstance(value, (list, dict)) or value == "":
            return None
        return value

    @field_validator("dare", "hypnosis", mode="before")
    @classmethod
    def _coerce_objects(cls, value: Any) -> Any:
        return _as_dict(value)

    @field_validator("conflicting_native_cards", "active", mode="before")
    @classmethod
    def _coerce_lists(cls, value: Any) -> Any:
        return _as_list(value)

    @field_validator("goddess_allowed_positions", mode="before")
    @classmethod
    def _coerce_allowed(cls, value: Any) -> Any:
        # Lua cannot encode an empty table as null; "no allowed positions" is never meaningful.
        if isinstance(value, (list, dict)) and not value:
            return None
        return value

    @field_validator("pending_deal", mode="before")
    @classmethod
    def _coerce_pending(cls, value: Any) -> Any:
        return _as_optional_dict(value)


# Pending-deal states in which each side is expected to answer.
DEAL_AWAITING_GODDESS_STATES: frozenset[str] = frozenset({"awaiting_goddess"})
DEAL_AWAITING_PLAYER_STATES: frozenset[str] = frozenset({"awaiting_player"})

# Contract §4 directive-system event types (all `visibility="public"`).
DIRECTIVE_EVENT_TYPES: frozenset[str] = frozenset(
    {
        "hypnosis_granted",
        "hypnosis_cast",
        "hypnosis_effect_chosen",
        "hypnosis_chance_reset",
        "kiss_sync_applied",
        "pukey_kiss_adjusted",
        "goddess_first_ready",
        "goddess_first_locked",
        "force_glass_capped",
        "no_drink_taunt_reward",
        "goddess_rage",
        "dare_pushed",
        "dare_resolved",
        "deal_offered",
        "deal_countered",
        "deal_accepted",
        "deal_rejected",
        "deal_expired",
        "deal_cancelled",
        "rule_reroll_refunded",
        "hard_floor_applied",
        "check_extra_reveal_adjusted",
    }
)
DEAL_SETTLED_EVENT_TYPES: frozenset[str] = frozenset(
    {"deal_accepted", "deal_rejected", "deal_expired", "deal_cancelled"}
)


class UISettingsSync(BaseModel):
    """Bidirectional in-game UMG control bar overrides (monotonically sequenced)."""

    seq: int = 0
    goddess_can_peek: bool | None = None
    pure_battle_mode: bool | None = None
    fast_forward: bool | None = None
    pure_battle: PureBattleControl | None = None


class RawStateSnapshot(BaseModel):
    protocol_version: str = PROTOCOL_VERSION
    bridge_session_id: str
    seq: int
    sent_at: float
    game: GameInfo = Field(default_factory=GameInfo)
    goddess_optional_window: OptionalDecisionWindow | None = None
    ui_settings: UISettingsSync | None = None
    takeover_control: TakeoverControl = Field(default_factory=TakeoverControl)
    table: TableState = Field(default_factory=TableState)
    player: PlayerState = Field(default_factory=PlayerState)
    goddess: GoddessState = Field(default_factory=GoddessState)
    legal_actions: LegalActionsBySeat = Field(default_factory=LegalActionsBySeat)
    events: list[GameEvent] = Field(default_factory=list)
    human_chat_events: list[HumanChatMessage] = Field(default_factory=list)
    command_acks: list[CommandAck] = Field(default_factory=list)
    # v1.2 directive system (dare + hypnosis card + bar deals); absent on older bridges.
    directives: DirectivesState = Field(default_factory=DirectivesState)

    @field_validator("directives", mode="before")
    @classmethod
    def _coerce_directives(cls, value: Any) -> Any:
        return _as_dict(value)
