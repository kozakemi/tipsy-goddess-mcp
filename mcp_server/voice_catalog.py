"""Official Femme Soule battle voice catalog & priority resolver (data/voice_battle_lines.tsv)."""

from __future__ import annotations

import csv
import random
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

VOICE_ASSET_PREFIX = "/Game/Bacchus/Audio/Voice/"

_PUNCT_STRIP_RE = re.compile(r"[\s。，、！？!?,.;:~〜～…—\-「」『』（）()♡♥♪\"'‘’“”]+")


def _norm_text(text: str) -> str:
    return _PUNCT_STRIP_RE.sub("", text).lower()


def voice_asset_path(voice_id: str) -> str:
    cleaned = voice_id.strip()
    if cleaned.startswith("/"):
        return cleaned
    return f"{VOICE_ASSET_PREFIX}{cleaned}"


@dataclass(frozen=True)
class VoiceLine:
    asset: str
    category: str
    trigger: str
    stage: str  # "A", "B", "C", "any", etc.
    nonverbal: bool
    zh_cn: str
    ja: str
    en: str
    norm_zh: str
    norm_en: str
    norm_ja: str


class VoiceCatalog:
    """Lazy, mtime-cached loader and resolver for `data/voice_battle_lines.tsv`."""

    def __init__(self, data_dir: Path, *, seed: int | None = None) -> None:
        self.data_dir = data_dir
        self._rng = random.Random(seed)
        self._mtime: float | None = None
        self._lines: list[VoiceLine] = []
        self._by_asset: dict[str, VoiceLine] = {}
        self._by_category: dict[str, list[VoiceLine]] = {}
        self._by_trigger: dict[str, list[VoiceLine]] = {}
        self._nonverbals: list[VoiceLine] = []
        # Sorted longest-first for greedy substring matching
        self._matchable_lines: list[tuple[str, VoiceLine]] = []

    def _ensure_loaded(self) -> None:
        path = self.data_dir / "voice_battle_lines.tsv"
        if not path.is_file():
            self._mtime = None
            self._lines = []
            self._by_asset = {}
            self._by_category = {}
            self._by_trigger = {}
            self._nonverbals = []
            self._matchable_lines = []
            return
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return
        if self._mtime == mtime and self._lines:
            return

        lines: list[VoiceLine] = []
        by_asset: dict[str, VoiceLine] = {}
        by_category: dict[str, list[VoiceLine]] = {}
        by_trigger: dict[str, list[VoiceLine]] = {}
        nonverbals: list[VoiceLine] = []
        matchable: list[tuple[str, VoiceLine]] = []

        try:
            with path.open("r", encoding="utf-8-sig", newline="") as fh:
                reader = csv.DictReader(fh, delimiter="\t")
                for row in reader:
                    asset = (row.get("asset") or "").strip()
                    if not asset:
                        continue
                    cat = (row.get("category") or "").strip()
                    trig = (row.get("trigger") or "").strip()
                    stage = (row.get("stage") or "any").strip() or "any"
                    nv = (row.get("nonverbal") or "").strip().lower() in {"yes", "true", "1"}
                    zh = (row.get("zh_cn") or "").strip()
                    ja = (row.get("ja") or "").strip()
                    en = (row.get("en") or "").strip()
                    n_zh = _norm_text(zh)
                    n_en = _norm_text(en)
                    n_ja = _norm_text(ja)
                    vl = VoiceLine(
                        asset=asset,
                        category=cat,
                        trigger=trig,
                        stage=stage,
                        nonverbal=nv,
                        zh_cn=zh,
                        ja=ja,
                        en=en,
                        norm_zh=n_zh,
                        norm_en=n_en,
                        norm_ja=n_ja,
                    )
                    lines.append(vl)
                    by_asset[asset] = vl
                    by_category.setdefault(cat, []).append(vl)
                    if trig:
                        by_trigger.setdefault(trig, []).append(vl)
                    # Native card animations own their reaction audio. A generic address
                    # such as 亲爱的 also appears in the opening lines of Pukey Kiss.
                    if cat == "card_reaction":
                        continue
                    if nv:
                        nonverbals.append(vl)
                    # Register >=3-char normalized zh/ja phrases and >=5-char en phrases for exact substring hit
                    if len(n_zh) >= 3:
                        matchable.append((n_zh, vl))
                    if len(n_ja) >= 3:
                        matchable.append((n_ja, vl))
                    if len(n_en) >= 5:
                        matchable.append((n_en, vl))
        except OSError:
            return

        matchable.sort(key=lambda pair: len(pair[0]), reverse=True)
        self._mtime = mtime
        self._lines = lines
        self._by_asset = by_asset
        self._by_category = by_category
        self._by_trigger = by_trigger
        self._nonverbals = nonverbals
        self._matchable_lines = matchable

    @staticmethod
    def _stage_matches(line: VoiceLine, stage: str) -> bool:
        s = (stage or "A").strip().upper()
        ls = line.stage.strip().upper()
        return ls == s or ls in {"ANY", ""}

    def _pick_stage_preferred(
        self, candidates: list[VoiceLine], stage: str
    ) -> VoiceLine | None:
        if not candidates:
            return None
        s = (stage or "A").strip().upper()
        exact = [c for c in candidates if c.stage.strip().upper() == s]
        if exact:
            return self._rng.choice(exact)
        any_stage = [c for c in candidates if c.stage.strip().upper() in {"ANY", ""}]
        if any_stage:
            return self._rng.choice(any_stage)
        return self._rng.choice(candidates)

    def list_voice_options(
        self,
        *,
        stage: str = "A",
        context: str = "select_glass",
        rule_id: str | None = None,
        limit: int = 8,
    ) -> list[dict[str, str]]:
        """Return a concise stage/context-filtered voice shortlist for Goddess legal_actions."""
        self._ensure_loaded()
        if not self._lines:
            return []

        picked: list[VoiceLine] = []
        seen: set[str] = set()

        def _add(items: list[VoiceLine], cap: int) -> None:
            for item in items:
                if len(picked) >= limit or cap <= 0:
                    break
                if item.asset in seen:
                    continue
                seen.add(item.asset)
                picked.append(item)
                cap -= 1

        # 1. Context-specific lines matching current intoxication stage
        if context == "propose_rule":
            if rule_id:
                _add(self._by_trigger.get(f"propose_rule:{rule_id}", []), 2)
            rule_lines = [
                v
                for v in self._by_category.get("rule_announce", [])
                if self._stage_matches(v, stage)
            ]
            _add(rule_lines, 4)
        elif context == "shuffle":
            present = [
                v
                for v in self._by_category.get("deal_present", [])
                if self._stage_matches(v, stage)
            ]
            taunt = [
                v
                for v in self._by_category.get("taunt_trick", [])
                if self._stage_matches(v, stage)
            ]
            _add(present, 3)
            _add(taunt, 2)
        else:
            toast = [
                v
                for v in self._by_category.get("toast", [])
                if self._stage_matches(v, stage)
            ]
            present = [
                v
                for v in self._by_category.get("deal_present", [])
                if self._stage_matches(v, stage)
            ]
            _add(toast, 3)
            _add(present, 2)

        # 2. Fill remaining slots with stage-matched nonverbals (laughs/reactions)
        nv_stage = [v for v in self._nonverbals if self._stage_matches(v, stage)]
        _add(nv_stage, limit - len(picked))
        if len(picked) < limit:
            _add(self._nonverbals, limit - len(picked))

        return [
            {"id": v.asset, "text": v.zh_cn or v.en or v.ja}
            for v in picked[:limit]
        ]

    def resolve_voice(
        self,
        *,
        enabled: bool,
        voice_id: str | None = None,
        dialogue: str | None = None,
        stage: str = "A",
        action: str | None = None,
        rule_id: str | None = None,
        event_category: str | None = None,
    ) -> dict[str, str] | None:
        """Resolve `/Game/Bacchus/Audio/Voice/<asset>` by strict 4-tier priority:
        1. Explicit `voice_id`
        2. Exact official line substring match in `dialogue`
        3. Event-specific (`rule_announce`, `deal_present` for peek, `goddess_bust`, `draw`, etc.)
        4. Stage-matched nonverbal fallback (when `dialogue` is non-empty)
        """
        if not enabled:
            return None

        self._ensure_loaded()

        # Priority 1: Explicit voice_id
        if voice_id and voice_id.strip():
            vid = voice_id.strip()
            if vid in self._by_asset:
                return {
                    "voice_id": vid,
                    "voice_asset_path": voice_asset_path(vid),
                    "source": "explicit",
                }
            # Allow explicit asset name even if TSV wasn't present on disk
            return {
                "voice_id": vid,
                "voice_asset_path": voice_asset_path(vid),
                "source": "explicit",
            }

        # Priority 2: Exact official line substring match in dialogue
        if dialogue and dialogue.strip() and self._matchable_lines:
            norm_dlg = _norm_text(dialogue)
            if norm_dlg:
                best_len = 0
                best_matches: list[VoiceLine] = []
                for needle, vl in self._matchable_lines:
                    if len(needle) < best_len:
                        break
                    if needle in norm_dlg:
                        if len(needle) > best_len:
                            best_len = len(needle)
                            best_matches = [vl]
                        else:
                            best_matches.append(vl)
                if best_matches:
                    chosen = self._pick_stage_preferred(best_matches, stage)
                    if chosen is not None:
                        return {
                            "voice_id": chosen.asset,
                            "voice_asset_path": voice_asset_path(chosen.asset),
                            "source": "dialogue_match",
                        }

        # Priority 3: Event-specific voice
        if action == "propose_rule":
            if rule_id:
                trig_matches = self._by_trigger.get(f"propose_rule:{rule_id}", [])
                chosen = self._pick_stage_preferred(trig_matches, stage)
                if chosen is not None:
                    return {
                        "voice_id": chosen.asset,
                        "voice_asset_path": voice_asset_path(chosen.asset),
                        "source": "event",
                    }
            chosen = self._pick_stage_preferred(
                self._by_category.get("rule_announce", []), stage
            )
            if chosen is not None:
                return {
                    "voice_id": chosen.asset,
                    "voice_asset_path": voice_asset_path(chosen.asset),
                    "source": "event",
                }

        if action == "peek":
            # Prefer iconic peek/deal_present line matching stage
            present = self._by_category.get("deal_present", [])
            chosen = self._pick_stage_preferred(present, stage)
            if chosen is not None:
                return {
                    "voice_id": chosen.asset,
                    "voice_asset_path": voice_asset_path(chosen.asset),
                    "source": "event",
                }

        if event_category:
            cat_matches = self._by_category.get(event_category, [])
            chosen = self._pick_stage_preferred(cat_matches, stage)
            if chosen is not None:
                return {
                    "voice_id": chosen.asset,
                    "voice_asset_path": voice_asset_path(chosen.asset),
                    "source": "event",
                }

        # Priority 4: Stage-matched nonverbal fallback (only when speaking dialogue)
        if dialogue and dialogue.strip() and self._nonverbals:
            # Exclude bust/puke nonverbals unless explicitly busting
            safe_nv = [
                v
                for v in self._nonverbals
                if v.category not in {"goddess_bust", "draw"}
            ] or self._nonverbals
            chosen = self._pick_stage_preferred(safe_nv, stage)
            if chosen is not None:
                return {
                    "voice_id": chosen.asset,
                    "voice_asset_path": voice_asset_path(chosen.asset),
                    "source": "nonverbal_fallback",
                }

        return None
