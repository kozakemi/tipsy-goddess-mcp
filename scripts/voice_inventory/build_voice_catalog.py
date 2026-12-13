"""Build data/voice_battle_lines.tsv: Femme Soule battle voice clips with text + trigger mapping.

Usage:
    python scripts/voice_inventory/build_voice_catalog.py ^
        "<GameRoot>/PUKEY_GODDESS_SHOT_TRICK/Content/Paks/PUKEY_GODDESS_SHOT_TRICK-Windows.utoc"

Reads the unencrypted IoStore directory index (no game launch needed), keeps
Content/Bacchus/Audio/Voice/BATTLE_* assets, joins their text from a locally
dumped docs/reflection/runtime_localization_dump.json (table "Battle"), and
tags each clip with a category, the game event that triggers it, and the
intoxication stage.
"""
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
from utoc_list import list_paths  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]

FEMME_RULES = {
    "DOUBLE": "DA_FamSkillItem_0001", "TRIPLE": "DA_FamSkillItem_0002",
    "CHASER": "DA_FamSkillItem_0003", "SPIRYTUS": "DA_FamSkillItem_0004",
    "ASTARQUIL": "DA_FamSkillItem_0006", "CHAOS": "DA_FamSkillItem_0007",
    "SUDDENDEATH": "DA_FamSkillItem_0008", "FOG": "DA_FamSkillItem_0009",
    "ARMAGEDDON": "DA_FamSkillItem_0011", "LIMIT": "DA_FamSkillItem_0012",
    "DECREE": "DA_FamSkillItem_0013", "LAST": "DA_FamSkillItem_0014",
    "HANGOVER": "DA_FamSkillItem_0015", "BLESS": "DA_FamSkillItem_0017",
    "NG": "DA_FamSkillItem_0018", "TAX": "DA_FamSkillItem_0019",
}
PLAYER_CARDS = {
    "CHECK": "DA_SkillItemV2_0001", "TWOHAND": "DA_SkillItemV2_0002",
    "COOLDOWN": "DA_SkillItemV2_0003", "DEMONBLESSING": "DA_SkillItemV2_0004",
    "MADNESSBELL": "DA_SkillItemV2_0005", "BREAKTHROUGH": "DA_SkillItemV2_0006",
    "DOPING": "DA_SkillItemV2_0007", "HEAVENHELL": "DA_SkillItemV2_0008",
    "PUKEYKISS": "DA_SkillItemV2_0009", "RESETSHOT": "DA_SkillItemV2_0010",
}
STAGE = {"000": "A", "010": "A", "020": "B", "030": "B", "040": "C", "999": "special"}
# Clips whose text is only a vocalization (laugh, hum, retch...) — reusable under any AI line.
NONVERBAL = re.compile(r"^[\s…—〜～！!？?。，、嘻哈啊嗯唔呕哕呃噗呜耶嗨哟锵喝欸诶咦]+$")


def classify(asset):
    m = re.match(r"BATTLE_([A-Z_-]+?)(?:_PHASE(\d{3}))?_(\d{3}_?)$", asset)
    kind, phase = (m.group(1), m.group(2)) if m else (asset, None)
    stage = STAGE.get(phase or "", "any")
    if kind.startswith("F-TRICK_"):
        code = kind[len("F-TRICK_"):]
        return "rule_announce", f"propose_rule:{FEMME_RULES.get(code, code)}", stage
    if kind.startswith("TRICK_"):
        code = kind[len("TRICK_"):]
        return "card_reaction", f"player_trick:{PLAYER_CARDS.get(code, code)}", stage
    table = {
        "BOTTLE": ("deal_present", "drinks_poured"),
        "B-CHOICE": ("deal_prompt", "deal_preview"),
        "B-CONFIRM": ("deal_accept", "deal_accept"),
        "B-CANCEL": ("deal_reroll", "deal_change"),
        "CHEERS": ("toast", "cheers"),
        "D-HIGH": ("drink_strong", "goddess_drank_high_abv"),
        "D-LOW": ("drink_weak", "goddess_drank_low_abv"),
        "D-TRICK": ("taunt_trick", "player_turn_with_cards"),
        "WIN": ("goddess_bust", "bartender_busted"),
        "DRAW": ("draw", "both_busted"),
    }
    cat, trig = table.get(kind, ("other", kind.lower()))
    return cat, trig, stage


def main(utoc):
    loc = json.loads((ROOT / "docs/reflection/runtime_localization_dump.json").read_text(encoding="utf-8"))
    battle = loc["localize_tables"]["Battle"]
    assets = sorted({
        re.sub(r"\.[a-z]+$", "", p.rsplit("/", 1)[1])
        for p in list_paths(utoc)
        if "/Audio/Voice/BATTLE_" in p
    })
    out = ROOT / "data/voice_battle_lines.tsv"
    with out.open("w", encoding="utf-8", newline="\n") as f:
        f.write("asset\tcategory\ttrigger\tstage\tnonverbal\tzh_cn\tja\ten\n")
        for a in assets:
            t = battle.get(a) or battle.get(a.rstrip("_")) or {}
            zh = re.sub(r"\s+", " ", t.get("zh_cn", "")).strip()
            cat, trig, stage = classify(a)
            nv = "yes" if zh and NONVERBAL.match(zh) else ""
            row = [a, cat, trig, stage, nv, zh,
                   re.sub(r"\s+", " ", t.get("ja", "")).strip(),
                   re.sub(r"\s+", " ", t.get("en", "")).strip()]
            f.write("\t".join(row) + "\n")
    print(f"wrote {out} ({len(assets)} clips)")


if __name__ == "__main__":
    main(sys.argv[1])
