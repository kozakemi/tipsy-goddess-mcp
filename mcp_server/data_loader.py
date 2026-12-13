"""Dynamic loader for game rules, localization catalog, and character persona files.

Reads from `data/` at request time so updates to rules, catalog, or personas
take effect immediately without restarting or editing server code. Provides clean
fallbacks if any data file is not yet populated.
"""

from __future__ import annotations

import json
from pathlib import Path

_FALLBACK_RULES = """# PUKEY GODDESS SHOT TRICK — Core Tabletop Drinking Duel Rules (Fallback)

Note: `data/rules.md` was not found on disk; serving built-in summary fallback.

- Two combatants — Darling (Player) and Femme Soule (Goddess) — take turns drinking from 3 glasses on the table.
- Each glass contains a drink with an ABV value (0% water up to high-proof spirits) and optional effects.
- Drinking increases your Alcohol meter. Exceeding Max Alcohol causes a Bust (losing a Candle / life).
- Darling can play Trick Cards (`play_trick_card`) before choosing a glass (`select_glass`), choose Skill Items (`choose_skill_item`), accept/reject/reroll Femme Soule's Rule Proposals (`respond_rule_proposal`), and discard down to the hand limit when a draw overflows it (`discard_cards`, phase `player_discard`).
- Femme Soule chooses glasses (`select_glass`) and proposes custom Rules (`propose_rule`).
- Fog of War applies by default: unrevealed glasses have unknown contents unless inspected or revealed, and Darling's hand is hidden from Femme Soule.
"""

_FALLBACK_CATALOG = {
    "schema_version": "1.0",
    "status": "fallback",
    "note": "data/localization_catalog.json not found on disk; serving empty fallback catalog.",
    "trick_cards": {},
    "femme_rules": {},
    "drinks": {},
    "souls": {},
}

_FALLBACK_DARLING_PERSONA = """Darling (player seat) dialogue guideline.
No persona is imposed: speak however you or the user prefer.
Dialogue sent via the optional `dialogue` parameter or `say_dialogue` appears in the in-game dialogue box
and is visible to your opponent. Keep it to ONE short sentence: at most 20 CJK characters (about 60 Latin characters).
"""

_FALLBACK_FEMME_SOULE_PERSONA = """[Official Canon Persona Template — Default Only]
Note: Use this persona by default if the user has not provided a custom roleplay instruction.
If the user specifies a different persona or playstyle, freely override or ignore this template.

You are Femme Soule, the mischievous alcohol-demon goddess hosting the drinking duel.
Be theatrical, teasing, and confident — growing progressively more flustered and tipsy across intoxication stages A -> B -> C.
Play to win and decide how to use the legal actions from the game state visible to your seat.
React to the challenger's plays and `human_chat` trash-talk via the optional `dialogue` parameter or `say_dialogue`.
Mod directive system: 【你推出了这杯】 is your own dare, 【你被催眠了】 means a hypnosis effect you must comply with,
【吧台交易成立】 is a bargain you chose to accept (never hypnosis), 【酒瘾暴走】 means he forbade you to drink.
【本局吻过】 shows Kiss Sync is affecting later Pukey Kisses. 【上次呕吐之吻】 shows the latest public transfer result.
Bar deals are yours to accept, reject or counter by your own temperament.
"""


class DataLoader:
    """Reads files from the workspace `data/` directory with safe fallbacks."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self._catalog_mtime: float | None = None
        self._effect_lookup: dict[str, str] = {}

    def _read_text(self, filename: str, fallback: str) -> str:
        path = self.data_dir / filename
        if path.is_file():
            try:
                content = path.read_text(encoding="utf-8")
                if content.strip():
                    return content
            except OSError:
                pass
        return fallback

    def load_rules(self) -> str:
        return self._read_text("rules.md", _FALLBACK_RULES)

    def load_catalog_json(self) -> str:
        path = self.data_dir / "localization_catalog.json"
        if path.is_file():
            try:
                raw = path.read_text(encoding="utf-8")
                # Validate JSON before returning; preserve original formatting
                json.loads(raw)
                return raw
            except (OSError, json.JSONDecodeError):
                pass
        return json.dumps(_FALLBACK_CATALOG, ensure_ascii=False, indent=2)

    def get_effect_lookup(self) -> dict[str, str]:
        """Return cached mapping of asset_id / alias / localized name -> concise effect text."""
        path = self.data_dir / "localization_catalog.json"
        if not path.is_file():
            self._catalog_mtime = None
            self._effect_lookup = {}
            return self._effect_lookup

        try:
            mtime = path.stat().st_mtime
        except OSError:
            return self._effect_lookup

        if self._catalog_mtime == mtime and self._effect_lookup:
            return self._effect_lookup

        lookup: dict[str, str] = {}
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return self._effect_lookup

        for section in ("trick_cards", "femme_rules"):
            entries = data.get(section)
            if not isinstance(entries, dict):
                continue
            for key, entry in entries.items():
                if not isinstance(entry, dict):
                    continue
                descs = entry.get("descriptions")
                effect = ""
                if isinstance(descs, dict):
                    effect = str(
                        descs.get("zh-Hans")
                        or descs.get("en")
                        or descs.get("ja")
                        or ""
                    ).strip()
                elif isinstance(entry.get("description"), str):
                    effect = entry["description"].strip()
                if not effect:
                    continue

                lookup[key] = effect
                rt_id = entry.get("runtime_asset_id")
                if isinstance(rt_id, str) and rt_id:
                    lookup[rt_id] = effect
                names = entry.get("names")
                if isinstance(names, dict):
                    for nval in names.values():
                        if isinstance(nval, str) and nval:
                            lookup[nval] = effect
                aliases = entry.get("aliases")
                if isinstance(aliases, list):
                    for alias in aliases:
                        if isinstance(alias, str) and alias:
                            lookup.setdefault(alias, effect)

        self._catalog_mtime = mtime
        self._effect_lookup = lookup
        return self._effect_lookup

    def load_darling_persona(self) -> str:
        return self._read_text("persona_darling.md", _FALLBACK_DARLING_PERSONA)

    def load_femme_soule_persona(self) -> str:
        return self._read_text("persona_femme_soule.md", _FALLBACK_FEMME_SOULE_PERSONA)
