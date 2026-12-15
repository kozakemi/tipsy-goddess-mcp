"""Pure Battle and save restoration regressions. All saves use a temporary directory."""
from __future__ import annotations

import json
import sys
import tempfile
import time
from pathlib import Path

MOD_DIR = Path(__file__).resolve().parent
if str(MOD_DIR.parent.parent) not in sys.path:
    sys.path.insert(0, str(MOD_DIR.parent.parent))


def run_save_guard_suite(lua) -> None:
    from mcp_server.protocol import RawStateSnapshot

    with tempfile.TemporaryDirectory(prefix="tipsy_true_pb_") as tmp4:
        tmp4_path = Path(tmp4)
        tmp4_posix = str(tmp4_path).replace("\\", "/")
        fake_sav_path = tmp4_path / "GameData.sav"
        fake_guard_dir = tmp4_path / "save_guard"
        fake_guard_dir.mkdir(parents=True, exist_ok=True)
        pristine_sav_bytes = b"GVAS_PRISTINE_USER_SAVE_LV1_STAGE1_DATA_0123456789"
        fake_sav_path.write_bytes(pristine_sav_bytes)
        fake_sav_lua = str(fake_sav_path).replace("\\", "/")
        fake_guard_dir_lua = str(fake_guard_dir).replace("\\", "/")
        now4 = time.time()
        run_pb = lua.eval(
            f"""
            function()
                local cfg = require("config")
                cfg.ipc.dir = "{tmp4_posix}"
                cfg.pure_battle.save_guard_disk_path = "{fake_sav_lua}"
                cfg.pure_battle.save_guard_dir = "{fake_guard_dir_lua}"
                local ipc_mod = require("ipc")
                local sr_mod = require("state_reader")
                local ae_mod = require("action_executor")
                local pb_ui_mod = require("pure_battle_ui")
                local json = require("json")

                local function arr(items)
                    local t = {{}}
                    for i, v in ipairs(items) do t[i] = v end
                    function t:ForEach(fn) for i, v in ipairs(self) do fn(i, v) end end
                    return t
                end
                local function ftxt(s) return {{ ToString = function() return s end }} end
                local function fnm(s) return {{ ToString = function() return s end }} end
                local function name_arr(names)
                    local items = {{}}
                    for i, n in ipairs(names) do items[i] = fnm(n) end
                    local t = arr(items)
                    function t:Empty() for i = #self, 1, -1 do self[i] = nil end end
                    return t
                end
                local function fname_s(fname)
                    return type(fname) == "table" and fname.ToString and fname:ToString() or tostring(fname)
                end

                -- Track every mutation so we can prove Story Mode = 0 mutations and AsyncSaveData = 0 calls!
                local async_save_calls = 0
                local unlocked_drinks = {{}}
                local skill_ranks = {{}}
                local acquired_souls = {{ SOULS_UNIQUE_PRIDE01 = 1 }}
                local pending_temp_souls = {{ "SOULS_COMMON_MISER01" }}
                local active_round_souls = {{}}
                local disable_auto_advance = false
                local current_game_level = 1
                local current_round_idx = 0
                local current_player_level = 1
                local current_lp = 3
                local current_coins = 50
                local difficulty_val = 0

                local STAGE4_ROUNDS = {{ {{ FamAlcoholMax = 108 }}, {{ FamAlcoholMax = 138 }}, {{ FamAlcoholMax = 168 }} }}
                local STAGE5_ROUNDS = {{
                    {{ FamAlcoholMax = 48 }}, {{ FamAlcoholMax = 78 }}, {{ FamAlcoholMax = 108 }},
                    {{ FamAlcoholMax = 126 }}, {{ FamAlcoholMax = 144 }}, {{ FamAlcoholMax = 168 }},
                }}

                local VIRTUE_SET = {{
                    SOULS_UNIQUE_CHARITY01 = true, SOULS_UNIQUE_COURAGE01 = true,
                    SOULS_UNIQUE_FAITH01 = true, SOULS_UNIQUE_HOPE01 = true,
                    SOULS_UNIQUE_JUSTICE01 = true, SOULS_UNIQUE_ORDER01 = true,
                    SOULS_UNIQUE_PRUDENCE01 = true,
                }}
                local GS_SET = {{ SOULS_SPECIAL_SILVER01 = true, SOULS_SPECIAL_GOLD01 = true }}

                local soul_sub = {{
                    IsValid = function() return true end,
                    PendingNextRoundSoulIDs = arr({{ fnm("SOULS_COMMON_MISER01") }}),
                    OwnedKeyItemIDs = name_arr({{ "KEY_GOLD", "KEY_SILVER" }}),
                    EverAcquiredKeyItemIDs = name_arr({{ "KEY_SILVER", "KEY_GOLD" }}),
                    KeyItemsReturnedThisWin = name_arr({{}}),
                    KeyItemsSpitThisWin = name_arr({{}}),
                    RecentAcquiredSoulIDs = name_arr({{ "SOULS_UNIQUE_LUST01", "SOULS_UNIQUE_ENVY01" }}),
                    SetDisableAutoLevelAdvance = function(_, v) disable_auto_advance = (v == true) end,
                    HasKeyItem = function(self, fname)
                        local want = fname_s(fname)
                        for _, k in ipairs(self.OwnedKeyItemIDs) do
                            if fname_s(k) == want then return true end
                        end
                        return false
                    end,
                    GrantKeyItem = function(self, fname)
                        self.OwnedKeyItemIDs[#self.OwnedKeyItemIDs + 1] = fnm(fname_s(fname))
                    end,
                    DebugClearAll = function(self)
                        acquired_souls = {{}}
                        pending_temp_souls = {{}}
                        active_round_souls = {{}}
                        -- Native DebugClearAll also wipes key items & the recent-soul list
                        self.OwnedKeyItemIDs:Empty()
                        self.EverAcquiredKeyItemIDs:Empty()
                        self.RecentAcquiredSoulIDs:Empty()
                    end,
                    AcquireSoul = function(_, fname)
                        local sid = type(fname) == "table" and fname.ToString and fname:ToString() or tostring(fname)
                        acquired_souls[sid] = (acquired_souls[sid] or 0) + 1
                        if sid:sub(1, 13) == "SOULS_COMMON_" then
                            pending_temp_souls[#pending_temp_souls + 1] = sid
                        end
                    end,
                    GetPassiveAlcoholMaxBonus = function()
                        local b = 0
                        for sid in pairs(acquired_souls) do
                            if VIRTUE_SET[sid] then b = b + 5 end
                        end
                        return b
                    end,
                    GetRoundAlcoholMaxBonus = function()
                        local b = 0
                        for _, sid in ipairs(active_round_souls) do
                            if sid == "SOULS_COMMON_DRUNKARD01" then b = b + 6 end
                        end
                        return b
                    end,
                    GetHandLimitBonus = function()
                        local b = 0
                        for sid in pairs(acquired_souls) do
                            if GS_SET[sid] then b = b + 1 end
                        end
                        return b
                    end,
                    GetAllSouls = function()
                        local list = {{}}
                        for sid in pairs(acquired_souls) do
                            list[#list + 1] = {{
                                IsValid = function() return true end,
                                SoulID = fnm(sid),
                                SoulName = ftxt(sid),
                                DescriptionMain = ftxt(""),
                                DescriptionSub = ftxt(""),
                                GetFName = function() return fnm(sid) end,
                            }}
                        end
                        return arr(list)
                    end,
                    IsSoulAcquired = function(_, fname)
                        local sid = type(fname) == "table" and fname.ToString and fname:ToString() or tostring(fname)
                        return (acquired_souls[sid] or 0) > 0
                    end,
                    GetSoulAcquiredCount = function(_, fname)
                        local sid = type(fname) == "table" and fname.ToString and fname:ToString() or tostring(fname)
                        return acquired_souls[sid] or 0
                    end,
                }}

                local card1 = {{
                    IsValid = function() return true end,
                    SkillItemID = 1,
                    ItemName = ftxt("查验"),
                    RequiredAlcohol = 37,
                    bCanSelect = true,
                    bRequiresUnopenedGlass = true,
                    GetFName = function() return fnm("DA_SkillItemV2_0001") end,
                }}
                local card2 = {{
                    IsValid = function() return true end,
                    SkillItemID = 4,
                    ItemName = ftxt("恶魔的祝福"),
                    RequiredAlcohol = 46,
                    bCanSelect = true,
                    bRequiresUnopenedGlass = false,
                    GetFName = function() return fnm("DA_SkillItemV2_0004") end,
                }}

                local p_status = {{
                    IsValid = function() return true end,
                    AlcoholCurrent = 0, AlcoholMax = 15, DefaultAlcoholMax = 15, bBusted = false,
                    Reset = function(s) s.AlcoholCurrent = 0; s.bBusted = false end,
                    SetAlcoholMax = function(s, v) s.AlcoholMax = math.floor(v) end,
                }}
                local b_status = {{
                    IsValid = function() return true end,
                    AlcoholCurrent = 0, AlcoholMax = 6, DefaultAlcoholMax = 6, bBusted = false,
                    Reset = function(s) s.AlcoholCurrent = 0; s.bBusted = false end,
                    SetAlcoholMax = function(s, v) s.AlcoholMax = math.floor(v) end,
                }}

                local prog_sub = {{
                    IsValid = function() return true end,
                    PersistentAlcoholMaxBonus = -3, -- simulate leftover 冷静 penalty
                    CurrentAlcoholMax = 15, BaseHandLimit = 2, CurrentRunAlcoholConsumed = 7,
                    SaveData = {{ IsValid = function() return true end, AlcoholMax = 15,
                        PersistentAlcoholMaxBonus = -3, RunAlcoholConsumed = 7, CurrentSkillItemIDs = name_arr({{}}) }},
                    RestoreCurrentSkillItemsFromSaveData = function(s)
                        s.restored_card = s.SaveData.CurrentSkillItemIDs[1]
                    end,
                    Difficulty = 0,
                    IsSaving = function() return false end,
                    AsyncSaveData = function() async_save_calls = async_save_calls + 1 end,
                    GetMaxPlayerLevel = function() return 20 end,
                    SetPlayerLevel = function(_, v) current_player_level = v end,
                    GetPlayerLevel = function() return current_player_level end,
                    GetBaseAlcoholMax = function(s) return s.CurrentAlcoholMax end,
                    GetAlcoholMax = function(s)
                        local base = s:GetBaseAlcoholMax()
                        local total = base + (s.PersistentAlcoholMaxBonus or 0) + soul_sub:GetPassiveAlcoholMaxBonus() + soul_sub:GetRoundAlcoholMaxBonus()
                        return math.min(99, total)
                    end,
                    GetHandLimit = function(s)
                        return s.BaseHandLimit + soul_sub:GetHandLimitBonus()
                    end,
                    GetInitialActiveTrickCount = function()
                        local base = (current_player_level == 20) and 2 or 0
                        for _, sid in ipairs(active_round_souls) do
                            if sid == "SOULS_COMMON_BLESSED01" then base = base + 1 end
                        end
                        return base
                    end,
                    GetDifficulty = function(s) return s.Difficulty end,
                    GetMaxGameLevel = function() return 5 end,
                    GetCurrentGameLevel = function() return current_game_level end,
                    SetCurrentGameLevel = function(_, v) current_game_level = v end,
                    GetCurrentRoundIndex = function() return current_round_idx end,
                    SetCurrentRoundIndex = function(_, idx) current_round_idx = idx end,
                    GetGameLevelData = function(_, lvl)
                        local rds = (lvl == 5) and STAGE5_ROUNDS or STAGE4_ROUNDS
                        return {{ IsValid = function() return true end, Rounds = arr(rds) }}
                    end,
                    IsDrinkUnlocked = function(_, da) return unlocked_drinks[da._path] == true end,
                    UnlockDrink = function(_, da) unlocked_drinks[da._path] = true end,
                    LockDrink = function(_, da) unlocked_drinks[da._path] = nil end,
                    SetSkillRank = function(_, id, rank) skill_ranks[id] = rank end,
                    GetSkillRank = function(_, id) return skill_ranks[id] or 0 end,
                    GetSkillRankByAsset = function(_, a) return skill_ranks[a.SkillItemID] or 0 end,
                    HandleSoulModifiersChanged = function() end,
                    RefreshEffectiveAlcoholMax = function() end,
                    GetLP = function() return current_lp end,
                    SetLP = function(_, lp) current_lp = lp end,
                    GetMaxLP = function() return 3 end,
                    ResetLP = function() current_lp = 3 end,
                    SetCoin = function(_, c) current_coins = c end,
                    GetCoin = function() return current_coins end,
                    ResetCurrentSkillItemsToInitial = function() end,
                    GetCurrentSkillItems = function() return arr({{ card1, card2 }}) end,
                    ClearCurrentSkillItems = function() end,
                    AddCurrentSkillItemAllowOverLimit = function() end,
                }}

                local main_game = {{
                    IsValid = function() return true end,
                    bIsGamePhase = true,
                    IsInGamePhase = function() return true end,
                    GetCurrentRoundNumber = function() return current_round_idx + 1 end,
                    CurrentTurn = 1,
                    Player = {{ IsValid = function() return true end, DrinkerStatus = p_status, Reset = function() end }},
                    Bartender = {{ IsValid = function() return true end, DrinkerStatus = b_status, Reset = function() end }},
                    GlassPlacementHandler = {{ IsValid = function() return true end, GlassesOnBoard = arr({{}}), Reset = function() end }},
                    GetCurrentFamAlcoholMax = function()
                        local rds = (current_game_level == 5) and STAGE5_ROUNDS or STAGE4_ROUNDS
                        local base = (rds[current_round_idx + 1] and rds[current_round_idx + 1].FamAlcoholMax) or 108
                        local mult = (prog_sub:GetDifficulty() == 1) and 1.5 or 1.0
                        return math.floor(base * mult + 0.5)
                    end,
                    ResetCurrentTurn = function() end,
                    ResetFamRuleGauge = function() end,
                    ClearAllSkillItemSeals = function() end,
                    ClearAllSkillItemFaceDown = function() end,
                    End = function() end,
                    Reset = function() end,
                    Start = function(mg, _bEv)
                        -- Simulate native C++ Start(false): promote PendingNextRoundSoulIDs -> ActiveRoundTotals,
                        -- init Bartender from GetCurrentFamAlcoholMax() and Player from prog:GetAlcoholMax()!
                        active_round_souls = {{}}
                        for i, sid in ipairs(pending_temp_souls) do active_round_souls[i] = sid end
                        pending_temp_souls = {{}}
                        b_status:SetAlcoholMax(mg:GetCurrentFamAlcoholMax())
                        p_status:SetAlcoholMax(prog_sub:GetAlcoholMax())
                        return true
                    end,
                }}

                local prev_find_first = FindFirstOf
                local prev_find_all = FindAllOf
                local prev_static_find = StaticFindObject
                local prev_load_asset = LoadAsset
                local fades_stopped, world_visible = 0, false
                local camera = {{
                    IsValid = function() return true end,
                    StopCameraFade = function() fades_stopped = fades_stopped + 1 end,
                }}
                local pc = {{ IsValid = function() return true end, PlayerCameraManager = camera }}
                FindFirstOf = function(cls)
                    if cls == "BP_PlayerController_MainGame_C" then return pc end
                    if cls == "BCS_MainGameSubsystem" then return main_game end
                    if cls == "BCS_PlayerProgressSubsystem" then return prog_sub end
                    if cls == "BCS_SoulSubsystem" then return soul_sub end
                    return nil
                end
                FindAllOf = function() return {{}} end
                StaticFindObject = function(path)
                    if path == "/Script/Engine.Default__GameplayStatics" then
                        return {{
                            IsValid = function() return true end,
                            GetEnableWorldRendering = function() return world_visible end,
                            SetEnableWorldRendering = function(_, owner, v)
                                assert(owner == pc)
                                world_visible = v
                            end,
                        }}
                    end
                    if type(path) == "string" and path:find("DA_Drink_", 1, true) then
                        return {{ IsValid = function() return true end, _path = path }}
                    end
                    return nil
                end
                LoadAsset = StaticFindObject

                local ipc_client = ipc_mod.new(cfg, {{}})
                local reader = sr_mod.new(cfg)
                local ex = ae_mod.new(cfg, ipc_client, reader, nil)
                local pb_ui = pb_ui_mod.new(cfg, ipc_client, ex)

                local R = {{}}

                -- A. Story Mode (pure_battle_mode == false): ZERO mutation!
                ipc_client.control_pure_battle_mode = false
                ipc_client.pure_battle_override = false
                local story_apply = ex:apply_pure_battle_endgame_stage(main_game)
                local story_rematch = ex:execute_pure_battle_rematch("story_test")
                R.story_apply = story_apply
                R.story_rematch = story_rematch
                R.story_plvl = current_player_level
                R.story_stage = current_game_level
                R.story_rank1 = skill_ranks[1] or -1
                R.story_save_calls = async_save_calls

                -- Read Story snapshot with 0-based skill rank 0 -> rank=1, "Lv.1"
                local snap_story = reader:read_snapshot(ex:get_runtime_context(), false)
                R.story_card1_rank = snap_story.player.hand[1].rank
                R.story_card1_desc = snap_story.player.hand[1].description
                R.story_diff = snap_story.game.difficulty

                -- Native Continue can autosave and clear the hand before the world comes up.
                prog_sub.SaveData.CurrentSkillItemIDs[1] = 6
                assert(ex:begin_pure_battle_disk_guard())
                local loading_save = assert(io.open("{fake_sav_lua}", "wb"))
                loading_save:write("TRANSIENT_CONTINUE_AUTOSAVE")
                loading_save:close()
                prog_sub.SaveData.CurrentSkillItemIDs:Empty()
                prog_sub.SaveData.AlcoholMax = 30
                prog_sub.SaveData.RunAlcoholConsumed = 60

                -- B. Pure Battle Fixed Normal + Virtue(3) + Gold/Silver(2) + 4 temp_souls (clamped to 3!)
                ipc_client:set_ui_settings({{
                    pure_battle_mode = true,
                    pure_battle = {{
                        difficulty = "normal",
                        goddess_hp_mode = "fixed",
                        goddess_fixed_hp = 78,
                        virtue_souls_count = 3,
                        gold_silver_souls_count = 2,
                        temp_souls = {{
                            "SOULS_COMMON_DRUNKARD01",
                            "SOULS_COMMON_BLESSED01",
                            "SOULS_COMMON_MISER01",
                            "SOULS_COMMON_REJECTION01", -- 4th MUST be dropped (max 3)!
                        }},
                        starting_coins = 300,
                    }},
                }})
                ex:execute_pure_battle_rematch("init_pure_battle", {{ reset_endless = true }})
                assert(fades_stopped == 0 and not world_visible, "do not clear the outgoing camera")
                local stop = camera.StopCameraFade
                camera.StopCameraFade = function() error("camera still changing") end
                ex:restore_pure_battle_view()
                assert(world_visible and fades_stopped == 0, "world rendering restored independently")
                camera.StopCameraFade = stop
                ex:set_phase("player_turn")
                ex:set_phase("player_select_glass")
                assert(fades_stopped == 1 and world_visible, "retry the failed transition, then leave later fades alone")
                ex:set_phase("round_settlement")
                R.pb_plvl = current_player_level
                R.pb_stage_fixed = current_game_level
                R.pb_disable_auto = disable_auto_advance
                R.pb_pmax = p_status.AlcoholMax -- 34 + 3*5 + 6 = 55
                R.pb_gmax_fixed78 = b_status.AlcoholMax -- 78 (overrides Stage 4 R1 108!)
                R.pb_hand_limit = prog_sub:GetHandLimit() -- 7 + 2 = 9
                R.pb_init_hand = prog_sub:GetInitialActiveTrickCount() -- 2 + 1 = 3
                R.pb_temp_count = #active_round_souls -- 3 (4th dropped!)
                local all_10_max = true
                for sid = 1, 10 do
                    if skill_ranks[sid] ~= 3 then all_10_max = false end
                end
                R.pb_all_10_max = all_10_max
                local drink_cnt = 0
                for _ in pairs(unlocked_drinks) do drink_cnt = drink_cnt + 1 end
                R.pb_unlocked_drinks = drink_cnt

                local snap_pb = reader:read_snapshot(ex:get_runtime_context(), false)
                R.pb_snap_json = json.encode(snap_pb)

                -- Rematch after win in Fixed mode keeps Goddess HP identical (78)
                ex:on_pure_battle_round_outcome("bartender_busted")
                ex:execute_pure_battle_rematch("bartender_busted")
                R.pb_gmax_fixed_after_win = b_status.AlcoholMax
                prog_sub.CurrentAlcoholMax = 10
                prog_sub.CurrentRunAlcoholConsumed = 99

                -- Reproduce the live Lv.14 save with cached 28/5 under the full Hell loadout.
                prog_sub.CurrentAlcoholMax, prog_sub.BaseHandLimit = 28, 5
                local full = {{ difficulty = "hard", goddess_fixed_hp = 168, goddess_hp_mode = "fixed",
                    virtue_souls_count = 7, gold_silver_souls_count = 2, temp_souls = {{}} }}
                local preview = setmetatable({{ cfg = cfg, draft = full }}, pb_ui_mod):describe_draft()
                ipc_client:set_ui_settings({{ pure_battle = full }})
                ex:execute_pure_battle_rematch("config_applied", {{ reset_endless = true }})
                local live = reader:read_snapshot(ex:get_runtime_context(), false)
                assert(live.player.max_alcohol == 69 and live.player.hand_limit == 9)
                assert(preview.virtue == "7 / 7 · 我方 " .. live.player.max_alcohol)
                assert(preview.gold_silver == "2 / 2 · 上限 " .. live.player.hand_limit .. " 张")
                assert(live.goddess.max_alcohol == 252)

                -- C. Pure Battle Fixed Hard (x1.5): 108 -> 162
                ipc_client:set_ui_settings({{
                    pure_battle = {{
                        difficulty = "hard",
                        goddess_hp_mode = "fixed",
                        goddess_fixed_hp = 108,
                        virtue_souls_count = 0,
                        gold_silver_souls_count = 0,
                        temp_souls = {{}},
                    }},
                }})
                ex:execute_pure_battle_rematch("config_applied", {{ reset_endless = true }})
                R.pb_hard_gmax = b_status.AlcoholMax -- 162
                R.pb_hard_pmax = p_status.AlcoholMax -- 34 (base Lv.20, 0 virtue, 0 temp)
                R.pb_hard_hand_limit = prog_sub:GetHandLimit() -- 7
                R.pb_hard_diff = prog_sub:GetDifficulty() -- 1

                -- D. Pure Battle Endless Stage 5 (Normal, start_hp=108 -> idx=2 [108]):
                --    Win advances idx 2->3 (126); Loss with LP=2 holds idx 3 & LP=2; GameOver resets idx->2 & LP->3!
                ipc_client:set_ui_settings({{
                    pure_battle = {{
                        difficulty = "normal",
                        goddess_hp_mode = "endless",
                        endless_start_hp = 108,
                        endless_start_round = 0,
                    }},
                }})
                ex:apply_pure_battle_config_now()
                R.endless_stage = current_game_level -- 5
                R.endless_r0_idx = current_round_idx -- 2 (108)
                R.endless_r0_hp = b_status.AlcoholMax -- 108

                -- Player wins -> advance to idx 3 (126)
                ex:on_pure_battle_round_outcome("bartender_busted")
                ex:execute_pure_battle_rematch("search_mode_intercepted")
                R.endless_r1_idx = current_round_idx -- 3
                R.endless_r1_hp = b_status.AlcoholMax -- 126

                -- Player loses with 2 candles left -> hold idx 3 & preserve candles=2
                current_lp = 2
                ex:on_pure_battle_round_outcome("player_busted")
                ex:execute_pure_battle_rematch("search_mode_intercepted")
                R.endless_loss_idx = current_round_idx -- still 3
                R.endless_loss_lp = current_lp -- still 2

                -- GameOver (candles=0) -> reset idx to 2 (108) & ResetLP to 3
                current_lp = 0
                ex:on_pure_battle_round_outcome("game_over")
                ex:execute_pure_battle_rematch("game_over")
                R.endless_go_idx = current_round_idx -- back to 2
                R.endless_go_hp = b_status.AlcoholMax -- back to 108
                R.endless_go_lp = current_lp -- restored to 3

                -- E. Pure Battle UI offline click flow (max 3 temp souls + apply)
                pb_ui:on_button_clicked("toggle")
                pb_ui:on_button_clicked("difficulty")
                pb_ui:on_button_clicked("virtue")
                pb_ui:on_button_clicked("gold_silver")
                pb_ui:on_button_clicked("temp:SOULS_COMMON_BLESSED01")
                pb_ui:on_button_clicked("temp:SOULS_COMMON_DRUNKARD01")
                pb_ui:on_button_clicked("temp:SOULS_COMMON_MISER01")
                pb_ui:on_button_clicked("temp:SOULS_COMMON_PRIDE05") -- 4th ignored
                R.ui_temp_cnt = #pb_ui.draft.temp_souls
                pb_ui:on_button_clicked("apply")
                local synced_pb = ipc_client:get_pure_battle_config()
                R.ui_applied_diff = synced_pb.difficulty
                R.ui_applied_virtue = synced_pb.virtue_souls_count
                R.ui_applied_gs = synced_pb.gold_silver_souls_count
                R.ui_applied_temp = #synced_pb.temp_souls
                R.total_async_save_calls = async_save_calls

                -- F. Pure Battle Save Guard: simulate engine auto-save overwriting GameData.sav mid-Pure-Battle,
                --    then exit Pure Battle -> verify disk save AND ALL in-memory progress fields restore cleanly!
                local f_corrupt = io.open("{fake_sav_lua}", "wb")
                f_corrupt:write("POLLUTED_PURE_BATTLE_LV20_AUTOSAVE")
                f_corrupt:close()
                ex:schedule_save_guard_disk_restore("simulated_engine_autosave")
                local f_after_guard = io.open("{fake_sav_lua}", "rb")
                R.guard_disk_after_autosave = f_after_guard:read("*a")
                f_after_guard:close()

                -- Exit Pure Battle Mode (return to Title / switch to Normal Mode) -> full memory + disk restore!
                ipc_client:set_ui_settings({{ pure_battle_mode = false }})
                ex.was_in_match = true
                ex:update_latest_state({{ game = {{ in_match = false }} }}, nil)
                R.restored_plvl = current_player_level
                R.restored_stage = current_game_level
                R.restored_round = current_round_idx
                assert(prog_sub.SaveData.AlcoholMax == 15 and prog_sub.CurrentAlcoholMax == 15,
                    "Effective alcohol with soul bonuses must not leak into story base alcohol")
                assert(prog_sub.BaseHandLimit == 2, "Pure Battle hand limit leaked into story")
                assert(prog_sub.SaveData.RunAlcoholConsumed == 7 and prog_sub.CurrentRunAlcoholConsumed == 7)
                assert(prog_sub.restored_card == 6, "Pre-Continue card ID restored even after live hand was cleared")
                R.restored_bonus = prog_sub.PersistentAlcoholMaxBonus
                R.restored_diff = prog_sub.Difficulty
                R.restored_coins = current_coins
                R.restored_rank1 = skill_ranks[1]
                R.restored_disable_auto = disable_auto_advance
                local rem_drinks = 0
                for _ in pairs(unlocked_drinks) do rem_drinks = rem_drinks + 1 end
                R.restored_unlocked_drinks = rem_drinks
                R.restored_pride_soul = acquired_souls["SOULS_UNIQUE_PRIDE01"] or 0
                local function joined(tarr)
                    local out = {{}}
                    for i, v in ipairs(tarr) do out[i] = fname_s(v) end
                    return table.concat(out, ",")
                end
                R.restored_owned_keys = joined(soul_sub.OwnedKeyItemIDs)
                R.restored_ever_keys = joined(soul_sub.EverAcquiredKeyItemIDs)
                R.restored_recent_souls = joined(soul_sub.RecentAcquiredSoulIDs)
                R.guard_cleared = (ex.pb_save_guard == nil)

                -- An invalid marker must never be interpreted as an empty story slot.
                local broken = assert(io.open("{fake_guard_dir_lua}/pb_save_guard_dirty.flag", "wb"))
                broken:write("existed=")
                broken:close()
                assert(not ex:recover_dirty_save_guard_on_boot() and not ex:begin_pure_battle_disk_guard())
                local readable = assert(io.open("{fake_sav_lua}", "rb"))
                assert(readable:read("*a") == R.guard_disk_after_autosave)
                readable:close()
                -- Simulate crash mid-Pure-Battle: write dirty flag + polluted GameData.sav -> boot recovery restores it!
                local f_fl = io.open("{fake_guard_dir_lua}/pb_save_guard_dirty.flag", "wb")
                f_fl:write("existed=1\\n")
                f_fl:close()
                local f_cr = io.open("{fake_sav_lua}", "wb")
                f_cr:write("CRASHED_POLLUTED_SAVE")
                f_cr:close()
                R.boot_recovered = ex:recover_dirty_save_guard_on_boot()
                local f_rec = io.open("{fake_sav_lua}", "rb")
                R.boot_recovered_bytes = f_rec:read("*a")
                f_rec:close()

                -- A late timer from Pure Battle must never undo a subsequent story save.
                local old_loop, old_defer = LoopInGameThreadWithDelay, ex.defer_gt
                local queued = {{}}
                LoopInGameThreadWithDelay = function() end
                ex.defer_gt = function(_, _, fn) queued[#queued + 1] = fn end
                assert(ex:begin_pure_battle_disk_guard())
                ex:schedule_save_guard_disk_restore("leaving", true)
                table.remove(queued, 1)()
                assert(ex:finish_pure_battle_disk_guard("native_title_entry"))
                local story_file = assert(io.open("{fake_sav_lua}", "wb"))
                story_file:write("NEW_STORY_SLOT")
                story_file:close()
                table.remove(queued, 1)()
                story_file = assert(io.open("{fake_sav_lua}", "rb"))
                assert(story_file:read("*a") == "NEW_STORY_SLOT")
                story_file:close()
                LoopInGameThreadWithDelay, ex.defer_gt = old_loop, old_defer

                FindFirstOf = prev_find_first
                FindAllOf = prev_find_all
                StaticFindObject = prev_static_find
                LoadAsset = prev_load_asset
                return R
            end
            """
        )
        pb_r = run_pb()
        assert pb_r["story_apply"] is False and pb_r["story_rematch"] is False
        assert pb_r["restored_pride_soul"] == 1
        assert pb_r["restored_owned_keys"] == "KEY_GOLD,KEY_SILVER", pb_r["restored_owned_keys"]
        assert pb_r["restored_ever_keys"] == "KEY_SILVER,KEY_GOLD", pb_r["restored_ever_keys"]
        assert pb_r["restored_recent_souls"] == "SOULS_UNIQUE_LUST01,SOULS_UNIQUE_ENVY01", pb_r["restored_recent_souls"]
        assert pb_r["story_plvl"] == 1 and pb_r["story_stage"] == 1 and pb_r["story_rank1"] == -1
        assert pb_r["story_card1_rank"] == 1 and pb_r["story_card1_desc"] == "Lv.1"
        assert pb_r["story_diff"] == "normal"

        assert pb_r["pb_plvl"] == 20
        assert pb_r["pb_stage_fixed"] == 4
        assert pb_r["pb_disable_auto"] is True
        assert pb_r["pb_all_10_max"] is True
        assert pb_r["pb_unlocked_drinks"] == 11
        assert pb_r["pb_pmax"] == 55, f"Expected 34+15+6=55, got {pb_r['pb_pmax']}"
        assert pb_r["pb_gmax_fixed78"] == 78, pb_r["pb_gmax_fixed78"]
        assert pb_r["pb_gmax_fixed_after_win"] == 78, pb_r["pb_gmax_fixed_after_win"]
        assert pb_r["pb_hand_limit"] == 9, pb_r["pb_hand_limit"]
        assert pb_r["pb_init_hand"] == 3, pb_r["pb_init_hand"]
        assert pb_r["pb_temp_count"] == 3, pb_r["pb_temp_count"]

        pb_snap_body = json.loads(pb_r["pb_snap_json"])
        pb_snap_body.update({"protocol_version": "1.1", "bridge_session_id": "b_pb", "seq": 1, "sent_at": now4})
        pb_snap = RawStateSnapshot.model_validate(pb_snap_body)
        assert pb_snap.game.difficulty == "normal"
        assert pb_snap.game.pure_battle_mode is True
        assert pb_snap.game.pure_battle_config is not None
        assert pb_snap.game.pure_battle_config.virtue_souls_count == 3
        assert pb_snap.game.pure_battle_config.gold_silver_souls_count == 2
        assert len(pb_snap.game.pure_battle_config.temp_souls) == 3
        assert pb_snap.player.level == 20
        assert pb_snap.player.hand_limit == 9
        assert pb_snap.player.initial_hand_count == 3
        assert pb_snap.player.hand[0].rank == 4
        assert pb_snap.player.hand[0].description == "Lv.MAX"

        assert pb_r["pb_hard_gmax"] == 162, pb_r["pb_hard_gmax"]
        assert pb_r["pb_hard_pmax"] == 34, pb_r["pb_hard_pmax"]
        assert pb_r["pb_hard_hand_limit"] == 7, pb_r["pb_hard_hand_limit"]
        assert pb_r["pb_hard_diff"] == 1

        assert pb_r["endless_stage"] == 5
        assert pb_r["endless_r0_idx"] == 2 and pb_r["endless_r0_hp"] == 108
        assert pb_r["endless_r1_idx"] == 3 and pb_r["endless_r1_hp"] == 126
        assert pb_r["endless_loss_idx"] == 3 and pb_r["endless_loss_lp"] == 2
        assert pb_r["endless_go_idx"] == 2 and pb_r["endless_go_hp"] == 108 and pb_r["endless_go_lp"] == 3

        assert pb_r["ui_temp_cnt"] == 3
        assert pb_r["ui_applied_diff"] == "hard"
        assert pb_r["ui_applied_virtue"] == 1
        assert pb_r["ui_applied_gs"] == 1
        assert pb_r["ui_applied_temp"] == 3
        assert pb_r["total_async_save_calls"] == 0, "Pure Battle must NEVER call AsyncSaveData()!"
        assert pb_r["guard_disk_after_autosave"] == pristine_sav_bytes.decode("ascii"), "Save Guard must revert engine auto-save!"
        assert pb_r["restored_plvl"] == 1, f"Expected PlayerLevel restored to 1, got {pb_r['restored_plvl']}"
        assert pb_r["restored_stage"] == 1, f"Expected GameLevel restored to 1, got {pb_r['restored_stage']}"
        assert pb_r["restored_round"] == 0, f"Expected RoundIndex restored to 0, got {pb_r['restored_round']}"
        assert pb_r["restored_bonus"] == -3, f"Expected PersistentAlcoholMaxBonus restored to -3, got {pb_r['restored_bonus']}"
        assert pb_r["restored_diff"] == 0, f"Expected Difficulty restored to 0, got {pb_r['restored_diff']}"
        assert pb_r["restored_coins"] == 50, f"Expected Coins restored to 50, got {pb_r['restored_coins']}"
        assert pb_r["restored_rank1"] == 0, f"Expected SkillRank restored to 0, got {pb_r['restored_rank1']}"
        assert pb_r["restored_disable_auto"] is False, "Expected SetDisableAutoLevelAdvance restored to false!"
        assert pb_r["restored_unlocked_drinks"] == 0, f"Expected drinks locked back to 0, got {pb_r['restored_unlocked_drinks']}"
        assert pb_r["guard_cleared"] is True
        assert pb_r["boot_recovered"] is True
        assert pb_r["boot_recovered_bytes"] == pristine_sav_bytes.decode("ascii"), "Boot crash recovery must restore GameData.sav!"

    print("[PASS] True Pure Battle Mode + Save Guard suite (Lv.20, Lv.MAX, Virtue/GS/Temp souls max 3, Fixed Normal/Hard x1.5, Endless Stage 5, Story zero-mutation, AsyncSaveData disk & memory isolation, crash recovery, pure_battle_ui) verified.")


if __name__ == "__main__":
    from lupa.lua54 import LuaRuntime

    lua = LuaRuntime(unpack_returned_tuples=True)
    lua.execute("package.path = ... .. '/?.lua;' .. package.path", (MOD_DIR / "Scripts").as_posix())
    lua.execute("_G.TIPSY_MCP_NO_AUTOSTART = true")
    run_save_guard_suite(lua)
