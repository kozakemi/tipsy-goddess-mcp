"""Configuration models and TOML loader for the Tipsy Goddess MCP Server."""

from __future__ import annotations

import os
import tomllib
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

VALID_PURE_BATTLE_TEMP_SOULS: tuple[str, ...] = (
    "SOULS_COMMON_BLESSED01",
    "SOULS_COMMON_DRUNKARD01",
    "SOULS_COMMON_MISER01",
    "SOULS_COMMON_REJECTION01",
    "SOULS_COMMON_PRIDE05",
    "SOULS_COMMON_SLOTH05",
    "SOULS_COMMON_LUST05",
    "SOULS_COMMON_WRATH05",
    "SOULS_COMMON_GREED05",
    "SOULS_COMMON_ENVY05",
    "SOULS_COMMON_GLUTTONY05",
)
VALID_PURE_BATTLE_TEMP_SOULS_SET: frozenset[str] = frozenset(VALID_PURE_BATTLE_TEMP_SOULS)


def default_ipc_dir() -> Path:
    """Return the default shared IPC directory on Windows (or local fallback)."""
    local_app_data = os.environ.get("LOCALAPPDATA")
    if local_app_data:
        return Path(local_app_data) / "TipsyGoddessMCP" / "ipc"
    return Path.cwd() / "ipc"


class ServerSection(BaseModel):
    host: str = "127.0.0.1"
    port: int = 47651
    data_dir: str = "data"


class IPCSection(BaseModel):
    dir: str = ""
    poll_interval_seconds: float = Field(default=0.015, gt=0.004)
    heartbeat_interval_seconds: float = Field(default=2.0, gt=0.05)
    seat_lease_ttl_seconds: float = Field(default=10.0, gt=0.2)
    bridge_stale_timeout_seconds: float = Field(default=4.0, gt=0.5)
    command_ack_timeout_seconds: float = Field(default=5.0, gt=0.1)
    retain_state_files: int = Field(default=20, ge=2)


class TurnSection(BaseModel):
    timeout_seconds: float = Field(default=60.0, gt=0.1)
    default_wait_seconds: float = Field(default=30.0, gt=0.1)


class GameSection(BaseModel):
    pure_battle_mode: bool = False
    fast_forward: bool = False


class PureBattleSection(BaseModel):
    """True Pure Battle Mode (Lv.20, all trick cards Lv.MAX) loadout & HP configuration."""

    difficulty: Literal["normal", "hard"] = "normal"
    goddess_hp_mode: Literal["fixed", "endless"] = "fixed"
    goddess_fixed_hp: int = Field(default=108, ge=6, le=999)
    endless_start_hp: int = Field(default=108, ge=6, le=999)
    endless_start_round: int = Field(default=0, ge=0, le=99)
    virtue_souls_count: int = Field(default=0, ge=0, le=7)
    gold_silver_souls_count: int = Field(default=0, ge=0, le=2)
    temp_souls: list[str] = Field(default_factory=list)
    starting_coins: int = Field(default=300, ge=0, le=999)
    reset_hand_on_rematch: bool = True

    @field_validator("temp_souls")
    @classmethod
    def _validate_temp_souls(cls, value: list[str]) -> list[str]:
        deduped: list[str] = []
        seen: set[str] = set()
        for raw_id in value:
            sid = str(raw_id).strip()
            if not sid or sid in seen:
                continue
            if sid not in VALID_PURE_BATTLE_TEMP_SOULS_SET:
                raise ValueError(
                    f"Unsupported Pure Battle temp_soul '{sid}'. "
                    f"Valid IDs: {', '.join(VALID_PURE_BATTLE_TEMP_SOULS)}"
                )
            seen.add(sid)
            deduped.append(sid)
        if len(deduped) > 3:
            raise ValueError(
                "pure_battle.temp_souls supports at most 3 common souls (vanilla SoulDropCount = 3)."
            )
        return deduped


class GoddessSection(BaseModel):
    can_peek: bool = False
    shuffle_window_hold_seconds: float = Field(default=0.0, ge=0.0)


class InfoSection(BaseModel):
    public_history: bool = True


class VoiceSection(BaseModel):
    enabled: bool = True


class LoggingSection(BaseModel):
    match_log_dir: str = ""


class DebugSection(BaseModel):
    omniscient: bool = False


class DirectivesSection(BaseModel):
    """Server-side switches for the v1.2 directive system (dare + hypnosis card + bar deals).

    Gameplay numbers (success chances, prices, limits, timeouts) live in the Lua `config.lua`
    `directives` block; Lua is authoritative. The server only gates its tools (`enabled = false`
    makes every directive tool return DIRECTIVES_DISABLED) and uses the two timeouts as the
    fallback countdown shown in briefs when a pending deal carries no `deadline_at`.
    """

    enabled: bool = True
    deal_response_timeout_s: float = Field(default=20.0, gt=0.0)
    deal_counter_timeout_s: float = Field(default=15.0, gt=0.0)


class AppConfig(BaseModel):
    server: ServerSection = Field(default_factory=ServerSection)
    ipc: IPCSection = Field(default_factory=IPCSection)
    turn: TurnSection = Field(default_factory=TurnSection)
    game: GameSection = Field(default_factory=GameSection)
    pure_battle: PureBattleSection = Field(default_factory=PureBattleSection)
    goddess: GoddessSection = Field(default_factory=GoddessSection)
    info: InfoSection = Field(default_factory=InfoSection)
    voice: VoiceSection = Field(default_factory=VoiceSection)
    logging: LoggingSection = Field(default_factory=LoggingSection)
    debug: DebugSection = Field(default_factory=DebugSection)
    directives: DirectivesSection = Field(default_factory=DirectivesSection)

    def resolved_ipc_dir(self) -> Path:
        if self.ipc.dir.strip():
            return Path(self.ipc.dir).expanduser().resolve()
        return default_ipc_dir().resolve()

    def resolved_data_dir(self, base_dir: Path | None = None) -> Path:
        raw = Path(self.server.data_dir)
        if raw.is_absolute():
            return raw
        root = base_dir if base_dir is not None else Path.cwd()
        return (root / raw).resolve()

    def resolved_match_log_dir(self, base_dir: Path | None = None) -> Path | None:
        if not self.logging.match_log_dir.strip():
            return None
        raw = Path(self.logging.match_log_dir)
        if raw.is_absolute():
            return raw
        root = base_dir if base_dir is not None else Path.cwd()
        return (root / raw).resolve()


def _parse_bool_env(val: str) -> bool:
    return val.strip().lower() in {"1", "true", "yes", "on"}


def load_config(config_path: str | Path | None = None) -> AppConfig:
    """Load TOML configuration from explicit path, ./config.toml, or defaults."""
    chosen: Path | None = None
    if config_path is not None:
        chosen = Path(config_path)
        if not chosen.exists():
            raise FileNotFoundError(f"Config file not found: {chosen}")
    else:
        for candidate in (Path("config.toml"), Path("config.example.toml")):
            if candidate.exists():
                chosen = candidate
                break

    data: dict[str, Any] = {}
    if chosen is not None:
        with chosen.open("rb") as fh:
            data = tomllib.load(fh)

    cfg = AppConfig.model_validate(data)

    # Optional environment variable overrides for automation / E2E tests
    if env_ipc := os.environ.get("TIPSY_MCP_IPC_DIR"):
        cfg.ipc.dir = env_ipc
    if env_data := os.environ.get("TIPSY_MCP_DATA_DIR"):
        cfg.server.data_dir = env_data
    if env_omni := os.environ.get("TIPSY_MCP_OMNISCIENT"):
        cfg.debug.omniscient = _parse_bool_env(env_omni)
    if env_pure := os.environ.get("TIPSY_MCP_PURE_BATTLE"):
        cfg.game.pure_battle_mode = _parse_bool_env(env_pure)
    if env_ff := os.environ.get("TIPSY_MCP_FAST_FORWARD"):
        cfg.game.fast_forward = _parse_bool_env(env_ff)
    if env_pb_diff := os.environ.get("TIPSY_MCP_PB_DIFFICULTY"):
        diff_norm = env_pb_diff.strip().lower()
        if diff_norm in ("normal", "hard"):
            cfg.pure_battle.difficulty = diff_norm  # type: ignore[assignment]
    if env_pb_mode := os.environ.get("TIPSY_MCP_PB_HP_MODE"):
        mode_norm = env_pb_mode.strip().lower()
        if mode_norm in ("fixed", "endless"):
            cfg.pure_battle.goddess_hp_mode = mode_norm  # type: ignore[assignment]
    if env_pb_hp := os.environ.get("TIPSY_MCP_PB_FIXED_HP"):
        cfg.pure_battle.goddess_fixed_hp = max(6, min(999, int(env_pb_hp)))
    if env_hell := os.environ.get("TIPSY_MCP_HELL") or os.environ.get(
        "TIPSY_MCP_GODDESS_CAN_PEEK"
    ):
        cfg.goddess.can_peek = _parse_bool_env(env_hell)
    if env_hold := os.environ.get("TIPSY_MCP_SHUFFLE_HOLD"):
        cfg.goddess.shuffle_window_hold_seconds = max(0.0, float(env_hold))
    if env_pub := os.environ.get("TIPSY_MCP_PUBLIC_HISTORY"):
        cfg.info.public_history = _parse_bool_env(env_pub)
    if env_voice := os.environ.get("TIPSY_MCP_VOICE"):
        cfg.voice.enabled = _parse_bool_env(env_voice)
    if env_log_dir := os.environ.get("TIPSY_MCP_MATCH_LOG_DIR"):
        cfg.logging.match_log_dir = env_log_dir
    if env_timeout := os.environ.get("TIPSY_MCP_TURN_TIMEOUT"):
        cfg.turn.timeout_seconds = float(env_timeout)
    if env_directives := os.environ.get("TIPSY_MCP_DIRECTIVES"):
        cfg.directives.enabled = _parse_bool_env(env_directives)

    return cfg
