-- TipsyGoddessMCP Configuration
-- Pure Lua 5.4 config for PUKEY GODDESS SHOT TRICK (UE 5.8 / RE-UE4SS v4.0.0)

local config = {}

local function normalize_path(path)
    if not path or path == "" then
        return nil
    end
    local cleaned = path:gsub("\\", "/"):gsub("/+$", "")
    return cleaned
end

local function resolve_default_ipc_dir()
    local env_override = os.getenv("TIPSY_GODDESS_IPC_DIR")
    if env_override and env_override ~= "" then
        return normalize_path(env_override)
    end
    local local_app_data = os.getenv("LOCALAPPDATA")
    if local_app_data and local_app_data ~= "" then
        return normalize_path(local_app_data) .. "/TipsyGoddessMCP/ipc"
    end
    return "ue4ss/Mods/TipsyGoddessMCP/ipc"
end

config.protocol_version = "1.2"
config.supported_protocol_versions = {
    ["1.0"] = true,
    ["1.1"] = true,
    ["1.2"] = true,
}

config.goddess = {
    -- Default Hell Mode peek toggle (overridden live by control.json goddess_can_peek)
    can_peek_default = false,
    -- Optional cap (seconds) to delay player_turn publish after shuffle (overridden live by control.json)
    shuffle_window_hold_seconds_default = 0.0,
    -- Fast settle delay (ms) before publishing goddess_turn (normal vs right after a player trick card)
    select_glass_settle_ms = 140,
    select_glass_trick_settle_ms = 400,
    -- When only 1 unconsumed glass remains (no choice), skip blocking hold and notify Goddess asynchronously
    auto_pass_single_glass = true,
}

config.takeover = {
    -- "由 AI 替我出手" defaults OFF on every game launch (human plays by default; opt-in via UI or F9)
    player_ai_default = false,
    -- Goddess AI takeover is ready by default (activates when an MCP client claims /mcp/goddess)
    goddess_ai_default = true,
}

config.info = {
    -- Default A4 public tabletop history toggle (overridden live by control.json public_history)
    public_history_default = true,
}

config.voice = {
    -- Default Femme Soule voice playback toggle (overridden live by control.json voice_enabled)
    enabled_by_default = true,
    -- Native UE 5.8 voice SoundClass for respecting user Voice volume setting
    sound_class_path = "/Game/Bacchus/Audio/SC_Voice.SC_Voice",
    -- DEPRECATED: superseded by config.ui.peek_hint_hold_s; only read as a fallback when that key is absent
    peek_banner_duration_s = 3.5,
}

-- Zero-terminal auto-managed MCP server (launched silently via bin/start_mcp.vbs)
config.auto_start_mcp_server = true
config.server = {
    base_url = "http://127.0.0.1:47651",
    -- Freshness window (s) for control.json updated_at to consider MCP server alive
    alive_ttl_s = 6.0,
}

config.ipc = {
    -- Matches Python MCP Server default (%LOCALAPPDATA%\TipsyGoddessMCP\ipc)
    dir = resolve_default_ipc_dir(),
    -- Lightweight GameThread tick period in ms (UI clicks & deferred timers); heavy IPC reads are throttled below
    poll_interval_ms = 20,
    -- Control.json & snapshot cadence when NO MCP seat is claimed (100% passive zero-stutter idle!)
    idle_control_poll_s = 0.35,
    idle_keepalive_s = 2.0,
    -- Snapshot cadence when an MCP seat IS actively claimed
    active_control_poll_s = 0.05,
    active_snapshot_interval_s = 0.05,
    -- Periodic keepalive state snapshot interval when active (seconds)
    keepalive_interval_s = 1.0,
    -- Rolling retention window for state_<session>_<seq>.json files
    retain_state_files = 30,
    -- Default seat lease TTL fallback when control.json omits ttl_seconds
    default_lease_ttl_s = 10.0,
    -- Grace seconds added to wall-clock os.time() comparison (1s integer granularity)
    wall_clock_grace_s = 2.0,
    -- Max commands drained per seat per tick to keep game-thread frame times smooth
    max_commands_per_tick = 16,
}

config.pure_battle = {
    -- DT_PlayerLevelStatus Lv.20, before passive and temporary soul bonuses.
    level20 = { alcohol_max = 34, hand_limit = 7 },
    -- Pure Battle Mode (entered via native Title Screen menu option or --pure-battle CLI)
    enabled_by_default = false,
    -- Opt-in AI-vs-AI fast-forward / auto-skip (MUST default false for normal human play!)
    fast_forward_default = false,
    -- True Pure Battle Mode loadout (Lv.20, all 10 playable trick cards Lv.MAX, never writes user save to disk!)
    difficulty = "normal",          -- "normal" (【纯饮】1.0x Goddess HP) | "hard" (【加浓】1.5x Goddess HP)
    goddess_hp_mode = "fixed",      -- "fixed" (Stage 4 full 16 Femme rules) | "endless" (Stage 5 99-round ladder)
    goddess_fixed_hp = 108,         -- Base Goddess max_alcohol in fixed mode (Stage 4 R1 = 108; x1.5 in Hard)
    goddess_hp_presets = { 48, 78, 108, 138, 168 },
    endless_start_hp = 108,         -- First Stage 5 round with FamAlcoholMax >= endless_start_hp
    endless_start_round = 0,        -- Optional explicit 1-based Stage 5 round (1..99); 0 derives from endless_start_hp
    virtue_souls_count = 0,         -- Optional 0..7 Virtue souls (+5 player max_alcohol each -> 34..69)
    gold_silver_souls_count = 0,    -- Optional 0..2 Gold/Silver souls (+1 hand limit each -> 7 / 8 / 9)
    temp_souls = {},                -- Optional 0..3 Common temporary next-round souls (max 3 = vanilla SoulDropCount)
    starting_coins = 300,           -- Fair per-round coins for rerolls
    reset_hand_on_rematch = true,   -- Prevent leftover hand snowballs across rounds
    -- Backward-compatible stage/HP aliases
    target_stage = 4,               -- DA_GameLevel_04 (Endgame Stage 4, full 16 Femme rules)
    target_goddess_max_alcohol = 108,
    round_starting_coins = 300,
    -- Canonical live-verified Soul IDs (UBCS_SoulSubsystem, additive)
    virtue_soul_ids = {
        "SOULS_UNIQUE_CHARITY01",
        "SOULS_UNIQUE_COURAGE01",
        "SOULS_UNIQUE_FAITH01",
        "SOULS_UNIQUE_HOPE01",
        "SOULS_UNIQUE_JUSTICE01",
        "SOULS_UNIQUE_ORDER01",
        "SOULS_UNIQUE_PRUDENCE01",
    },
    gold_silver_soul_ids = {
        "SOULS_SPECIAL_SILVER01",
        "SOULS_SPECIAL_GOLD01",
    },
    common_temp_soul_ids = {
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
    },
    -- Delay (ms) after Bust/GameOver before triggering zero-reload Atomic Table Rematch (only used when fast_forward=true)
    rematch_delay_ms = 1200,
    -- Minimum cooldown (s) between consecutive atomic rematches
    rematch_cooldown_s = 3.0,
    -- Delay (ms) before auto-confirming non-duel transition screens (fast_forward=true ONLY)
    auto_confirm_delay_ms = 320,
    -- Periodic sweeper cadence (s) for fast-forwarding cutscenes / WaitNext / SoulResult / SkipButton
    sweeper_interval_s = 0.35,
    -- Watchdog delay (ms) to force-launch GA_MainGameState_Start_C if Start(false) didn't activate it
    start_fallback_delay_ms = 600,
    -- Remove WB_Choise hands / 挑战加成 panels left on screen with no active owner ability (overlapping rematches)
    sweep_orphan_widgets = true,
    -- Seconds a widget must stay ownerless before removal (never cuts native FadeOut animations)
    orphan_widget_grace_s = 2.0,
}

config.hotkeys = {
    -- Opt-in AI Fast-Forward toggle (default F6; disabled by default during human play)
    toggle_fast_forward = "F6",
    -- Legacy alias kept for compatibility
    toggle_pure_battle = "F6",
    -- Global AI takeover pause/resume (matches docs/protocol.md default "F8")
    toggle_all_pause = "F8",
    -- Per-seat AI takeover pause/resume
    toggle_player_pause = "F9",
    toggle_goddess_pause = "F10",
    -- Open the in-game chat line (CJK IME-safe EditableTextBox; tabletop only)
    toggle_chat_input = "T",
    -- Cycle the chat target_seat ("all" -> "goddess" -> "player")
    cycle_chat_target = "F7",
    -- Open/close the "AI 对局设置" page anywhere (set to false to disable the binding).
    -- (Replaces the removed corner-pin key; a legacy string `toggle_corner_pin` is still honoured.)
    toggle_ai_settings_page = "F5",
    -- Close the top-most settings page (only acts while a page is open; false disables)
    close_settings_page = "ESCAPE",
    -- Minimum seconds between repeated key triggers (debounce)
    debounce_s = 0.25,
}

config.ui = {
    -- Z-order for injected host UUserWidget (above Title Screen & MainGame HUD)
    overlay_z_order = 995,
    -- Default target seat for human trash-talk messages ("all" | "player" | "goddess")
    default_chat_target = "all",
    -- Auto-hide duration (seconds) for fallback HUD dialogue banner
    fallback_dialogue_duration_s = 6.0,
    -- Input lock reason tag registered with UBCS_InputLockSubsystem while the chat line is open
    input_lock_reason = "TipsyMCP_Chat",
    chat_input_lock_max_s = 30.0,        -- MaxSeconds cap so a leaked lock self-expires

    -- Settings pages ("AI 对局设置" + "纯对战"): modal, centred, dim full-screen backdrop only while open.
    -- Reachable from the Title menu, the in-match Esc game menu and hotkey F5. There is no always-on bar.
    settings_page_z_order = 997,
    pure_battle_page_z_order = 998,
    modal_input_lock_reason = "TipsyMCP_Settings",
    modal_input_lock_max_s = 120.0,
    -- Inject 「AI 对局设置」 into the native Esc game menu (clone of its SettingButton)
    game_menu_entry = true,
    -- Class names probed (FindFirstOf, throttled 0.5 s, only while the menu is reported open)
    game_menu_widget_classes = { "WB_GameMenu_C", "BCS_GameMenuWidget" },
    -- After inserting our entry right after 设置, shrink the stack's top/bottom paddings proportionally so the
    -- total height is unchanged (keeps it clear of the native 返回 button)
    game_menu_compress_padding = true,
    -- Native-style page buttons (返回 / 开始对战 / 应用并重开对局) are clones of this Blueprint class
    native_button_class_path = "/Game/Bacchus/Art/UI/UINav/WB_UINavButton_UseImage.WB_UINavButton_UseImage_C",
    -- Optional size overrides for those clones ("In Width/Height Override"); nil keeps the class defaults
    page_button_width = nil,
    page_button_height = nil,
    -- Prefix AI dialogue lines with speaker label when using fallback subtitle (off since the immersion redesign;
    -- kept so it can be switched back on)
    show_speaker_prefix_on_fallback = false,
    -- Auto-fade duration passed to UBCS_DialogueSubsystem:SetDialogueVisible
    dialogue_fade_in_s = 0.2,

    -- T2: goddess lines queued while native script / WaitNext / native voice is busy
    goddess_line_max_queue_s = 4.0,      -- drop queued lines older than this (seconds)
    goddess_line_max_queue_len = 2,      -- queue capacity (oldest dropped first)

    -- T4: Darling first-person subtitle (bottom-left, shares the chat input slot)
    player_line_chars_per_s = 30,        -- typewriter speed (UTF-8 characters per second)
    player_line_max_width_px = 760,      -- wrap width; text beyond ~2 lines is truncated with "…"
    player_line_anchor_y = 0.90,         -- canvas Y anchor (0.86–0.92) if it overlaps the native goddess box
    echo_human_chat = true,              -- echo submitted human trash-talk as a Darling line

    -- T5: Hell Mode ambient peek hint (narrative, no character names; never repeats the same line twice)
    peek_hint_hold_s = 2.5,              -- hold between 0.25 s fade-in and 0.6 s fade-out
    peek_hint_lines_shuffle = {
        "她的指尖在杯沿停了一瞬。",
        "她垂下眼，像是在听杯里的声音。",
        "洗牌的手还没收回，她已经笑了。",
    },
    peek_hint_lines_other = {
        "她凝视着剩下的酒杯，若有所思。",
        "她轻轻嗅了嗅，眼神变得笃定。",
    },
    -- Optional non-verbal goddess voice ids (docs/voice_inventory.md, e.g. a soft giggle); empty = silent
    peek_hint_voice_ids = {},

    -- (T6 corner_idle_opacity / corner_autohide_s / show_status_pill were removed with the corner bar.)
    -- Native font reuse probe (copies WB_MainGame_DialogueText_C.TextBlock_1Line Font). UNVERIFIED on UE 5.8:
    -- FSlateFontInfo nested-struct marshaling may AV. Keep false until verified live (spec §4 / §6.2).
    use_native_font = false,
    native_font_probe_only = true,       -- when use_native_font=true, apply to the Darling subtitle ONLY
    -- One-shot debug log of the native goddess dialogue widget slot/geometry when first found in a match
    log_native_dialogue_geometry = true,
}

-- Directive system v2.0 (这杯我敢留 + 催眠王牌卡 + 吧台交易 + 爽感数值微调)
-- docs/directive_system_design.md §9 (authoritative); consumed by Scripts/directives.lua.
-- Missing keys fall back to directives.DEFAULTS, so this section may be trimmed safely.
config.directives = {
    enabled = true,

    dare = {
        spoilsport_chance = 0.30,
        enabled = true,                        -- A/B/C 各 1 次普通机会，「吻我」额外给 1 次主动机会
    },

    hypnosis = {
        enabled = true,
        max_held = 1,
        max_casts_per_deal = 1,                -- 按真实发酒轮计
        consume_on_cast = true,
        grant_command_token = false,           -- 成功当场四选一，不留跨回合令牌

        acquire_on_drink = { DA_Drink_0070 = 0.75 },
        pity_after_cheers = 4,      -- 手里没有催眠时，每 4 次干杯保底 1 张
        min_alcohol = 8,
        brain_fog_extra_min_alcohol = 20,
        pay_current_trick_tax = true,

        success_by_stage = { A = 0.55, B = 0.65, C = 0.80 },
        chance_delta_success = -0.10,
        chance_delta_failure =  0.10,
        min_chance = 0.30,
        max_chance = 0.90,
        reset_chance_on_stage_change = true,
        immune_turns = 0,                      -- 取消免疫，失败仅吃 1 张烂醉
        fail_bad_buzz_card = "DA_SkillItemV2_0201",
        fail_bad_buzz_count = 1,

        glass_order_conflicts = {
            "DA_SkillItemV2_0002",             -- 双杯双饮
            "DA_SkillItemV2_0005",             -- 错乱之钟
            "DA_SkillItemV2_0006",             -- 碎杯破局
        },
        goddess_first = {
            reveal_drink_on_lock = true,
        },
        force_glass = {
            max_positive_gain_ratio = 0.30,
            round_cap_down = true,
            settle_at_normal_cheers = true,
        },
        kiss_sync = {
            max_uses_per_match = 1,
            leave_headroom = 1,                -- 被拉高一方最多到 上限 - 1
            counts_as_drink = false,
        },
        no_drink_taunt = {
            reward_coins_if_player_survives = 200,
            multiply_reward_coins = false,
            fill_rule_gauge = true,
            proposal_count = 1,
            rage_deals = 1,
            remove_one_free_drink_reroll = true,
            grant_extra_peek = false,
            block_pukey_kiss = true,
        },
        dialogue_only = {
            guaranteed_cast = false,
            apply_normal_chance_delta = true,
            exact_line_max_chars = 20,
            tone_reply_count = 1,
            fallback_exact_line = true,
            ends_card_phase = false,
        },
        debug_grant_hotkey = nil,              -- e.g. "F11" (F6 is taken by fast-forward); nil = off
    },

    deal = {
        enabled = true,
        allowed_kinds = { "dialogue", "dare", "no_peek" }, -- 首版绝不卖指定杯位/指定梵诡
        min_price = 10,
        max_offers_per_deal = 1,
        max_accepted_per_match = 2,
        response_timeout_s = 20,
        counter_timeout_s = 15,
    },

    balance = {
        hard_goddess_min_gain = {
            enabled = true,
            light_ratio = 0.01,                -- +1 淡酒：252 血至少 +3
            heavy_ratio = 0.03,                -- +5/+9 烈酒：252 血至少 +8
        },
        check_extra_reveal = {
            enabled = true,
            chances = { 0.0, 0.20, 0.35, 0.50 }, -- Lv.1 / Lv.2 / Lv.3 / Lv.MAX
        },
        rule_reroll_duplicate_refund = {
            enabled = true,
            refund_ratio = 0.60,               -- 重复主规则退还 60% 向下取整
        },
    },

    hotkeys = { hypnosis = "H", deal = "B" },
    card_texture = "assets/hypnosis_card.png",
    line_blocklist = {},                       -- 女神永远不会被逼说出的词（用户自填）
}

config.logging = {
    prefix = "[TipsyGoddessMCP]",
    -- Verbose debug logs for IPC ticks and hook invocations
    debug = false,
    -- Log every Blueprint ability hook firing (diagnostic probe logging)
    trace_hooks = true,
}

-- Verified /Game/Bacchus cooked asset paths from docs/reflection/game_api_map.md
config.assets = {
    game_mode = "/Game/Bacchus/Gameplay/System/BP_GameMode_MainGame.BP_GameMode_MainGame_C",
    main_game_director = "/Game/Bacchus/Gameplay/MainGame/BP_MainGameDirector.BP_MainGameDirector_C",
    glass_bp = "/Game/Bacchus/Gameplay/Prop/Glass/BP_Glass.BP_Glass_C",

    -- Core decision state abilities (MainGameDirector.AbilitySystem)
    state_abilities = {
        select_glass_player = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_SelectGlassPlayer.GA_MainGameState_SelectGlassPlayer_C",
        select_trick_card = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_SelectTrickCard.GA_MainGameState_SelectTrickCard_C",
        choose_skill_item = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_ChoiseSkillItem.GA_MainGameState_ChoiseSkillItem_C",
        suggest_change_rules = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_SuggestChangeRules.GA_MainGameState_SuggestChangeRules_C",
        select_glass_bartender = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_SelectGlassBartender.GA_MainGameState_SelectGlassBartender_C",
    },

    -- Character-level Goddess abilities (Bartender.AbilitySystem)
    goddess_abilities = {
        select_glass = "/Game/Bacchus/Gameplay/Character/Fam/Ability/GA_Fam_SelectGlass.GA_Fam_SelectGlass_C",
        wait_player_action = "/Game/Bacchus/Gameplay/Character/Fam/Ability/GA_Fam_WaitPlayerAction.GA_Fam_WaitPlayerAction_C",
    },

    -- Lifecycle observer state abilities (phase transitions & delta events)
    lifecycle_abilities = {
        start = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_Start.GA_MainGameState_Start_C",
        draw_card = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_DrawCard.GA_MainGameState_DrawCard_C",
        play_drink_to_board = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_PlayDrinkToBoard.GA_MainGameState_PlayDrinkToBoard_C",
        shuffle_drinks = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_ShuffleDrinksOnBoard.GA_MainGameState_ShuffleDrinksOnBoard_C",
        selected_glass_both = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_SelectedGlassBoth.GA_MainGameState_SelectedGlassBoth_C",
        first_cheers = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_1stCheers.GA_MainGameState_1stCheers_C",
        cheer = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_Cheer.GA_MainGameState_Cheer_C",
        coin_flip = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_CoinFlip.GA_MainGameState_CoinFlip_C",
        reduce_alcohol = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_ReduceAlcohol.GA_MainGameState_ReduceAlcohol_C",
        bust_player = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_BustPlayer.GA_MainGameState_BustPlayer_C",
        bust_bartender = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_BustBartender.GA_MainGameState_BustBartender_C",
        bust_both = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_BustBoth.GA_MainGameState_BustBoth_C",
        game_over = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_GameOver.GA_MainGameState_GameOver_C",
    },

    -- Target-glass trick sub-abilities (verified live paths & exact commit functions from docs/reflection/game_api_map.md §2.3)
    trick_glass_target_abilities = {
        {
            path = "/Game/Bacchus/Gameplay/MainGame/SkillItem/Skill/Ability/GA_SkillEffect_SelectGlass_CheckGlassAlcohol.GA_SkillEffect_SelectGlass_CheckGlassAlcohol_C",
            commit_fn = "OnSelected",
            requires_unopened = true,
        },
        {
            path = "/Game/Bacchus/Gameplay/MainGame/SkillItem/Skill/Ability/GA_SkillEffect_SelectGlass_MultiplyAlcohol.GA_SkillEffect_SelectGlass_MultiplyAlcohol_C",
            commit_fn = "OnSelectedGlass",
            requires_unopened = false,
        },
        {
            path = "/Game/Bacchus/Gameplay/MainGame/SkillItem/Skill/Ability/GA_SkillEffect_SelectGlass_RemoveGlass.GA_SkillEffect_SelectGlass_RemoveGlass_C",
            commit_fn = "OnSelected",
            requires_unopened = false,
            ends_player_turn = true,
        },
        {
            path = "/Game/Bacchus/Gameplay/MainGame/SkillItem/Skill/Ability/GA_SkillEffect_SelectGlass_ChangeDrinkByCoinflip.GA_SkillEffect_SelectGlass_ChangeDrinkByCoinflip_C",
            commit_fn = "OnSelected",
            coinflip_prop = "WB CoinFlip",
            requires_unopened = false,
        },
    },

    -- Localization ULocalizeTextData assets
    localize_text_assets = {
        "/Game/Bacchus/Text/DA_LocalizeTextData_Trick.DA_LocalizeTextData_Trick",
        "/Game/Bacchus/Text/DA_LocalizeTextData_FamRule.DA_LocalizeTextData_FamRule",
        "/Game/Bacchus/Text/DA_LocalizeTextData_SoulsSkill.DA_LocalizeTextData_SoulsSkill",
        "/Game/Bacchus/Text/DA_LocalizeTextData_Drink.DA_LocalizeTextData_Drink",
        "/Game/Bacchus/Text/DA_LocalizeTextData_Battle.DA_LocalizeTextData_Battle",
    },
}

-- Live-verified Blueprint & C++ hook configuration (verified against UE 5.8 CL-58902052 via BacchusProbe).
config.probe_overrides = {
    -- Strategy for pausing Goddess native AI turn:
    -- "cancel_and_reactivate": cancels ability activation while temporarily guarding NextStateAbilityClass
    --   and TransitionToNextState, then re-activates the ability when MCP responds (or on fallback/release).
    goddess_hold_strategy = "cancel_and_reactivate",
    -- Guard NextStateAbilityClass & TransitionToNextState during intentional Goddess hold-cancel
    guard_next_state_on_cancel = true,
    -- Primary single-parameter Goddess glass commit pre-hook (verified live in GA_Fam_SelectGlass_C)
    fam_select_glass_commit_fn = "/Game/Bacchus/Gameplay/Character/Fam/Ability/GA_Fam_SelectGlass.GA_Fam_SelectGlass_C:Select",
    -- Secondary belt-and-suspenders C++ algorithm post-hook
    bartender_select_glass_fn = "/Script/Bacchus.BCS_BartenderSelectGlassAlgorithmDataAsset:SelectGlass",
    -- Goddess rule proposal Blueprint & C++ override hooks (verified live)
    suggest_rule_bp_fn = "/Game/Bacchus/Gameplay/MainGame/State/GA_MainGameState_SuggestChangeRules.GA_MainGameState_SuggestChangeRules_C:Suggest Rule",
    select_random_fam_skill_fn = "/Script/Bacchus.BCS_MainGameSubsystem:SelectRandomFamSkillItem",
    transition_to_next_state_fn = "/Script/Bacchus.BCS_MainGameStateAbility:TransitionToNextState",
    notify_trick_used_fn = "/Script/Bacchus.BCS_MainGameSubsystem:NotifyTrickUsed",
    -- Exact live-verified Blueprint function/property spellings (preserving original typos/spaces!)
    bp_symbols = {
        skip_trick_to_glass_fn = "On Battle Start",
        run_skill_item_fn      = "Run Skill Item V2",
        select_trick_card_fn   = "OnSelected_Card",
        player_glass_confirm_fn = "OnGlassSelected",
        rule_accept_fn         = "Accept",
        rule_change_fn         = "Change",
        rule_fam_skill_prop    = "Fam Skill Data",
        rule_wb_choise_prop    = "WB_Choise",
        skill_options_prop     = "SkillItem Optionss", -- exact double 'ss' in GA_MainGameState_ChoiseSkillItem_C
        draw_card_datas_prop   = "Skill Item Datas",
        draw_card_select_fn    = "On Drawed",
        bartender_random_fn    = "Random Choice ",     -- exact trailing space in GA_MainGameState_SelectGlassBartender_C
    },
    -- Candidate widget class names for skill item choice selection
    skill_item_choice_widgets = {
        "WB_MainGame_SelectSkillItem_C",
        "WB_MainGame_DrawCard_C",
        "WB_MainGame_SkillCard_C",
    },
    -- Candidate widget class names for rule proposal response
    rule_response_widgets = {
        "WB_Choise_C",
        "BCS_ChoiceListWidget",
    },
    -- Delay (ms) before automatically selecting target_glass after a targeted trick sub-ability activates
    -- (gives MultiplyAlcohol / ChangeDrinkByCoinflip's intro WaitDelay & UI animations time to play cleanly at 1x)
    trick_target_glass_delay_ms = 750,
    trick_target_glass_delay_ff_ms = 350,
    -- Delay (ms) before committing pending player glass after triggering "On Battle Start" from SelectTrickCard
    player_glass_after_battle_start_delay_ms = 850,
    player_glass_after_battle_start_delay_ff_ms = 100,
}

return config
