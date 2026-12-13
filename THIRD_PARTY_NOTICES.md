# Third-Party Notices & IP Disclaimer

## 1. Original Game Intellectual Property

*PUKEY GODDESS SHOT TRICK* (in-game title: *Drunken Goddess Reflux*, Steam AppID
`4150720`) and all associated characters, names, dialogue, voices, original
artwork, Digital Artbook materials, sound effects, UI designs, and trademarks
are the exclusive property of their respective copyright holders (Alliance Arts
and the game's original creators).

This project is an independent, non-commercial, fan-made modification and is
**not** affiliated with, endorsed by, or sponsored by the original developers or
publishers.

- **No Game Distribution**: This repository does not contain the game binary,
  `.pak`/`.ucas`/`.utoc` archives, raw UE4SS SDK C++ header dumps, or standalone
  game audio files. You must own a legitimate copy of the game to use this Mod.
- **Derivative Fan-Mod Assets**: The runtime cutscenes and UI images in
  `ue4ss_mod/TipsyGoddessMCP/assets/` (such as the Hypnosis, Kiss, and Pukey
  Counter sequences and custom settings overlay) and the text/voice path indexes
  in `data/` (`localization_catalog.json`, `voice_battle_lines.tsv`) are
  provided strictly for non-commercial modding interoperability. All rights in
  the underlying game characters, voices, sprites, and text remain with the
  original copyright holders.
- **Takedown**: If you are a copyright holder and wish to request removal or
  modification of any asset or metadata in this repository, please open an issue
  or contact the repository maintainer and it will be addressed promptly.

## 2. Third-Party Software & Libraries

This project interacts with or depends on third-party open-source software, each
governed by its own respective license:

- **RE-UE4SS** (`UE4SS-RE/RE-UE4SS`): External Unreal Engine scripting loader,
  downloaded separately by the user via `scripts/ue4ss_setup/install_ue4ss.ps1`
  (not bundled in this repository).
- **Python Dependencies** (see `pyproject.toml` and `uv.lock`): `mcp`,
  `pydantic`, `starlette`, `uvicorn`, and dev dependencies `httpx`, `lupa`,
  `pytest`, `pytest-asyncio`.
- **Optional External Tools**: `OBS Studio` (for `scripts/recording/obs_recorder.py`)
  and `FFmpeg` (for `scripts/recording/make_ai_log.py`).

## 3. User Risk & Save-File Notice

Modifying a game's runtime memory via UE4SS carries inherent risks, including
unexpected crashes or save-data inconsistency. Although the Mod includes a save
guard for Pure Battle mode, the author assumes **zero responsibility or
liability** for any save-file damage, game instability, or other losses. Please
back up `%USERPROFILE%\AppData\LocalLow\AllianceArts\PUKEY_GODDESS_SHOT_TRICK\`
manually before use.
