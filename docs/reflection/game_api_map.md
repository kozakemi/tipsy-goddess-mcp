# *PUKEY GODDESS SHOT TRICK* — UE 5.8 Reflection & Game API Map

> **Target Build**: Unreal Engine `5.8` (`++UE5+Release-5.8-CL-58902052`, Shipping, `Stats: Off`, Steam AppID `4150720`)  
> **Core Module**: `/Script/Bacchus` (GAS + MVVM + UINavigation + ChobiScript + LocalizeSystem)  
> **RE-UE4SS Build Verified**: `v4.0.0-37-ge88ee20e` (`Murmur64` hash table, self-test passed 5,236 classes in 0.054 ms, zero crashes)  
> **Reference Headers**: Curated C++ & Blueprint SDK headers (`docs/reflection/headers/*.hpp`) are **omitted** from this open-source repository. Generate them locally from your own Steam copy via RE-UE4SS (`Ctrl+H` / `GenerateSDK()` or `BacchusProbe`).  
> **Runtime Localization Dump**: Raw full runtime dump (`docs/reflection/runtime_localization_dump.json`) is **omitted** from this open-source repository; generate it locally via `BacchusProbe` if needed.

---

## Verification Status Summary

| Category | Status | Source |
| :--- | :--- | :--- |
| Core C++ `/Script/Bacchus` classes, offsets, properties, UFunctions, delegates, enums | **Verified Live** | UE 5.8 `GenerateSDK()` dump (`Bacchus.hpp`, `Bacchus_enums.hpp`, generated locally) |
| Core Blueprints (`BP_GameMode_MainGame`, `BP_MainGameDirector`, `BP_Glass`, `BP_Drink`, `BP_Board`, `BP_BT0000`, `BP_Drinker_Player`, `BP_LPCandle`, `BP_PlayerController_MainGame`) | **Verified Live** | UE 5.8 `GenerateSDK()` dump (local `CXXHeaderDump`) |
| All 6 Gameplay State / AI Blueprints (`GA_MainGameState_SelectGlassPlayer`, `SelectTrickCard`, `ChoiseSkillItem`, `SuggestChangeRules`, `SelectGlassBartender`, `GA_Fam_SelectGlass`) + `GA_MainGameState_DrawCard` + `WB_MainGame_*` | **Verified Live** | Live `BacchusProbe` `probe_all` + `GenerateSDK()` + 25/25 `RegisterHook` calls verified `ok=true` |
| `UBCS_DialogueSubsystem` + `UWB_MainGame_DialogueText_C` live text injection | **Verified Live** | Live game-thread test (`Goal String` updated, `IsShow=true`) |
| `UEditableTextBox` runtime UMG widget + `UBCS_InputLockSubsystem` focus isolation + UTF-8 CJK text | **Verified Live** | Live game-thread test (`AddToViewport(999)`, `HasKeyboardFocus()=true`, `IsInputLocked()` `false→true→false`) |
| Runtime localization tables (`DA_LocalizeTextData_*`) & DataAssets (`DA_Drink_*`, `DA_SkillItemV2_*`, `DA_FamSkillItem_*`, `DA_Soul_*`) | **Verified Live** | Local `BacchusProbe` extraction (15 languages, `ja=1`, `en=2`, `zh-hans=3`) |

---

## 1. Core Match State Reflection Signatures

Nearly all runtime match state is owned by three C++ subsystems (`UBCS_MainGameSubsystem`, `UBCS_PlayerProgressSubsystem`, `UBCS_SoulSubsystem`) and the table actors (`ABCS_GlassPlacementHandler`, `ABCS_Glass`, `ABCS_Drinker`).

### 1.1 Entry Points & Top-Level Actors

| Class / Asset | C++ Parent | Exact Path / Lookup | Key Reflected Members |
| :--- | :--- | :--- | :--- |
| `ABP_GameMode_MainGame_C` | `ABCS_GameModeBase` (`AGameModeBase`) | `/Game/Bacchus/Gameplay/System/BP_GameMode_MainGame.BP_GameMode_MainGame_C` | Marker GameMode for MainGame map (`DefaultSceneRoot` +0x0340). Use `FindFirstOf("BP_GameMode_MainGame_C")` to detect MainGame level. |
| `ABP_MainGameDirector_C` | `ABCS_MainGameDirector` (`APawn`) | `/Game/Bacchus/Gameplay/MainGame/BP_MainGameDirector.BP_MainGameDirector_C` | `AbilitySystem` (`UBCS_AbilitySystemComponent*`, +0x0330), `AbilitySet` (`UBCS_AbilitySet*`, +0x0338), `HandCardsWidget` (`UBCS_HandCardsWidget*`, +0x0340), `GetCameraMode()`, `OnEndMainGame()`. |
| `UBCS_MainGameSubsystem` | `UBCS_GamePhaseSubsystem` (`UWorldSubsystem`) | `FindFirstOf("BCS_MainGameSubsystem")` | **Primary runtime state hub** (Size `0x6C8`):<br>• `bIsGamePhase` (`bool`, +0x0058 on base) / `IsInGamePhase()`<br>• `MainGameDirector` (`ABCS_MainGameDirector*`, +0x00A8)<br>• `Player` (`ABCS_Drinker_Player*`, +0x00B0)<br>• `Bartender` (`ABCS_Drinker_Bartender*`, +0x00B8)<br>• `CurrentPhase` (`int32`, +0x00C0)<br>• `CurrentTurn` (`int32`, +0x037C), `OnChangedCurrentTurn` (+0x0380)<br>• `GetCurrentRoundNumber()`, `GetCurrentGameLevelData()`<br>• `DrinkDeck` (`TArray<UBCS_DrinkDataAsset*>`, +0x00C8)<br>• `DrinkPlacementHandler` (+0x01E0), `GlassPlacementHandler` (+0x01E8), `SkillItemPlacementHandler` (+0x0230)<br>• `Board` (`ABCS_Board*`, +0x02A8)<br>• `MainGameRule` (`UBCS_MainGameRuleDataAsset*`, +0x02D0)<br>• `bIsReverseGlassSelect` (`bool`, +0x02C9), `bIsEventScene` (`bool`, +0x0458)<br>• `GetAbilitySystemComponent()` |
| `UBCS_PlayerProgressSubsystem` | `UGameInstanceSubsystem` | `FindFirstOf("BCS_PlayerProgressSubsystem")` | Persistent run & round progression (Size `0x510`):<br>• `CurrentGameLevel` (`int32`, +0x019C), `CurrentRound` (`int32`, +0x026C)<br>• `CurrentCoins` (`int32`, +0x0238) / `GetCoin()`<br>• `CurrentAlcoholMax` (`int32`, +0x023C) / `GetAlcoholMax()`<br>• `CurrentLP` (`int32`, +0x0244) / `GetLP()` (**candles / lives**)<br>• `CurrentMaxLP` (`int32`, +0x0248) / `GetMaxLP()`<br>• `CurrentSkillItems` (`TArray<UBCS_SkillItemDataAsset*>`, +0x0300) / `GetCurrentSkillItems()`<br>• `UnlockedDrinks` (`TArray<UBCS_DrinkDataAsset*>`, +0x02E0)<br>• `GetSkillRank(int32 SkillItemID)` / `GetSkillRankByAsset(UBCS_SkillItemDataAsset*)` |
| `ABP_LPCandle_C` | `AStaticMeshActor` | `/Game/Bacchus/Gameplay/Prop/Candle/BP_LPCandle.BP_LPCandle_C` | Visual candle prop (`LPLine` `int32` +0x02D0). Authoritative candle count is `UBCS_PlayerProgressSubsystem.CurrentLP` / `CurrentMaxLP`. |

### 1.2 Drinkers (Player & Femme Soule Alcohol / Status)

Both `UBCS_MainGameSubsystem.Player` (`ABP_Drinker_Player_C : ABCS_Drinker_Player : ABCS_Drinker`) and `UBCS_MainGameSubsystem.Bartender` (`ABP_BT0000_C : ABCS_Drinker_Bartender : ABCS_Drinker`) expose:

- `ABCS_Drinker`:
  - `AbilitySystem` (`UBCS_AbilitySystemComponent*`, +0x0338)
  - `DrinkerStatus` (`UBCS_DrinkerStatusComponent*`, +0x0340)
  - `DrinkerSkill` (`UBCS_DrinkerSkillComponent*`, +0x0348)
- `UBCS_DrinkerStatusComponent` (Size `0x1D8`):
  - `bBusted` (`bool`, +0x0120) / `IsBusted()`
  - `AlcoholCurrent` (`int32`, +0x0124)
  - `AlcoholPrevious` (`int32`, +0x0128)
  - `AlcoholMax` (`int32`, +0x012C)
  - `AlcoholCurrentPercent` (`float`, +0x0130) / `GetAlcoholPercent()`
  - `TotalTP` (`int32`, +0x0198)
  - `TotalAlcoholConsumed` (`int32`, +0x019C)
  - `AlcoholState` (`EBCS_DrinkerAlcoholState`, +0x01A0): `0 = Small`, `1 = Middle`, `2 = Large`
  - `LastDrinkAlcoholPower` (`EBCS_DrinkerLastDrinkAlcoholPower`, +0x01A1): `0 = Weak`, `1 = Strong`
  - `DrinkResultEffects` (`TArray<UBCS_DrinkResultEffect*>`, +0x01A8) — active alcohol modifiers (e.g. add/delta/invert/overkill-only)
  - Delegates: `OnBusted` (+0x00C0), `OnUpdatedAlcohol` (+0x00D0), `OnUpdatedAlcoholMax` (+0x00E0), `OnDrinked` (+0x0100), `OnUpdatedAlcoholByDrink` (+0x0110)

### 1.3 Glasses, Drinks & **Fog of War Visibility Flags**

- **`ABCS_GlassPlacementHandler`** (`UBCS_MainGameSubsystem.GlassPlacementHandler`, +0x01E8):
  - `GlassesOnBoard` (`TArray<ABCS_Glass*>`, +0x0310)
  - `GetDisplayIndex(const ABCS_Glass* Glass)` -> canonical left-to-right board index
  - `GetGlassLeft()`, `GetGlassCenter()`, `GetGlassRight()`
  - `OnGlassAddedToBoard` delegate (+0x02A8): `(ABCS_Glass* Glass, UObject* Placer)`
- **`ABP_Glass_C : ABCS_Glass`** (`/Game/Bacchus/Gameplay/Prop/Glass/BP_Glass.BP_Glass_C`):
  - `DrinkData` (`UBCS_DrinkDataAsset*`, +0x02E0)
  - `EffectToDrink` (`FBCS_GlassEffectToDrink { float Multiplier; }`, +0x02E8)
  - `GlassLabel` (`FText`, +0x02B8)
  - **`bIsOpenedToPlayer`** (`bool`, +0x02ED) — whether glass face/ABV is visually flipped open to Player
  - **`bIsKnownToPlayer`** (`bool`, +0x02EE) — **authoritative Fog of War flag for `/mcp/player`**
  - **`bIsKnownToBartender`** (`bool`, +0x02EF) — **authoritative Fog of War flag for `/mcp/goddess`**
  - `IsLieToPlayerWhenUnknown` (`bool`, +0x03D0 on `ABP_Glass_C`) — special trick/illusion flag when unknown to Player
  - `SelectedBy` (`ABCS_Drinker*`, +0x02F0) — non-null once claimed/selected (`IsSelectedByDrinker()`)
  - `PlacedBy` (`UObject*`, +0x02F8) — who placed the glass (`Player` or `Bartender`)
  - `OnSelected` delegate (+0x0300): `(ABCS_Glass* Glass)`
  - `bSelectableByScript` (`bool`, +0x02B0), `ABP_Glass_C::CanSelect()`, `ABP_Glass_C.IsSelected` (`bool`, +0x0435), `ABP_Glass_C.WaitSelectForSkill` (`bool`, +0x0436)
- **`ABP_Drink_C : ABCS_Drink`** (`/Game/Bacchus/Gameplay/MainGame/Drink/BP_Drink.BP_Drink_C`):
  - `DrinkData` (`UBCS_DrinkDataAsset*`, +0x02B0)
- **`UBCS_DrinkDataAsset`** (`/Game/Bacchus/Gameplay/MainGame/Drink/DA_Drink_0010` .. `DA_Drink_0120`, 12 assets):
  - `DrinkID` (`int32`, +0x0034), `DrinkName` (`FText`, +0x0038), `Description` (`FText`, +0x0070)
  - `bIsSpecial` (`bool`, +0x0048)
  - `Alcohol` (`int32`, +0x004C), `FinalAlcohol` (`int32`, +0x0050), `ResultAlcohol` (`int32`, +0x0058), `DefaultAlcohol` (`int32`, +0x00B0)
  - `TP` (`int32`, +0x005C), `AppliedBlessingCount` (`int32`, +0x00AC), `GetBlessingMultiplier()`
  - `Effects` (`TArray<UBCS_DrinkEffect*>`, +0x0080)

> **Fog of War Mapping to `docs/protocol.md`**:
> - `known_by_player = glass.bIsKnownToPlayer or glass.bIsOpenedToPlayer`
> - `known_by_goddess = glass.bIsKnownToBartender`
> - When `control.debug.omniscient == false`, Lua SHOULD still populate `known_by_player` / `known_by_goddess` faithfully and omit hidden fields if desired; Python MCP Server additionally enforces strict perspective stripping.

### 1.4 Hand Trick Cards (`DA_SkillItemV2_*`), Active Femme Rules (`DA_FamSkillItem_*`), and Souls (`DA_Soul_*`)

- **Hand Trick Cards (`UBCS_SkillItemDataAsset`)** — 21 assets under `/Game/Bacchus/Gameplay/MainGame/SkillItem/DA_SkillItemV2_*` (0001..0010, 0101..0104, 0201..0204) & `DA_SkillItem_0006..0008`:
  - Read current hand array from `UBCS_PlayerProgressSubsystem.CurrentSkillItems` (+0x0300) or `ABCS_SkillItemPlacementHandler:GetPlacementSkillItems()`.
  - Properties on `UBCS_SkillItemDataAsset`:
    - `SkillItemID` (`int32`, +0x0034), `ItemName` (`FText`, +0x0038), `bIsSpecial` (`bool`, +0x0031)
    - `RequiredAlcohol` (`int32`, +0x0084), `bRequiredAlcoholIsPercentage` (`bool`, +0x0088)
    - `bCanSelect` (`bool`, +0x00A1), `bRequiresUnopenedGlass` (`bool`, +0x00A2)
    - `bIsSealed` (`bool`, +0x0130), `bIsFaceDown` (`bool`, +0x0131)
    - `SkillDataMap` (`TMap<EBCS_SkillType, FBCS_SkillData>`, +0x00A8) — avoid direct Lua `TMap` iteration; use `UBCS_SkillDataFunctionLibrary` instead!
  - Playability check (C++ authoritative):
    - `UBCS_MainGameSubsystem:CanUseTrick(SkillItem, OutReason)` -> `EBCS_TrickUseDenyReason` (`0=None`, `1=InvalidItem`, `2=NotSelectable`, `3=RequiredAlcohol`, `4=FamRestriction`, `5=TrickTypeLocked`, `6=CoinShortage`, `7=Sealed`, `8=NoTargetGlass`).
    - `UBCS_SkillDataFunctionLibrary:GetEffectiveTrickRank(WorldCtx, SkillItem)` and `GetEffectiveTrickRequiredAlcohol(WorldCtx, SkillItem)`.
    - `UBCS_MainGameSubsystem:GetTrickUseCoinCost()` for current coin tax (e.g. under *Trick Tax* Femme rule).
  - Placed card actors (`ABCS_SkillItem`): `SkillItemData` (+0x02B0), `CanUseTrick(OutReason)`, `IsSealed()`, `IsFaceDown()`.

- **Active Femme Rules (`UBCS_FamSkillItemDataAsset : UBCS_SkillItemDataAsset`)** — 19 rules (`DA_FamSkillItem_0001`..`0019`) + `DA_FamSkillItem_Deck` under `/Game/Bacchus/Gameplay/MainGame/SkillItem/FamSkill/`:
  - Active rules on `UBCS_MainGameSubsystem`:
    - `CurrentFamSkill` (`UBCS_FamSkillItemDataAsset*`, +0x02B0)
    - `CurrentFamSkills` (`TArray<UBCS_FamSkillItemDataAsset*>`, +0x02B8) / `GetCurrentFamSkills()`
    - `FamRuleGauge` (`int32`, +0x0630), `GetFamRuleGaugeMax()`, `IsFamRuleGaugeFull()`
    - `LastSuggestedFamSkill` (+0x0680), `LastSuggestedFamSkillPartner` (+0x0688)
    - `PendingNextFamSkill` (+0x0698), `PendingNextFamSkillPartner` (+0x06A0)
    - `GetFamRuleChangeCost()`, `GetFreeChangeCountPerTurn()`
  - Full candidate rule pool: `UBCS_MainGameSubsystem.MainGameRule.FamSkillItemDataAssets` (`TArray<TSoftObjectPtr<UBCS_FamSkillItemDataAsset>>`, +0x01A0), filterable via `UBCS_FamSkillItemDataAsset:IsAppearConditionMet(UnlockedDrinks)` and `RequiredFamAlcoholPercent` (+0x0150).

- **Souls (`UBCS_SoulDataAsset`)** — 54 assets under `/Game/Bacchus/Gameplay/MainGame/Soul/DA_Soul_*`:
  - Read via `UBCS_SoulSubsystem` (`UGameInstanceSubsystem`, `FindFirstOf("BCS_SoulSubsystem")`):
    - Avoid iterating `AcquiredSoulCounts` (`TMap<FName, int32>`, +0x0078) directly in Lua.
    - Safe C++ getters: `GetAllSouls()` -> iterate `TArray<UBCS_SoulDataAsset*>`, then call `IsSoulAcquired(Soul.SoulID)` / `GetSoulAcquiredCount(Soul.SoulID)`!
    - Also `GetRecentAcquiredSouls()`, `GetPassiveAlcoholMaxBonus()`, `GetRoundAlcoholMaxBonus()`, `GetHandLimitBonus()`, `GetFreeChangeCount()`.
  - Fields on `UBCS_SoulDataAsset`: `SoulID` (`FName`, +0x0034), `Category` (`EBCS_SoulCategory`, +0x003C), `SoulName` (`FText`, +0x0040), `DescriptionMain` (`FText`, +0x0050), `DescriptionSub` (`FText`, +0x0060).

---

## 2. Gameplay State Machine & Player Action Hooks / Invocation

All MainGame turns are orchestrated as `UBCS_MainGameStateAbility` (`: UBCS_GameplayAbility : UGameplayAbility`) instances activated on `ABCS_MainGameDirector.AbilitySystem` (`UBCS_AbilitySystemComponent`).

### 2.1 State Ability Asset Paths & Live-Verified Blueprint Signatures

Base path: `/Game/Bacchus/Gameplay/MainGame/State/` (all 6 critical abilities verified `InstancingPolicy = 1` [`InstancedPerActor`] and 25/25 `RegisterHook` calls verified `ok=true` live on UE 5.8):

| Phase / Decision Point | Ability Blueprint Class Path (`.hpp` in `headers/`) | CDO `NextStateAbilityClass` | Verified Blueprint Properties & Functions |
| :--- | :--- | :--- | :--- |
| Player Select Glass | `.../GA_MainGameState_SelectGlassPlayer.GA_MainGameState_SelectGlassPlayer_C` | `<none>` (dynamic) | Props: `Fam Wait Ability` (+0x04D0), `Wait Random Talk` (+0x04D8).<br>Funcs: `K2_ActivateAbility()`, `K2_OnEndAbility(bWasCancelled)`, **`OnGlassSelected(ABCS_Glass* Glass)`**, `Watch Input()`. |
| Player Select Trick Card | `.../GA_MainGameState_SelectTrickCard.GA_MainGameState_SelectTrickCard_C` | `GA_MainGameState_SelectGlassPlayer_C` | Props: **`WB Cards`** (`UWB_MainGame_BeforeStart_V2_C*`, +0x04E8), `Forve Move To Select Glass` (+0x04F8), `bTrickTaxCoinShown` (+0x04F9).<br>Funcs: `K2_ActivateAbility()`, `K2_OnEndAbility(bWasCancelled)`, **`OnSelected_Card(UBCS_SkillItemDataAsset* SkillItemData)`**, **`Run Skill Item V2(UBCS_SkillItemDataAsset*)`**, **`On Battle Start()`** (skips tricks → SelectGlass!), `OnTrickUseCanceled()`, `OnTrickTaxPaid(int32 Coin)`, `IsCanRunSkill?(bool& Can)`. |
| Player Choose Skill Item (Level-Up) | `.../GA_MainGameState_ChoiseSkillItem.GA_MainGameState_ChoiseSkillItem_C` | `GA_MainGameState_SuggestChangeRules_C` | Props: `Skill Card Handler` (+0x04D0), `All Skill Items` (`TArray<ABP_SkillItem_C*>`, +0x04D8), `WB Select Skill` (`UWB_MainGame_SelectSkillCard_C*`, +0x04E8), `NotReadySkillItems` (+0x04F0), **`SkillItem Optionss`** (`TArray<ABP_SkillItem_C*>`, +0x0500 — note double `ss`!).<br>Funcs: `K2_ActivateAbility()`, `K2_OnEndAbility(bWasCancelled)`, `Start Select Card()`, `Setup Skill Item Options()`, `Wait Hover()`, `Wait Select()`. |
| Player Draw Card | `.../GA_MainGameState_DrawCard.GA_MainGameState_DrawCard_C` | (see header) | Props: `WB Cards` (`UWB_MainGame_BeforeStart_V2_C*`, +0x04D0), **`WB DrawCard`** (`UWB_MainGame_DrawCard_C*`, +0x04D8), **`Skill Item Datas`** (`TArray<UBCS_SkillItemDataAsset*>`, +0x04E0).<br>Funcs: `On Drawed(UBCS_SkillItemDataAsset* Skill Item Data)`, `UI Fade Out()`, `Finish()`. |
| Rule Proposal & Player Response | `.../GA_MainGameState_SuggestChangeRules.GA_MainGameState_SuggestChangeRules_C` | `GA_MainGameState_PlayDrinkToBoard_C` | Props: **`Fam Skill Data`** (`UBCS_FamSkillItemDataAsset*`, +0x04D0), **`WB_Choise`** (`UWB_Choise_C*`, +0x04D8), **`WB_Skill`** (`UWB_MainGame_SuggestFamRule_C*`, +0x04E0), `SuggestRuleChallenge` (+0x04E8), `ForceSuggest` (+0x04F4).<br>Funcs: `K2_ActivateAbility()`, `K2_OnEndAbility(bWasCancelled)`, **`Suggest Rule()`**, **`Accept()`**, **`Change()`**, `On Pressed Right Fast()`, `On Accept Slow()`. |
| Goddess Select Glass (State) | `.../GA_MainGameState_SelectGlassBartender.GA_MainGameState_SelectGlassBartender_C` | `<none>` (dynamic) | Props: **`Glasses On Board`** (`TArray<ABCS_Glass*>`, +0x04D0).<br>Funcs: `K2_ActivateAbility()`, **`Random Choice (ABCS_Glass*& Output)`** (note trailing space in function name!). Waits for `GA_Fam_SelectGlass_C` end via `OnEnded_9ECE342D...`. |
| Goddess Select Glass (Actor Ability) | `/Game/Bacchus/Gameplay/Character/Fam/Ability/GA_Fam_SelectGlass.GA_Fam_SelectGlass_C` | N/A (`UBCS_GameplayAbility`) | Props: **`Select Algorithm`** (`UBCS_BartenderSelectGlassAlgorithmDataAsset*`, +0x0480, CDO points to `/Game/Bacchus/Gameplay/Character/Fam/DA_Fam_SelectGrassAlgorithm.DA_Fam_SelectGrassAlgorithm`), **`Target Glasses`** (`TArray<ABCS_Glass*>`, +0x0488).<br>Funcs: `K2_ActivateAbility()`, **`Select(ABCS_Glass* Glass)`** (single-arg commit function!). |
| Other Lifecycle States | `GA_MainGameState_Start`, `PlayDrinkToBoard`, `ShuffleDrinksOnBoard`, `SelectedGlassBoth`, `1stCheers`, `Cheer`, `CoinFlip`, `ReduceAlcohol`, `BustPlayer`, `BustBartender`, `BustBoth`, `GameOver` | — | Observe `K2_ActivateAbility` to emit `phase` transitions & delta events. |

### 2.2 Hook Registration & Programmatic Player Action Invocation

> **UE4SS v4.0.0 UE 5.8 Critical Lua Gotchas (Verified Live)**:
> 1. **Lazy Blueprint loading / GC**: `GA_MainGameState_*` classes are not resident on the Boot/Title map and may be GC'd if manually `LoadAsset`'d before entering MainGame. Register Blueprint hooks inside `NotifyOnNewObject("/Script/Bacchus.BCS_MainGameDirector", ...)` (or keep class refs alive after `LoadAsset`) once MainGame loads.
> 2. **`TArray` return value unwrapping**: When a C++ UFunction returns a `TArray<UObject*>` (e.g., `UBCS_SoulSubsystem:GetAllSouls()`), RE-UE4SS v4.0.0 wraps each indexed element in a `RemoteUnrealParam`. Always unwrap with `local ok, inner = pcall(function() return elem:get() end); if ok and inner then elem = inner end` before calling `:IsValid()` or reading properties!
> 3. **Exact Blueprint symbol spelling**: Mind exact spaces/typos from the game's Blueprints: `"On Battle Start"`, `"Suggest Rule"`, `"Random Choice "` (trailing space!), `"SkillItem Optionss"` (double `ss`), `"Fam Skill Data"`, `"Select Algorithm"`, `"DA_Fam_SelectGrassAlgorithm"`.

1. **Detecting Active Decision Point (Observer Hooks)**:
   - Hook `K2_ActivateAbility` and `K2_OnEndAbility` on each `GA_MainGameState_*_C` class (and on target-glass trick sub-abilities `GA_SkillEffect_SelectGlass_*_C`, e.g. `GA_SkillEffect_SelectGlass_CheckGlassAlcohol_C`, `MultiplyAlcohol_C`, `RemoveGlass_C`, `ChangeDrinkByCoinflip_C`).
   - Every `UBCS_MainGameStateAbility` also exposes `StateName` (`FText`, +0x0480), `StatusCheckPhase` (`EBCS_StatusCheckPhase`, +0x049D: `0=None`, `1=CardSelect`, `2=GlassSelect`, `3=HandCheck`), and `NextStateAbilityClass` (+0x0490).

2. **Invoking `select_glass(glass_index)` (Player)**:
   - Resolve `glass = GlassPlacementHandler.GlassesOnBoard[glass_index + 1]` (or match `GetDisplayIndex(g) == glass_index`).
   - Verify `glass:IsValid()` and `not glass:IsSelectedByDrinker()`.
   - **If currently in `GA_MainGameState_SelectTrickCard_C`** (player chose `select_glass` directly during `player_turn` without playing a trick card):
     - Store `pending_player_glass_index = glass_index` and invoke `activeTrickAbility["On Battle Start"](activeTrickAbility)` (which cleanly dismisses `WB_MainGame_BeforeStart_V2_C` and transitions to `GA_MainGameState_SelectGlassPlayer_C`). As soon as `GA_MainGameState_SelectGlassPlayer_C:K2_ActivateAbility` fires, commit `pending_player_glass_index`!
   - **If currently in `GA_MainGameState_SelectGlassPlayer_C`** or a trick sub-ability (`GA_SkillEffect_SelectGlass_*_C`):
     ```lua
     local selSub = FindFirstOf("BCS_ActorSelectionSubsystem")
     if selSub and selSub:IsValid() then
         selSub:SetSelectedActor(glass)
     end
     glass:Select(mainGameSub.Player) -- triggers ABCS_Glass::OnSelected -> GA_MainGameState_SelectGlassPlayer_C:OnGlassSelected(glass)
     ```
     (Direct fallback if needed: `activeSelectGlassAbility:OnGlassSelected(glass)`.)

3. **Invoking `play_trick_card(card_index, target_glass?)` (Player)**:
   - During `GA_MainGameState_SelectTrickCard_C`:
     - Resolve `skillAsset = playerProgress.CurrentSkillItems[card_index + 1]` (or `activeTrickAbility["WB Cards"].ActivatableSkillDatas[card_index + 1]` — unwrap with `:get()` if needed).
     - Verify playability via `UBCS_MainGameSubsystem:CanUseTrick(skillAsset, OutReason)`.
     - **Primary direct Blueprint invocation** (verified live):
       ```lua
       activeTrickAbility:OnSelected_Card(skillAsset)
       ```
       (Or click the matching `UWB_MainGame_SkillCard_C:Pressed()`, which fires `UWB_MainGame_BeforeStart_V2_C:OnSelected_Event(card)` -> `OnSelected_Card(skillAsset)`.)
     - If `target_glass` is provided and the trick activates a `GA_SkillEffect_SelectGlass_*_C` ability (e.g. Peek / Multiply / Remove / CoinFlip), queue `target_glass` in the Lua bridge and commit it via that sub-ability's exact target-glass handler (see **§2.3** below — **do NOT call `glass:Select(Player)`** during a trick target-glass sub-ability, because `Select(Player)` sets `SelectedBy = Player` and causes Cheer to make Player drink that glass!).

### 2.3 Complete 21-Card Audit: `requires_target_glass` & `GA_SkillEffect_SelectGlass_*` Sub-Abilities

> **CRITICAL PITFALL**: `UBCS_SkillItemDataAsset.bRequiresUnopenedGlass` is ONLY `true` for `DA_SkillItemV2_0001` (查验 / Check). Cards `0004`, `0006`, and `0008` have `bRequiresUnopenedGlass = false` because they can target **opened OR unopened** glasses, yet they ALL require a secondary glass target! Do NOT derive `requires_target_glass` solely from `bRequiresUnopenedGlass`.

Out of all 21 `DA_SkillItem*` assets (10 playable `DA_SkillItemV2_0001`–`0010`, 8 passive `0101`–`0104`/`0201`–`0204` with `bCanSelect=false`, 3 disabled legacy `DA_SkillItem_0006`–`0008`), **EXACTLY 4 cards require a secondary target glass**:

| Card Asset & ID | Name (ZH / EN) | `bRequiresUnopenedGlass` | Target Sub-Ability Class (`/Game/Bacchus/Gameplay/MainGame/SkillItem/Skill/Ability/...`) | Exact Commit Function | Special Behavior / Gotchas |
| :--- | :--- | :---: | :--- | :--- | :--- |
| `DA_SkillItemV2_0001` (`id=1`) | 查验 / Check | `true` (unopened only) | `GA_SkillEffect_SelectGlass_CheckGlassAlcohol.GA_SkillEffect_SelectGlass_CheckGlassAlcohol_C` | **`OnSelected(ABCS_Glass* Glass)`** | Reveals target glass (`bIsOpenedToPlayer=true`, `bIsKnownToPlayer=true`). |
| `DA_SkillItemV2_0004` (`id=4`) | 恶魔的祝福 / Demon's Blessing | `false` (any unconsumed) | `GA_SkillEffect_SelectGlass_MultiplyAlcohol.GA_SkillEffect_SelectGlass_MultiplyAlcohol_C` | **`OnSelectedGlass(ABCS_Glass* Glass)`** *(NOT `OnSelected`!)* | Mutates `ABCS_Glass.EffectToDrink.Multiplier` (+0x02E8, 2x–5x). Surface `EffectToDrink.Multiplier` in glass state/ABV! |
| `DA_SkillItemV2_0006` (`id=6`) | 碎杯破局 / Breakthrough | `false` (any unconsumed) | `GA_SkillEffect_SelectGlass_RemoveGlass.GA_SkillEffect_SelectGlass_RemoveGlass_C` (+ `GA_SkillEffect_SkipSelectGlass_C`) | **`OnSelected(ABCS_Glass* Glass)`** | Smashes/removes target glass via `RemoveGlassFromBoard` AND skips player's own drink selection. Calling `glass:Select(Player)` instead of `ability:OnSelected(glass)` mistakenly marks `SelectedBy=Player` and makes Player drink it! |
| `DA_SkillItemV2_0008` (`id=8`) | 天堂地狱 / Heaven & Hell | `false` (any unconsumed) | `GA_SkillEffect_SelectGlass_ChangeDrinkByCoinflip.GA_SkillEffect_SelectGlass_ChangeDrinkByCoinflip_C` | **`OnSelected(ABCS_Glass* Glass)`** | Spawns its own **`WB CoinFlip`** (`UWB_CoinFlip_C*`, +0x0490) WITHOUT activating `GA_MainGameState_CoinFlip_C`, then calls `Change Drink()` (Water `-3` or Hellspirytus `+9`). Auto-click `ability["WB CoinFlip"]:BndEvt__WB_CoinFlip_Button_24_K2Node_ComponentBoundEvent_0_OnButtonPressedEvent__DelegateSignature()` in Pure Battle Mode! |

- **All other 6 playable active cards (`requires_target_glass = false`)**:
  - `DA_SkillItemV2_0002` (`id=2`, 双杯双饮): activates `GA_SkillEffect_SelectGlassTwice_C`, immediately transitions to `SelectGlassPlayer` for 2 sequential glass picks.
  - `DA_SkillItemV2_0003` (`id=3`, 冷静): immediate self-effect (`Alcohol -8/-10`, `AlcoholMax -3/-2/-1` via `BP_SkillEffect_AddAlcoholMax_C`).
  - `DA_SkillItemV2_0005` (`id=5`, 错乱之钟): activates `GA_SkillEffect_SelectGlassTwice_Fam_C`, moves to `SelectGlassPlayer`.
  - `DA_SkillItemV2_0007` (`id=7`, 兴奋剂): immediate buff/draw (`恶魔之肝`).
  - `DA_SkillItemV2_0009` (`id=9`, 呕吐之吻): immediate alcohol-shift buff + moves to `SelectGlassPlayer`.
  - `DA_SkillItemV2_0010` (`id=10`, 重置一饮): immediate hand reroll.
- **If `target_glass` is omitted when playing `0001`/`0004`/`0006`/`0008`**: track the active `GA_SkillEffect_SelectGlass_*_C` instance on `K2_ActivateAbility` (clear on `K2_OnEndAbility`), emit `phase = "player_select_glass"` (filter valid targets to unopened glasses only when `bRequiresUnopenedGlass == true`, otherwise all unconsumed glasses), and route `execute_select_glass` to `ability:OnSelected(glass)` (or `ability:OnSelectedGlass(glass)` for `MultiplyAlcohol_C`) instead of `SelectGlassPlayer`!

4. **Invoking `respond_rule_proposal(decision)` (Player: Accept vs. Reroll/Reject)**:
   - During `GA_MainGameState_SuggestChangeRules_C`:
     - **Primary direct Blueprint invocation** (verified live):
       - `decision == "accept"` → `activeSuggestAbility:Accept()` (or `activeSuggestAbility.WB_Choise:ChobiChoiceLeft()`)
       - `decision == "reject"` / `"reroll"` → `activeSuggestAbility:Change()` (or `activeSuggestAbility.WB_Choise:ChobiChoiceRight()`)
     - Check `activeSuggestAbility.WB_Choise` (`UWB_Choise_C`: `UseMoney` +0x0780, `UseMoneyCount` +0x0784, `UseMoneyRight` +0x07D0, `UseMoneyCountRight` +0x07D4) and `mainGameSub:GetFamRuleChangeCost()` / `GetFreeChangeCountPerTurn()` to report accurate coin cost & legality in `legal_actions`.

5. **Invoking `choose_skill_item(item_index)` (Player)**:
   - During `GA_MainGameState_ChoiseSkillItem_C`:
     - Candidate actors are in `activeChoiceAbility["SkillItem Optionss"]` (`TArray<ABP_SkillItem_C*>`, +0x0500), each holding `.SkillItemData` (`UBCS_SkillItemDataAsset*`).
     - Select via `UBCS_ActorSelectionSubsystem:SetSelectedActor(skillActor)` + click/select event on `skillActor`.
   - During `GA_MainGameState_DrawCard_C`:
     - Candidate DataAssets are in `activeDrawAbility["Skill Item Datas"]` (+0x04E0) and widgets in `activeDrawAbility["WB DrawCard"].Cards` (+0x03A0).
     - Invoke `activeDrawAbility["On Drawed"](activeDrawAbility, skillAsset)` (or `wbDrawCard["On Drawed"](wbDrawCard, cardWidget)`).

---

## 3. Goddess (Femme Soule / Bartender) AI Hijack Points (Async Non-Blocking)

This is the core architectural challenge: native Goddess AI picks instantaneously on the game thread, whereas `/mcp/goddess` may take seconds (up to `timeout_seconds`) over HTTP/IPC to return a decision. **Never spin-wait or sleep on the UE game thread** (that freezes rendering, animations, and UMG chat input).

### 3.1 Verified C++ AI & State Surfaces

1. **Goddess Glass Selection**:
   - State ability: `GA_MainGameState_SelectGlassBartender_C` (on `MainGameDirector.AbilitySystem`)
   - Character ability: `GA_Fam_SelectGlass_C` (on `Bartender.AbilitySystem`)
   - Native decision algorithm: `UBCS_BartenderSelectGlassAlgorithmDataAsset::SelectGlass(ABCS_GlassPlacementHandler* GlassPlacementHandler, const ABCS_Drinker* Player, const ABCS_Drinker* Bartender)` (`Bacchus.hpp` L1761-1775).
   - Selection commit: `ABCS_Glass::Select(Bartender)` -> broadcasts `ABCS_Glass.OnSelected(Glass)` and sets `Glass.SelectedBy = Bartender`.

2. **Goddess Rule Proposal**:
   - State ability: `GA_MainGameState_SuggestChangeRules_C`
   - Backing state on `UBCS_MainGameSubsystem`:
     - `SelectRandomFamSkillItem()` (L5174) — native RNG rule picker
     - `PendingNextFamSkill` (`UBCS_FamSkillItemDataAsset*`, +0x0698)
     - `PendingNextFamSkillPartner` (`UBCS_FamSkillItemDataAsset*`, +0x06A0)
     - `LastSuggestedFamSkill` (+0x0680), `LastSuggestedFamSkillPartner` (+0x0688)
     - `ApplyFamSkill(UBCS_FamSkillItemDataAsset* FamSkill)` (L5271)
     - `ApplyFamSkillCombo(UBCS_FamSkillItemDataAsset* Primary, UBCS_FamSkillItemDataAsset* Partner)` (L5270)
     - `UBCS_FamRuleUILibrary::NotifyFamTrickSuggestChanged(WorldContextObject)` (L4290)

### 3.2 Recommended Async Non-Blocking Hijack Architecture

Because RE-UE4SS Lua `RegisterHook` pre-hooks cannot suspend a C++ call stack across frames, use **GAS Ability Cancellation + Deferred Re-entry / Delayed Commit**:

#### Pattern A — Goddess Glass Selection (`GA_MainGameState_SelectGlassBartender` / `GA_Fam_SelectGlass`)
1. When `seat_states.goddess == "mcp"` (active lease & not paused by hotkey):
   - Hook `/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_SelectGlassBartender.GA_MainGameState_SelectGlassBartender_C:K2_ActivateAbility` (verified `ok=true`; note CDO `NextStateAbilityClass` is `<none>` and it does not override `K2_OnEndAbility`).
   - **If no MCP decision is buffered yet**:
     - Immediately cancel/hold the native AI ability (`ability:K2_CancelAbility()`) before `GA_Fam_SelectGlass_C` commits.
     - Record `goddess_pending_decision = { phase = "goddess_turn", decision_type = "select_glass", decision_id = ..., started_at = os.clock() }` and immediately emit a new `state_<session>_<seq>.json` snapshot with `active_seat = "goddess"` and `legal_actions.goddess = { { tool = "select_glass", valid_glass_indices = ... } }`.
     - Game thread continues ticking smoothly at 60 FPS (animations, idle loop, and human UMG trash-talk box remain 100% responsive!).
   - **When MCP command `select_glass(glass_index, dialogue?)` arrives**:
     - Store `buffered_goddess_glass = GlassesOnBoard[glass_index + 1]`.
     - If `dialogue` is provided, inject it via `UBCS_DialogueSubsystem:ChangeCurrentDialogueText` (Section 4.1).
     - Re-activate `GA_MainGameState_SelectGlassBartender_C` via `MainGameDirector.AbilitySystem:TryActivateAbilityByClass(cls, false)`.
     - **Cleanest Glass Injection Hook (Verified Live)**: Pre-hook `/Game/Bacchus/Gameplay/Character/Fam/Ability/GA_Fam_SelectGlass.GA_Fam_SelectGlass_C:Select` (`function(self, GlassParam)`) and overwrite `GlassParam:set(buffered_goddess_glass)` (and as belt-and-suspenders also post-hook `/Script/Bacchus.BCS_BartenderSelectGlassAlgorithmDataAsset:SelectGlass`). Because `GA_Fam_SelectGlass_C:Select(ABCS_Glass* Glass)` is the single commit bottleneck for both `DA_Fam_SelectGrassAlgorithm` and `Random Choice `, this guarantees **all native animations, voice lines, camera cuts, and state transitions execute identically to normal gameplay**, with the MCP-chosen glass!
   - **On Timeout (`fallback_turn`) / Disconnect / Pause Hotkey**:
     - Clear `buffered_goddess_glass = nil`, set `bypass_goddess_hijack_once = true`, and re-activate `GA_MainGameState_SelectGlassBartender_C` so native AI chooses seamlessly without deadlocking!

#### Pattern B — Goddess Rule Proposal (`GA_MainGameState_SuggestChangeRules`)
1. When `/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_SuggestChangeRules.GA_MainGameState_SuggestChangeRules_C:K2_ActivateAbility` (or `:Suggest Rule`) fires and `seat_states.goddess == "mcp"`:
   - If `buffered_goddess_rule == nil`:
     - Save and temporarily guard against auto-transition (`NextStateAbilityClass` is `GA_MainGameState_PlayDrinkToBoard_C` — guard `/Script/Bacchus.BCS_MainGameStateAbility:TransitionToNextState` during intentional hold-cancel), cancel initial activation, and emit `phase = "goddess_propose_rule"`, `decision_type = "propose_rule"` (matching `docs/protocol.md` §5/§6) with `goddess.rule_proposal_options` populated from `MainGameRule.FamSkillItemDataAssets` filtered by `IsAppearConditionMet(UnlockedDrinks)` and `RequiredFamAlcoholPercent`.
   - When MCP command `propose_rule(rule_id, dialogue?)` arrives:
     - Resolve the matching `UBCS_FamSkillItemDataAsset*`, set `mainGameSub.PendingNextFamSkill = targetRule`, and in a hook on `/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_SuggestChangeRules.GA_MainGameState_SuggestChangeRules_C:Suggest Rule` (plus `/Script/Bacchus.BCS_MainGameSubsystem:SelectRandomFamSkillItem`) force `ability["Fam Skill Data"] = targetRule` / return `targetRule`.
     - Re-activate `GA_MainGameState_SuggestChangeRules_C` so the native cut-in, board glow (`BeginFamTrickSuggestGlow`), and player accept/reject `WB_Choise` prompt all play natively!
   - On timeout/disconnect/pause: clear `buffered_goddess_rule`, set `bypass_goddess_hijack_once = true`, re-activate `GA_MainGameState_SuggestChangeRules_C` for native RNG rule selection.

---

## 4. Immersion UI: Dynamic Dialogue Injection & In-Game UMG Chat Input

### 4.1 Writing Dynamic AI Dialogue (`say_dialogue` / `dialogue` param)

The game has a dedicated, cleanly reflected C++ dialogue pipeline driving `UWB_MainGame_DialogueText_C` (`: UBCS_DialogueTextWidget`):

- **Primary Subsystems**:
  - `UBCS_MainGameSubsystem` (relays to `UBCS_DialogueSubsystem`):
    - `ChangeCurrentDialogueText(const FText Text)` (L5258)
    - `ChangeCurrentDialogueForRequest(const FBCS_DialogueRequest& Request)` (L5259)
    - `SetDialogueVisible(bool bVisible, float duration)` (L5173)
    - `IsDialogueVisible()` (L5221)
    - `AllocateDialogueRequestId()` (L5273)
  - `UBCS_DialogueSubsystem` (`UWorldSubsystem`, `FindFirstOf("BCS_DialogueSubsystem")`, `Bacchus.hpp` L3854-3898):
    - Same methods plus `CurrentDialogueText` (+0x0138), `bDialogueVisible` (+0x0199), `ShowApproachMessage(Requester, Text)`, `HideApproachMessage(Requester)`.
- **`FBCS_DialogueRequest` struct** (`Bacchus.hpp` L223-232):
  ```cpp
  struct FBCS_DialogueRequest {
      FText Text;                  // +0x0000
      int32 RequestID;             // +0x0010
      FName Speaker;               // +0x0014
      EBCS_DialogueStyle Style;    // +0x001C (0=Normal, 1=Shout, 2=Monologue)
      float TextSpeed;             // +0x0020
      bool bIgnoreUserTextSpeed;   // +0x0024
  };
  ```
- **Target Widget `UWB_MainGame_DialogueText_C`** (`WB_MainGame_DialogueText.hpp`):
  - Base `UBCS_DialogueTextWidget` handles `HandleDialogueVisibleChanged(bool bVisible, float duration)` and `HandleDialogueRequest(const FBCS_DialogueRequest& Request)` and automatically splits 1-line vs 2-line text blocks (`TextBlock_1Line`, `TextBlock_2Line_0`, `TextBlock_2Line_1`).
  - Blueprint `UWB_MainGame_DialogueText_C` binds `OnChangedCurrentDialogueText_Event(FText Text)`, runs typewriter reveal (`Update Text Timer`), and auto-fades out (`Wait Auto FadeOut Timer` -> `Auto Out()`).
- **Recommended Lua Injection Call** (inside `ExecuteInGameThread`):
  ```lua
  local dlgSub = FindFirstOf("BCS_DialogueSubsystem") or FindFirstOf("BCS_MainGameSubsystem")
  if dlgSub and dlgSub:IsValid() then
      dlgSub:SetDialogueVisible(true, 0.2)
      -- Use ChangeCurrentDialogueText for simple injection, or ChangeCurrentDialogueForRequest
      -- with Style = 0 (Normal) / 1 (Shout) / 2 (Monologue) mapped from MCP emotion param:
      dlgSub:ChangeCurrentDialogueText(FText(text))
  end
  ```
  > **Pitfall**: Do not overwrite dialogue while a ChobiScript `UBCS_ChobiCommand_WaitNext` is waiting for the player to click through a cutscene (`dlgSub:IsWaitingForNext() == true`); queue or skip during cutscenes.

### 4.2 Injecting an In-Game UMG `EditableTextBox` for Human Trash-Talk (`human_chat_events`)

All required UMG/Slate classes are present and reflected in UE 5.8 (`UMG.hpp`):

- **Widget Classes**:
  - `UEditableTextBox` (`/Script/UMG.EditableTextBox`, Size `0xEA8`) — preferred over bare `UEditableText` because it renders a visible background box + border out of the box (`SetHintText(FText)`, `SetText(FText)`, `GetText()`, `SetForegroundColor(FLinearColor)`, `ClearKeyboardFocusOnCommit` +0x0E4B, `RevertTextOnEscape` +0x0E4A, `OnTextCommitted` +0x0E68 `(const FText& Text, TEnumAsByte<ETextCommit::Type> CommitMethod)`).
  - `UEditableText` (`/Script/UMG.EditableText`, Size `0x4A0`) — lighter alternative if wrapped inside a `UBorder`.
  - `UCanvasPanel` / `UUserWidget` / `UGameViewportSubsystem` (`/Script/UMG.GameViewportSubsystem`, `AddWidget(Widget, FGameViewportWidgetSlot)` or `UUserWidget:AddToViewport(ZOrder)`).
- **Construction in Pure RE-UE4SS Lua** (inside `ExecuteInGameThread`):
  1. Get `PC = UEHelpers.GetPlayerController()` (`ABP_PlayerController_MainGame_C`).
  2. Create a host `UUserWidget` via `UWidgetBlueprintLibrary:Create(PC, StaticFindObject("/Script/UMG.UserWidget"), PC)` (or `StaticConstructObject`), construct a `UCanvasPanel` and `UEditableTextBox` with outer = `hostWidget.WidgetTree`, assign `hostWidget.WidgetTree.RootWidget = canvas`, attach `editableTextBox` via `canvas:AddChildToCanvas(editableTextBox)`, position bottom-left/top-left via `UCanvasPanelSlot:SetAnchors` / `SetPosition` / `SetSize`, and mount with `hostWidget:AddToViewport(999)` (high Z-order above MainGame HUD).
  3. Hold strong references to the created widgets in a persistent Lua table AND guard against GC (recreate on map travel if `not widget:IsValid()`).
- **Tabletop chat and deal controls** (see [player controls](../../README.md#table-controls))
  1. Click the bottom-left 「说」 button or press `T` to open chat. The purple outline indicates that Hypnosis is playable. Click the target label or press `F7` to cycle recipients. Only 「用催眠卡发送」 spends a card.
  2. The bottom-right 「买闭眼」 or 「吧台交易」 button and `B` open the same deal editor. The bill handles price, type and cancel clicks before the chat bar handles outside clicks. 「开价」 submits the offer. 「成交」 and 「算了」 answer a counteroffer.
  3. `sync_overlay_host_visibility()` uses `SelfHitTestInvisible` while the chat bar or round button is visible and `HitTestInvisible` otherwise. The separate deal layer intercepts clicks on the bill so they cannot select a glass behind it.
- **Focus and input**
  1. Acquire a time-limited `UBCS_InputLockSubsystem` lock, retain its handle, call `SetInputMode_GameAndUIEx`, show the cursor and focus the text box.
  2. The Enter binding samples the text again after 60 ms. If an IME commit changed the text, keep editing. The send button submits immediately.
  3. On close, release the lock by handle. If that fails, release by the original owner and reason only while the owner is valid. Restore `GameOnly` with a hidden cursor in active 3D exploration outside the menu, or when the cursor was originally hidden. Mouse-driven scenes retain `GameAndUI`. Restore viewport focus so `E` can interact again.

---

## 5. Runtime Localization Table Extraction

The game provides **three** cleanly reflected runtime localization layers (verified in `Bacchus.hpp` and `LocalizeSystem.hpp`):

### 5.1 Layer 1: Direct Localized `FText` on DataAssets (Recommended for Live State)
Every gameplay DataAsset already carries `FText` properties automatically localized to the active game culture (`ja`, `en`, `zh-Hans`, etc.):
- `UBCS_DrinkDataAsset`: `.DrinkName:ToString()`, `.Description:ToString()`
- `UBCS_SkillItemDataAsset`: `.ItemName:ToString()`, plus `UBCS_SkillDataFunctionLibrary:GetSkillDescriptionMain(SkillData, Rank):ToString()`
- `UBCS_FamSkillItemDataAsset`: `.ItemName:ToString()` + skill description via `UBCS_SkillDataFunctionLibrary`
- `UBCS_SoulDataAsset`: `.SoulName:ToString()`, `.DescriptionMain:ToString()`, `.DescriptionSub:ToString()`

### 5.2 Layer 2: `ULocalizeTextData` Assets (`DA_LocalizeTextData_*`)
17 `ULocalizeTextData` (`UPrimaryDataAsset`) assets live under `/Game/Bacchus/Text/` (verified from `.utoc`):

- `DA_LocalizeTextData_Trick`, `DA_LocalizeTextData_FamRule`, `DA_LocalizeTextData_SoulsSkill`, `DA_LocalizeTextData_Drink`, `DA_LocalizeTextData_Battle`, `DA_LocalizeTextData_UI`, `DA_LocalizeTextData_Help`, `DA_LocalizeTextData_Item`, `DA_LocalizeTextData_System`, `DA_LocalizeTextData_BarTalk`, `DA_LocalizeTextData_Bar_Femme`, `DA_LocalizeTextData_Bar_Souls`, `DA_LocalizeTextData_Event`, `DA_LocalizeTextData_Past`, `DA_LocalizeTextData_EndingCall`, `DA_LocalizeTextData_Trophy`, `DA_LocalizeTextData_DEMO`.

Reflected layout (`LocalizeSystem.hpp`):
```cpp
struct FLocalizeText {
    FString Key;            // +0x0000
    TArray<FString> Texts;  // +0x0010 (parallel to ULocalizeTextData.Languages)
};
class ULocalizeTextData : public UPrimaryDataAsset {
    ELocalizedTextSourceCategory Category; // +0x0028
    TArray<FString> Languages;             // +0x0030
    TArray<FLocalizeText> LocalizeTexts;   // +0x0040
};
```
Access in Lua:
- Either via CDO `StaticFindObject("/Script/Bacchus.Default__BCS_DeveloperSettings_LocalizedText").LocalizeTextDataAsset` (`TArray<ULocalizeTextData*>`, +0x0060), OR via `LoadAsset("/Game/Bacchus/Text/DA_LocalizeTextData_Trick.DA_LocalizeTextData_Trick")`.
- Iterate `da.Languages` to find the column index for `"ja"`, `"en"`, `"zh-Hans"`, then iterate `da.LocalizeTexts` to extract `{ Key = entry.Key:ToString(), Text = entry.Texts[langIdx]:ToString() }`.

### 5.3 Layer 3: `UBCS_LocalizedTextSubsystem` (`UEngineSubsystem`)
- Lookup: `FindFirstOf("BCS_LocalizedTextSubsystem")` (`Bacchus.hpp` L4997-5002).
- Function: `GetLocalizedText(FName Key)` -> returns localized `FText` from `LocalizedTextDataTable` (`UDataTable` of `FBCS_LocalizedTextDataRow` containing `LocalizedText_JP` +0x0018, `LocalizedText_EN` +0x0028, `LocalizedText_ZH_CN` +0x0038).

---

## 6. Live Verification Summary (Completed)

All live probes have been executed and verified against `PUKEY_GODDESS_SHOT_TRICK-Win64-Shipping.exe` (`UE 5.8 CL-58902052`) with RE-UE4SS `v4.0.0-37-ge88ee20e`:

- **Blueprint headers**: All 6 target `GA_MainGameState_*` / `GA_Fam_SelectGlass` abilities + `GA_MainGameState_DrawCard` + `WB_MainGame_*` can be dumped locally via UE4SS `GenerateSDK()` into `docs/reflection/headers/` (omitted from this open-source repo).
- **Hook registration**: All 25 Blueprint & C++ hooks (`SelectGlassPlayer`, `SelectTrickCard`, `ChoiseSkillItem`, `SuggestChangeRules`, `SelectGlassBartender`, `GA_Fam_SelectGlass:Select`, `BCS_BartenderSelectGlassAlgorithmDataAsset:SelectGlass`, `BCS_MainGameSubsystem:SelectRandomFamSkillItem`, `BCS_MainGameStateAbility:TransitionToNextState`, `BCS_Glass:Select`, `BCS_DialogueSubsystem:ChangeCurrentDialogueText/ForRequest`) verified `ok=true` via `RegisterHook` / `UnregisterHook`.
- **Immersion UI**: Live verified `UBCS_DialogueSubsystem` + `UWB_MainGame_DialogueText_C` (`Goal String` updated, `IsShow=true`), `UBCS_InputLockSubsystem` (`AcquireLock` / `ReleaseLocksByOwner` toggling `IsInputLocked()` `false→true→false`), and runtime `UEditableTextBox` inside `UUserWidget`/`UCanvasPanel` (`AddToViewport(999)`, `SetKeyboardFocus()` → `HasKeyboardFocus()=true`, UTF-8 Chinese text preserved, clean `RemoveFromParent()`).
- **Localization extraction**: Verified exact 15-language array on `DA_LocalizeTextData_*`: `['ja', 'en', 'zh-hans', 'zh-hant', 'ko', 'fr', 'de', 'pl', 'ru', 'pt-br', 'es', 'es-419', 'it', 'tr', 'th']` (`ja=1`, `en=2`, `zh-hans=3`). Note: `Default__BCS_DeveloperSettings_LocalizedText.LocalizeTextDataAsset` is empty at Boot; load `/Game/Bacchus/Text/DA_LocalizeTextData_<Table>.DA_LocalizeTextData_<Table>` directly via `LoadAsset()`. The full raw runtime dump (`runtime_localization_dump.json`) is omitted from this open-source repo.

---

## 7. Pure Battle Mode (Continuous Tabletop Duel Loop) Recipe

To run 10+ consecutive AI vs AI tabletop matches **without** entering 3D bar exploration (`UBCS_SearchModeSubsystem`), stalling on cutscenes/UI, reloading the level, or leaking GAS hooks, use the native in-map reset primitives verified in `Bacchus.hpp`, `ChobiScript.hpp`, and `GA_MainGameState_*.hpp`.

### 7.1 Round-End Interception & Zero-Reload Rematch Loop

Round settlement enters one of four `UBCS_MainGameStateAbility` classes after `GA_MainGameState_Cheer_C`:
- `GA_MainGameState_BustBartender_C` (Player wins → normally runs ChobiScript + enters `UBCS_SearchModeSubsystem:Start(true, ...)`)
- `GA_MainGameState_BustPlayer_C` (Goddess wins → optionally runs `WB CoinFlip` if recover coinflip active, decrements LP, then enters `UBCS_SearchModeSubsystem:Start(false, ...)` or `GA_MainGameState_GameOver_C`)
- `GA_MainGameState_BustBoth_C` (Draw → runs ChobiScript calling `UBCS_MainGameSubsystem:RestartRoundForDraw()`)
- `GA_MainGameState_GameOver_C` (LP == 0 → shows `UWB_GameOver_C : UBCS_GrowthScreenWidget`)

**Recommended Zero-Reload Rematch Sequence** (keeps the exact same `ABP_MainGameDirector_C` actor so **zero hooks leak or need re-registration**):
1. **Emit `round_result` / `match_ended` immediately** when `K2_ActivateAbility` fires on `BustPlayer_C` / `BustBartender_C` / `BustBoth_C` / `GameOver_C` (or `UBCS_DrinkerStatusComponent.bBusted` flips true).
2. **Handle the switch from search to the table**
   - The `/Script/Bacchus.BCS_SearchModeSubsystem:Start` hook and the periodic check for a resumed search request the same rematch. Keep the story backup in place before leaving search.
   - At rematch time, resolve the active search subsystem. If `IsInGamePhase()` is true, call its inherited `EndGamePhase()` and confirm that search is inactive before starting the table.
   - `ForceEndSearch()` runs a separate exit sequence. In the Steam Continue test its held camera fade arrived about two seconds after the call and blacked out the new table while the HUD remained visible.
3. **Run the rematch on the game thread with the existing cooldown**
   - **Abort blocking scripts & abilities**:
     - `UCBS_ScriptSubsystem:AbortAll()` (stops any Bust/Search ChobiScript immediately).
     - Cancel active state abilities on `dirASC` (`MainGameDirector.AbilitySystem`) + call `UBCS_AbilitySystemFunctionLibrary:CancelFamSkillAbilities(mainGameSub)`.
     - Remove any lingering settlement widgets (`UWB_GameOver_C`, `UBCS_SoulResultWidget`, `UWB_Choise_C`, `UWB_CoinFlip_C`) via `:RemoveFromParent()`.
   - **Keep candles & `MaxAlcohol` baseline healthy for multi-round gauntlets**:
     - `UBCS_PlayerProgressSubsystem:ResetLP()` (or `SetLP(progressSub:GetMaxLP())`) so Player never drops into `GameOver` mid-gauntlet.
     - **Restore `MaxAlcohol` baseline** (prevents `冷静` / `BP_SkillEffect_AddAlcoholMax_C` `-3` penalties from accumulating across rematches!):
       - Snapshot initial baseline on first match entry: `baseline_player_max_alcohol = progressSub:GetAlcoholMax()` (fallback `Player.DrinkerStatus.DefaultAlcoholMax` +0x01D0 / `AlcoholMax` +0x012C) and `baseline_goddess_max_alcohol = mainGameSub:GetCurrentFamAlcoholMax()` (fallback `Bartender.DrinkerStatus.DefaultAlcoholMax` / `AlcoholMax`).
       - On rematch (before `Start(false)`): call `progressSub:SetAlcoholMax(baseline_player_max_alcohol)` + `progressSub:RefreshEffectiveAlcoholMax()` (which fires `OnAlcoholMaxChanged` -> `ABCS_Drinker_Player:OnPlayerAlcoholMaxChanged`), AND set `DefaultAlcoholMax` + `SetAlcoholMax(...)` on both `Player.DrinkerStatus` and `Bartender.DrinkerStatus`.
     - Clear `mainGameSub.bIsEventScene = false`.
   - **Reset table state & restart round in-place**:
     - Reset actors/components: `mainGameSub.Player:Reset()`, `mainGameSub.Bartender:Reset()`, `mainGameSub.Player.DrinkerStatus:Reset()`, `mainGameSub.Bartender.DrinkerStatus:Reset()`, `mainGameSub.GlassPlacementHandler:Reset()`, `mainGameSub:ResetCurrentTurn()`, `mainGameSub:ResetFamRuleGauge()`, `mainGameSub:ClearAllSkillItemSeals()`, `mainGameSub:ClearAllSkillItemFaceDown()`.
     - Restart tabletop loop via native `mainGameSub:End()` → `mainGameSub:Reset()` → `mainGameSub:Start(false)` (or native `mainGameSub:RestartRoundForDraw()`).
     - **Fallback** if `Start(false)` does not auto-launch `GA_MainGameState_Start_C` within 0.5s: call `dirASC:K2_GiveAbilityAndActivateOnce(StaticFindObject("/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_Start.GA_MainGameState_Start_C"), 0)` directly!

### 7.2 Auto-Skip / Auto-Confirm Hooks for Stall-Free Flow

When `pure_battle_mode == true`, auto-advance these non-duel/interactive transition screens (each after a ~0.25–0.4s debounce so widget `Construct()` completes):

| Screen / Ability | Reflected Class & Blocking Mechanism | Auto-Advance Call (Game Thread) |
| :--- | :--- | :--- |
| Board Deal Preview (Accept vs Reroll) | `UGA_MainGameState_PlayDrinkToBoard_C` (`WB Choise` +0x04E0) | Call `ability:Accept()` (or `wbChoise:BndEvt__WB_Choise_NavButtonLeft_K2Node_ComponentBoundEvent_7_OnPressedEvent__DelegateSignature()`) |
| 1st Cheers Opening Toast | `UGA_MainGameState_1stCheers_C` (`Glasses On Board` +0x04D0, `Watch Input()`) | Select first valid glass: `glass:Select(mainGameSub.Player)` (fallback `ability:OnGlassSelected(glass)`) |
| Coin Flip (Turn Order / Bust / Card) | `UGA_MainGameState_CoinFlip_C` / `UWB_CoinFlip_C` (`Button_24` +0x0338) | Call `wbCoinFlip:BndEvt__WB_CoinFlip_Button_24_K2Node_ComponentBoundEvent_0_OnButtonPressedEvent__DelegateSignature()` |
| Soul Result Settlement | `UBCS_SoulResultWidget` (`OkButton` +0x05B0) | Call `widget:Confirm()` |
| Game Over / Growth Screen | `UWB_GameOver_C : UBCS_GrowthScreenWidget` (`SkipButton` +0x03D0) | Call `widget:SkipGrowth()`, then trigger Atomic Table Rematch (or `widget:On Retry()`) |
| Drink Result Overlay | `UWB_MainGame_DrinkResult_C` (`GA_MainGameState_Cheer_C.WB Result` +0x0538) | Auto-finishes natively; no input required (`widget:End()` only as watchdog fallback) |
| ChobiScript / Dialogue `WaitNext` | `UCBS_ScriptSubsystem` + `UBCS_DialogueSubsystem` (`IsWaitingForNext()`) | Call `inst:SetFastForward(true)` on each instance in `scriptSub:GetRunningInstances()` (unwrap with `:get()`); if `dlgSub:IsWaitingForNext()`, call `dlgSub:RequestCompleteDialogueTextReveal(dlgSub:GetDialogueRequestId())` and `pc:OnNext()` (or `SkipButton:RequestSkip(FName("PureBattle"))` when `IsSkipAvailable()`) |

---

## 8. Hell Mode, Public History & Voice Playback Reference

### 8.1 Special-Drink → Trick-Card & Rule-Gauge Mechanics (Offline Verified)
- **Card draw after Cheer (`GA_MainGameState_DrawCard_C` / `WB_MainGame_DrawCard_C`)**:
  - Base drinks (`DA_Drink_0010`–`0040`) draw from the base trick pool using `UBCS_SkillItemDataAsset.RandomDrawRate`: **查验 `0001` = 70**, **双杯双饮 `0002` = 20**, **冷静 `0003` = 10** (all special cards have `RandomDrawRate = 0`; `HandCountDrawDecay` +0x0080 decays duplicate odds).
  - Drinking one of the **7 Sin House Specials** (`DA_Drink_0050`–`0110`, `bIsSpecial = true`) triggers `UBCS_DrinkDataAsset.AdditionalSpecialSkill` (+0x00A0) / `AdditionalSkills` (+0x0090) into `WB_MainGame_DrawCard_C.Skill Item Datas Special` (+0x0390), granting its bound special trick card (`0050→0008 天堂地狱`, `0060→0005 错乱之钟`, `0070→0009 呕吐之吻`, `0080→0006 碎杯破局`, `0090→0004 恶魔的祝福`, `0100→0010 重置一饮`, `0110→0007 兴奋剂`; `0120 阿斯塔龙舌兰` grants no trick card).
  - Hand limit = `UBCS_PlayerProgressSubsystem:GetHandLimit()` (`DT_PlayerLevelStatus.HandLimit` for current `player.level`, e.g., Lv.1=2, Lv.10=4, Lv.16=6, Lv.20=7, plus `HandLimitBonus` from Silver/Gold souls +1 each -> up to 9 at Lv.20; never assume a constant). Overflow (`GetHandOverflowCount()`) opens the discard prompt on `UWB_MainGame_BeforeStart_V2_C` (`UBCS_HandCardsWidget.DiscardSelection` → `UBCS_HandDiscardSelection`), discarding for coins (`HandDiscardCoinPerCard`). The Lua bridge exposes it as phase `player_discard` / tool `discard_cards` (maps hand indices to `UWB_MainGame_SkillCard_C.SkillData`, selects via `OnSelected_Event`, confirms via the `WB_ChoiseHandItem_Right` OnPressedRight delegate).
- **Femme Rule Gauge**: `FamRuleGaugeMax = 3` (`HELP_040_TEXT`, `OnBartenderDrinkedForFamRuleGauge`). While `双倍`/`三倍` (`UBCS_FamSkillAbility_MultiplyGlassAlcohol`, +0x04EC `FamRuleGaugeMultiplier`) is active, each drink Femme takes accelerates her rule gauge fill.
- **Rule spawn gates**: 16 of 19 `DA_FamSkillItem_*` are enabled (`0005`, `0010`, `0016` disabled). `0006 阿斯塔龙舌兰` requires `RequiredFamAlcoholPercent >= 50`; `0007 混沌诡计` requires `RequiredUnlockedSpecialDrinkCount >= 2`; all other 14 enabled rules have `0` / `0` gates (weighted per level in `UBCS_GameLevelDataAsset.FamSkillItems`).

### 8.2 Public History & Glass Position APIs
- **`DrinkHistory` (`TMap` AV Warning!)**: `UBCS_DrinkerStatusComponent.DrinkHistory` (+0x0138) is `TMap<int32, FBCS_DrinkDataList>` — **do NOT iterate directly in UE 5.8 Lua**. Instead, accumulate per-turn drink history in Lua via `DrinkerStatus:GetLastDrink()` (returns `TArray<UBCS_DrinkDataAsset*>`, unwrap with `:get()`) on Cheer/turn transition (and optionally read safe `TArray` `UBCS_MainGameSubsystem:GetPlayerDrinksPlayedInCurrentRound()`).
- **Tricks used**: Hook `UBCS_MainGameSubsystem:NotifyTrickUsed(const UBCS_SkillItemDataAsset*)` (L5213) to log `{turn, card_id, card_name, target_glass}` (strip `target_glass` for Goddess); cross-check with `UBCS_MainGameSubsystem:WasTrickUsedThisRound(int32 SkillItemID)` (L5160).
- **Reroll cost**: Read `UGA_MainGameState_PlayDrinkToBoard_C.RerollCost` (+0x04E8) when active, or `UBCS_MainGameSubsystem:GetRerollCost(int32 RerollCount)` (L5231) anytime.
- **Glass `position: "left"|"center"|"right"`**: `ABCS_GlassPlacementHandler:GetGlassLeft()` (`GetDisplayIndex == +1`, canonical `0`) → `"left"`, `GetGlassCenter()` (`0`, canonical `1`) → `"center"`, `GetGlassRight()` (`-1`, canonical `2`) → `"right"`. When `<3` glasses remain, map `GetDisplayIndex(g) > 0 → "left"`, `== 0 → "center"`, `< 0 → "right"` (fallback: compare screen horizontal axis across remaining actors).

### 8.3 UE 5.8 Voice Playback API (`/Game/Bacchus/Audio/Voice/<id>`)
- **Asset path**: 709 voice assets (`236` `BATTLE_*` in `data/voice_battle_lines.tsv`) at `/Game/Bacchus/Audio/Voice/<id>.<id>` (`LoadAsset`, cache strong refs in Lua to prevent GC).
- **Playback + Effects + No Overlap**:
  1. Stop any playing native voice on `UBCS_DialogueSubsystem.CurrentDialogueVoice` (`UAudioComponent*`, +0x01A0: `if is_valid(c) and c:IsPlaying() then c:Stop() end`) and stop the previous mod `UAudioComponent`.
  2. Spawn via `/Script/Engine.Default__GameplayStatics:SpawnSound2D(worldCtx, soundBase, 1.0, 1.0, 0.0, nil, false, true)` (returns `UAudioComponent*`).
  3. Set `comp.SoundClassOverride = LoadAsset("/Game/Bacchus/Audio/SC_Voice.SC_Voice")` (respects user Voice volume) and register with `UBCS_VoiceEffectSubsystem:RegisterVoice(comp, 0)` (`EBCS_VoiceRoute::Dialogue = 0`, inherits drunk reverb/voice filters).

---

## 9. Native Audio/Animation Alignment, Zero-Stutter Idle & Title Menu Pure Battle Entry

### 9.1 Native Synchronization Pipeline (Why Audio/Animations Desynced)
1. **Lip-Sync & ChobiScript Pacing (`UBCS_FamLipSyncComponent` + `UBCS_ChobiCommand_Dialogue`)**:
   - Native cutscenes and battle dialogue play voice through `UBCS_ChobiCommand_Dialogue.VoiceComponent` (+0x00D0) / `UBCS_DialogueSubsystem.CurrentDialogueVoice` (+0x01A0), drive mouth shapes via `UBCS_FamLipSyncComponent`, and advance the next animation beat on `HandleAudioFinished()` + `HandleTextAnimationFinished()`.
   - **Rule**: NEVER call `CurrentDialogueVoice:Stop()` while `UCBS_ScriptSubsystem:IsAnyScriptRunning() == true` (stopping it fires `HandleAudioFinished()` early and jumps animations!). Only stop our own `active_mod_voice_comp`.
   - **Rule**: Do NOT fire overlapping mod `SpawnSound2D` / `ChangeCurrentDialogueText` immediately before re-activating natively-voiced transitions (`SuggestChangeRules`, `Cheer`, `Bust`). Play mod voice only during silent decision/idle moments (`goddess_shuffle_window`, `goddess_turn`, standalone `say_dialogue` when `not IsAnyScriptRunning()` and native voice is silent); route AI text to the non-intrusive subtitle pill whenever a native ChobiScript is active.
2. **Clean Goddess Hold Without Double-Animation Replay**:
   - `GA_MainGameState_SuggestChangeRules_C` starts `UBCS_AbilityTask_PlayFamAnimation` + `UCBS_AsyncAction_RunScript` on frame 0. When holding for `/mcp/goddess`, cancel immediately AND clean up any frame-0 orphan script (`UCBS_ScriptSubsystem:AbortAll()`) + board glow (`ABCS_Board:EndFamTrickSuggestGlow()`) once at hold-start so the re-activated cut-in plays cleanly ONCE.
   - `GA_MainGameState_SelectGlassBartender_C` → `GA_Fam_SelectGlass_C`: cancel `GA_Fam_SelectGlass_C` synchronously before its `WaitDelay`/pick begins; on MCP commit, enforce the chosen glass inside `GA_Fam_SelectGlass_C:Select` (and `BartenderSelectGlassAlgorithmDataAsset:SelectGlass`) BEFORE `SelectedGlassBoth`/`Cheer` starts so the pick animation matches the chosen glass from frame 1.
3. **Decouple `fast_forward` (Default `false`) from `pure_battle_mode`**:
   - Human play (Story, Continue, Challenge, AND human Pure Battle Mode) runs with `fast_forward = false`: ZERO `SetFastForward(true)`, ZERO `pc:OnNext()`, ZERO `RequestSkip()`, ZERO auto-clicking `PlayDrinkToBoard`/`1stCheers`/`CoinFlip`/`HandOverflowDiscard`, and ZERO aggressive 1200ms `AbortAll()` on Bust!
   - In Pure Battle Mode (`fast_forward = false`), let Bust animations/voice finish naturally and ONLY intercept `/Script/Bacchus.BCS_SearchModeSubsystem:Start` (and `WB_GameOver_C`) to cleanly loop back to the table.
4. **Zero-Interference Idle & GameThread Budget**:
   - When NO MCP seat is actively claimed, skip all ability holds/cancellations, skip per-tick `read_snapshot()`/`json.encode()`, and throttle background IPC liveness to 250–500ms.
   - Cache subsystem UObject pointers, `localize_key()` lookups, and slow-changing `Souls` arrays instead of scanning `GUObjectArray` / calling `GetSoulAcquiredCount()` 54× at 50Hz.

### 9.2 Native Title Screen Menu Option (`WB_Title_C`) for Pure Battle Mode
- **Title Widget**: `/Game/Bacchus/Art/UI/Title/WB_Title.WB_Title_C` (`UWB_Title_C : UBCS_MenuRootWidget`, `WB_Title.hpp`).
- **Native Menu Buttons** (`UWB_UINavButton_UseImage_C : UUINavComponent`, `/Game/Bacchus/Art/UI/UINav/WB_UINavButton_UseImage.WB_UINavButton_UseImage_C`, `WB_UINavButton_UseImage.hpp`):
  - `Button_NewGame` (+0x05A0), `Button_Continue` (+0x05D0), `Button_Challenge` (+0x05D8), `Button_Setting` (+0x0598), `Button_Credits` (+0x05C8), `Button_Exit` (+0x05B0).
  - Container panel: `wb_title.Button_Continue:GetParent()` (or `Button_NewGame:GetParent()`).
- **Title actions**
  1. The injected 「模式与纯对战」 button opens the settings page. Select 「开始纯对战」 to launch from the title screen. For the native button style, see `In Width Override` (+0x0CA0), `In Height Override` (+0x0CA4), `FontSize` (+0x0CA8), `Button Style` (+0x0910), `TextDefaultColor` and `TextNavigatedColor`.
  2. `launch_pure_battle_from_title()` first calls `begin_pure_battle_disk_guard()`. On success it enables Pure Battle, clears fast-forward and invokes native Continue or Start New Game. The launch flag distinguishes this path from normal title actions.
  3. The native Continue, New Game and Challenge buttons and their progress-subsystem hooks (`PrepareNormalContinueFromTitle`, `ResetProgressForNewGame`, `StartChallengeFromTitle`) close the previous guard and clear both toggles before normal play.

---

## 10. Pure Battle initialization and save protection

> **Save protection.** The game can autosave temporary changes to player level, difficulty, skills and souls. Pure Battle keeps a backup to help restore story progress. Recovery can fail, especially if other mods write to the same file. See [backup locations and recovery steps](../../README.md#save-protection).

Pure Battle applies the selected loadout to live objects. Snapshots expose `game.difficulty`, `game.pure_battle_config`, `player.level`, `player.hand_limit`, `player.initial_hand_count` and per-card `rank` (1–4).

### 10.1 Exact C++ Assets & UFunctions (`Bacchus.hpp`)
- **Stage DataAssets** (5 assets verified live): `/Game/Bacchus/Gameplay/MainGame/Level/DA_GameLevel_01` .. `DA_GameLevel_05` (`UBCS_GameLevelDataAsset`).
  - Stage 4 (`DA_GameLevel_04`): `RerollCostBase = 40`, `Rounds = [108, 138, 168]`, full 16 Femme rules.
  - Stage 5 (`DA_GameLevel_05`): Endless 99-round ladder (`RerollCostBase = 50`, R11+ `RerollCostBaseOverride = 60`, `Rounds = [6 .. 258]`, `SoulDropCount = 3`).
  - `DA_MainGameRule.HardModifiers`: `FamAlcoholMaxMultiplier = 1.5` (all other 6 multipliers are `1.0`).
- **`UBCS_PlayerProgressSubsystem`** (`Bacchus.hpp` L5509–5648):
  - `SetPlayerLevel(20)` (clamped to `GetMaxPlayerLevel()`): at Lv.20 (`DT_PlayerLevelStatus`), `AlcMax = 34`, `InitHand = 2`, `HandLimit = 7`, `LP = 3`, `SoulCap = 7`, `SoulVar = 13`.
  - `SetSkillRank(int32 SkillItemID, int32 NewRank)` (0-based: `0=Lv.1, 1=Lv.2, 2=Lv.3, 3=Lv.MAX`) — set `SkillItemID` `1..10` to `3`.
  - `SetCurrentGameLevel(int32)` (`4` for Fixed mode, `5` for Endless mode), `SetCurrentRoundIndex(int32)`, `GetGameLevelData(int32)`.
  - `UnlockDrink(UBCS_DrinkDataAsset*)` (`DA_Drink_0010`..`0110`), `RefreshEffectiveAlcoholMax()`, `HandleSoulModifiersChanged()`, `ResetLP()`, `SetCoin(int32)`, `ResetCurrentSkillItemsToInitial()`.
  - `GetDifficulty()` / `EBCS_Difficulty` (`0 = Normal 【纯饮】`, `1 = Hard 【加浓】`).
  - The `AsyncSaveData()` hook schedules a disk check while the guard is active. `IsSaving()` defers restoration until the engine finishes writing.
- **`UBCS_SoulSubsystem`** (`Bacchus.hpp` L6143–6209):
  - `SetDisableAutoLevelAdvance(true)` — Pure Battle controls stage/round deterministically.
  - `DebugClearAll()` + `AcquireSoul(FName SoulID)` (ONLY when `pure_battle_mode == true`):
    - **7 Virtue Souls (`Unique`)**: `SOULS_UNIQUE_CHARITY01` / `COURAGE01` / `FAITH01` / `HOPE01` / `JUSTICE01` / `ORDER01` / `PRUDENCE01` (`+5` `max_alcohol` each, `0..7` selectable -> Player `34..69`).
    - **2 Gold/Silver Souls (`Special`)**: `SOULS_SPECIAL_SILVER01`, `SOULS_SPECIAL_GOLD01` (`+1` `hand_limit` each, `0..2` selectable -> `7 / 8 / 9`).
    - **11 Common Temporary Next-Round Souls (`Common`, max 3 = `SoulDropCount`)**: `SOULS_COMMON_BLESSED01`, `DRUNKARD01`, `MISER01`, `REJECTION01`, `PRIDE05`..`GLUTTONY05` (queued in `PendingNextRoundSoulIDs` and activated into `ActiveRoundTotals` when `MainGame:Start(false)` runs).

### 10.2 Deterministic Init & Dual-Mode Rematch Sequence
1. Guard `pure_battle_mode == true`; lock `soulSub:SetDisableAutoLevelAdvance(true)` and apply in-memory difficulty (`0 = normal`, `1 = hard`).
2. Reset `PersistentAlcoholMaxBonus = 0` (clearing any `冷静` / `梵的祝福` carryover), set `prog:SetPlayerLevel(20)`, unlock `DA_Drink_0010`..`0110`, and set `prog:SetSkillRank(1..10, 3)` (Lv.MAX).
3. Clear & re-apply selected Pure Battle souls via `soulSub:DebugClearAll()` → `AcquireSoul(...)` for Virtue (`0..7`), Gold/Silver (`0..2`), and Common Temp (`0..3`), then call `prog:HandleSoulModifiersChanged()` + `prog:RefreshEffectiveAlcoholMax()`.
4. Configure Goddess HP dual mode:
   - **`fixed`**: `SetCurrentGameLevel(4)` (full 16 Femme rules), compute `effective_fam_max = round(goddess_fixed_hp * (hard ? 1.5 : 1.0))` (presets `48 / 78 / 108 / 138 / 168`), enforce identically across all rematches, and `ResetLP()` each match.
   - **`endless`**: `SetCurrentGameLevel(5)` (99-round `DA_GameLevel_05` ladder), initialize `endless_round_idx` from `endless_start_round` (if `> 0`) or first round with `FamAlcoholMax >= endless_start_hp`, advance `+1` on `bartender_busted`, hold on `player_busted` while candles `> 0`, and reset to start + `ResetLP()` on `game_over`.
5. Run `End() → Reset() → Start(false)`, then reapply `Bartender.DrinkerStatus:SetAlcoholMax(effective_fam_max)` and `Player.DrinkerStatus:SetAlcoholMax(prog:GetAlcoholMax())` after startup and on `GA_MainGameState_Start_C:K2_ActivateAbility`. A temporary `in_match = false` during the transition from search to `Start` preserves the pending rematch and endless round.

### 10.3 Save guard lifecycle

- Before applying the loadout, record whether `GameData.sav` existed, back up its bytes if present and create `pb_save_guard_dirty.flag` in the IPC directory. Capture the live progress separately, including search state and story snapshots.
- On exit, attempt to restore the saved state. At native title entry, `close_pure_battle_for_title()` retires the disk guard. Queued callbacks compare guard identity before writing, so an old callback cannot restore over a new story session.
- On startup, `existed=1` requests recovery from the backup and `existed=0` requests removal of a save created during Pure Battle. If a title handoff cannot finish safely, the mod tries to write `manual_recovery`. This marker blocks both automatic recovery and reuse of the backup until the player checks the files.


