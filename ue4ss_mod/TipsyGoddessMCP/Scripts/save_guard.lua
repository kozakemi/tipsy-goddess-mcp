-- Story progress snapshots, disk protection, and deferred restoration for Pure Battle.
-- Save restoration deliberately outlives the match that acquired the guard.
local reader = require("state_reader")
local save_guard = {}

local is_valid = reader.is_valid
local safe_call = reader.safe_call
local safe_prop = reader.safe_prop
local safe_tarray = reader.safe_tarray
local safe_find_first = reader.safe_find_first
local safe_static_find = reader.safe_static_find
local make_fname_safe = reader.make_fname_safe
local safe_fname_str = reader.safe_fname_str

-- UBCS_SoulSubsystem TArray<FName> fields that DebugClearAll() wipes but the soul-count restore does not cover
local SOUL_NAME_ARRAY_PROPS = {
    "OwnedKeyItemIDs",
    "EverAcquiredKeyItemIDs",
    "KeyItemsReturnedThisWin",
    "KeyItemsSpitThisWin",
    "RecentAcquiredSoulIDs",
}

local function read_fname_array(tarr)
    local out = {}
    for _, fn in ipairs(safe_tarray(tarr)) do
        local s = safe_fname_str(fn)
        if s and s ~= "" and s ~= "None" then
            out[#out + 1] = s
        end
    end
    return out
end

local function same_name_list(a, b)
    if #a ~= #b then
        return false
    end
    for i = 1, #a do
        if a[i] ~= b[i] then
            return false
        end
    end
    return true
end

local function read_binary_file_safe(path)
    if type(path) ~= "string" or path == "" then
        return nil, false
    end
    local f, err, code = io.open(path, "rb")
    if not f then
        if code == 2 then return nil, false end -- ENOENT only; access denied is not an empty slot
        return nil, nil, err
    end
    local data, read_err = f:read("*a")
    f:close()
    if not data then return nil, nil, read_err end
    return data, true
end

local function write_binary_file_safe(path, data)
    if type(path) ~= "string" or path == "" or type(data) ~= "string" then
        return false
    end
    local tmp = path .. ".tgmcp_tmp"
    local f = io.open(tmp, "wb")
    if not f then return false end
    local wrote = f:write(data)
    local closed = f:close()
    if not wrote or not closed then
        os.remove(tmp)
        return false
    end
    if os.rename(tmp, path) then return true end
    -- Windows rename cannot replace an existing file. Never truncate the target on a sharing violation.
    local old = path .. ".tgmcp_old"
    if not os.rename(path, old) then
        os.remove(tmp)
        return false
    end
    if not os.rename(tmp, path) then
        os.rename(old, path)
        os.remove(tmp)
        return false
    end
    os.remove(old)
    return true
end

function save_guard:resolve_save_guard_paths()
    local pb_cfg = self.cfg.pure_battle or {}
    local is_live = (type(LoopInGameThreadWithDelay) == "function")
    local disk_path = pb_cfg.save_guard_disk_path
    if (not disk_path or disk_path == "") and is_live then
        local user_profile = os.getenv("USERPROFILE")
        if user_profile and user_profile ~= "" then
            disk_path = user_profile:gsub("\\", "/"):gsub("/+$", "")
                .. "/AppData/LocalLow/AllianceArts/PUKEY_GODDESS_SHOT_TRICK/GameData.sav"
        else
            local local_app = os.getenv("LOCALAPPDATA")
            if local_app and local_app ~= "" then
                disk_path = local_app:gsub("\\", "/"):gsub("/+$", "")
                    .. "/../LocalLow/AllianceArts/PUKEY_GODDESS_SHOT_TRICK/GameData.sav"
            end
        end
    end

    -- Store backup & dirty flag directly in cfg.ipc.dir (already exists, zero os.execute / zero console flash!)
    local guard_dir = pb_cfg.save_guard_dir
    if (not guard_dir or guard_dir == "") and (is_live or (disk_path and disk_path ~= "")) then
        local ipc_dir = (self.cfg.ipc and self.cfg.ipc.dir) or nil
        if type(ipc_dir) == "string" and ipc_dir ~= "" then
            guard_dir = ipc_dir:gsub("\\", "/"):gsub("/+$", "")
        end
    end

    local bak_path = (guard_dir and guard_dir ~= "") and (guard_dir .. "/pb_save_guard_GameData.sav.bak") or nil
    local flag_path = (guard_dir and guard_dir ~= "") and (guard_dir .. "/pb_save_guard_dirty.flag") or nil
    return disk_path, guard_dir, bak_path, flag_path
end

function save_guard:recover_dirty_save_guard_on_boot()
    local disk_path, _, bak_path, flag_path = self:resolve_save_guard_paths()
    if (not disk_path) or (not flag_path) then
        return false
    end
    local flag_data, flag_exists = read_binary_file_safe(flag_path)
    if not flag_exists then return false end
    if flag_data ~= "existed=1\n" and flag_data ~= "existed=0\n" then
        self:log("[PureBattle][SaveGuard] Invalid recovery marker; leaving story save untouched.")
        return false
    end
    local existed_before = flag_data == "existed=1\n"
    if existed_before and bak_path then
        local bak_bytes, bak_ok = read_binary_file_safe(bak_path)
        if bak_ok and type(bak_bytes) == "string" and #bak_bytes > 0 then
            local current, exists = read_binary_file_safe(disk_path)
            if exists == nil then return false end
            if current == bak_bytes then return os.remove(flag_path) end
            if write_binary_file_safe(disk_path, bak_bytes) then
                os.remove(flag_path)
                self:log("[PureBattle][SaveGuard] Recovered pristine GameData.sav on boot after unclean Pure Battle exit!")
                return true
            end
        end
    elseif not existed_before then
        local _, exists = read_binary_file_safe(disk_path)
        if exists == nil or (exists and not os.remove(disk_path)) then return false end
        os.remove(flag_path)
        self:log("[PureBattle][SaveGuard] Cleaned up Pure Battle save on boot (no pre-existing GameData.sav).")
        return true
    end
    return false
end

local SEARCH_STATE_FIELDS = {
    "bInProgress",
    "bWin",
    "RemainingSearchCount",
    "bHasSavedSearch",
    "CurrentCanSearchCount",
    "CurrentSearchCount",
}

local STORY_SNAPSHOT_FIELDS = {
    "bValid",
    "bIsValid",
    "GameLevel",
    "RoundIndex",
    "ClearRoundIndex",
    "LevelWinCount",
    "PlayerLevel",
    "TotalXP",
    "Coins",
    "LP",
    "AlcoholMax",
    "PersistentAlcoholMaxBonus",
    "RunAlcoholConsumed",
}

local function snapshot_struct_fields(src, field_list)
    if src == nil then return nil end
    local out = {}
    local any = false
    if type(src) == "table" then
        for k, v in pairs(src) do
            local vt = type(v)
            if vt == "boolean" or vt == "number" or vt == "string" then
                out[k] = v
                any = true
            end
        end
    end
    for _, k in ipairs(field_list) do
        if out[k] == nil then
            local ok, v = pcall(function() return src[k] end)
            if ok and v ~= nil then
                local vt = type(v)
                if vt == "boolean" or vt == "number" or vt == "string" then
                    out[k] = v
                    any = true
                end
            end
        end
    end
    return any and out or nil
end

local function restore_struct_fields(dst, snap)
    if dst == nil or type(snap) ~= "table" then return end
    for k, v in pairs(snap) do
        pcall(function() dst[k] = v end)
    end
end

local function snapshot_saved_progress(prog)
    local saved = {}
    for _, prop in ipairs({ "SaveData", "NormalSaveData" }) do
        local sd = safe_prop(prog, prop, nil)
        if is_valid(sd) then
            local raw_ss = safe_prop(sd, "SearchState", nil)
            local raw_last = safe_prop(sd, "LastBattleSnapshot", nil)
            local raw_retry = safe_prop(sd, "RetryFromSearchSnapshot", nil)
            saved[prop] = {
                alcohol_max = safe_prop(sd, "AlcoholMax", nil),
                bonus = safe_prop(sd, "PersistentAlcoholMaxBonus", nil),
                run_consumed = safe_prop(sd, "RunAlcoholConsumed", nil),
                hand = safe_tarray(safe_prop(sd, "CurrentSkillItemIDs", nil)),
                search_state = snapshot_struct_fields(raw_ss, SEARCH_STATE_FIELDS),
                fam_in_room = safe_prop(sd, "bFamInRoom", nil),
                has_won_against_fam = safe_prop(sd, "bHasWonAgainstFam", nil),
                last_battle_snapshot = snapshot_struct_fields(raw_last, STORY_SNAPSHOT_FIELDS),
                retry_from_search_snapshot = snapshot_struct_fields(raw_retry, STORY_SNAPSHOT_FIELDS),
            }
        end
    end
    return saved
end

-- Title starts a native Continue/New Game *before* the game world and progress subsystem
-- are ready. Keep the original bytes independently from the subsequently loaded live state.
function save_guard:begin_pure_battle_disk_guard()
    if self.pb_disk_guard then return not self.pb_disk_guard.closing end
    local path, _, bak, flag = self:resolve_save_guard_paths()
    if not path or path == "" then return type(LoopInGameThreadWithDelay) ~= "function" end
    if not bak or not flag then return false end
    local _, dirty = read_binary_file_safe(flag)
    if dirty ~= false then
        self:log("[PureBattle][SaveGuard] Unresolved recovery marker; refusing to replace backup.")
        return false
    end
    local prog = safe_find_first("BCS_PlayerProgressSubsystem")
    local can_check, busy = safe_call(prog, "IsSaving")
    if can_check and busy then return false end
    local bytes, existed, err = read_binary_file_safe(path)
    if existed == nil or (existed and (#bytes == 0 or not write_binary_file_safe(bak, bytes))) then
        self:log("[PureBattle][SaveGuard] Cannot back up story save: " .. tostring(err or path))
        return false
    end
    if not write_binary_file_safe(flag, existed and "existed=1\n" or "existed=0\n") then
        self:log("[PureBattle][SaveGuard] Cannot mark protected session.")
        return false
    end
    self.pb_disk_guard = {
        disk_path = path, disk_existed = existed, disk_bytes = bytes, flag_path = flag,
        saved_progress = snapshot_saved_progress(prog),
    }
    return true
end

function save_guard:capture_pure_battle_save_guard(prog, soul_sub)
    if self.pb_save_guard then return self.pb_save_guard end
    if not self:begin_pure_battle_disk_guard() then return nil end

    local guard = self.pb_disk_guard or {}
    guard.skill_ranks = {}
    guard.unlocked_drinks = {}
    guard.current_skill_items = {}
    guard.acquired_souls = {}
    guard.pending_next_round_souls = {}
    guard.disable_auto_level_advance = false
    local loaded = snapshot_saved_progress(prog)
    guard.saved_progress = guard.saved_progress or {}
    for prop, fields in pairs(loaded) do
        guard.saved_progress[prop] = guard.saved_progress[prop] or fields
    end

    if is_valid(prog) then
        local function read_num(method_name, prop_name)
            if method_name then
                local ok_m, v = safe_call(prog, method_name)
                if ok_m and type(v) == "number" then return math.floor(v) end
            end
            if prop_name then
                local pv = safe_prop(prog, prop_name, nil)
                if type(pv) == "number" then return math.floor(pv) end
            end
            return nil
        end

        guard.game_level = read_num("GetCurrentGameLevel", "CurrentGameLevel")
        guard.round_index = read_num("GetCurrentRoundIndex", "CurrentRound")
        guard.cleared_round = read_num("GetClearedRoundIndex", "ClearedRound")
        guard.level_win_count = read_num("GetCurrentLevelWinCount", "CurrentLevelWinCount")
        guard.player_level = read_num("GetPlayerLevel", "CurrentPlayerLevel")
        guard.total_xp = read_num("GetRawTotalXP", "CurrentTotalXP")
        guard.coins = read_num("GetCoin", "CurrentCoins")
        guard.alcohol_max = read_num(nil, "CurrentAlcoholMax") or read_num("GetAlcoholMax")
        guard.base_hand_limit = read_num(nil, "BaseHandLimit")
        guard.persistent_alcohol_max_bonus = read_num(nil, "PersistentAlcoholMaxBonus")
        guard.lp = read_num("GetLP", "CurrentLP")
        guard.max_lp = read_num("GetMaxLP", "CurrentMaxLP")
        guard.initial_active_trick_count = read_num(nil, "InitialActiveTrickCount")
        guard.run_alcohol_consumed = read_num("GetRunAlcoholConsumed", "CurrentRunAlcoholConsumed")

        local ok_gd, orig_d = safe_call(prog, "GetDifficulty")
        if ok_gd and orig_d ~= nil then
            guard.difficulty = orig_d
        else
            local raw_d = safe_prop(prog, "Difficulty", nil)
            if raw_d ~= nil then
                guard.difficulty = raw_d
            else
                local sd = safe_prop(prog, "SaveData", nil)
                if is_valid(sd) then
                    guard.difficulty = safe_prop(sd, "Difficulty", nil)
                end
            end
        end

        for skill_id = 1, 10 do
            local ok_r, r = safe_call(prog, "GetSkillRank", skill_id)
            if ok_r and type(r) == "number" then
                guard.skill_ranks[skill_id] = math.floor(r)
            end
        end

        for dnum = 10, 110, 10 do
            local dpath = string.format("/Game/Bacchus/Gameplay/MainGame/Drink/DA_Drink_%04d.DA_Drink_%04d", dnum, dnum)
            local da = safe_static_find(dpath)
            if (not is_valid(da)) and type(LoadAsset) == "function" then
                local ok_l, loaded = pcall(LoadAsset, dpath)
                if ok_l and is_valid(loaded) then
                    da = loaded
                end
            end
            if is_valid(da) then
                local ok_u, is_u = safe_call(prog, "IsDrinkUnlocked", da)
                guard.unlocked_drinks[dnum] = { asset = da, unlocked = (ok_u and is_u == true) }
            end
        end

        local ok_csi, items = safe_call(prog, "GetCurrentSkillItems")
        if ok_csi and items ~= nil then
            for _, it in ipairs(safe_tarray(items)) do
                if is_valid(it) then
                    guard.current_skill_items[#guard.current_skill_items + 1] = it
                end
            end
        end
    end

    if is_valid(soul_sub) then
        local ok_dis, dis = safe_call(soul_sub, "GetDisableAutoLevelAdvance")
        if ok_dis and type(dis) == "boolean" then
            guard.disable_auto_level_advance = dis
        end

        local ok_all, all_souls = safe_call(soul_sub, "GetAllSouls")
        if ok_all and all_souls ~= nil then
            for _, s_asset in ipairs(safe_tarray(all_souls)) do
                if is_valid(s_asset) then
                    local sid = safe_fname_str(safe_prop(s_asset, "SoulID", nil))
                    if sid and sid ~= "" then
                        local ok_c, cnt = safe_call(soul_sub, "GetSoulAcquiredCount", make_fname_safe(sid))
                        if ok_c and type(cnt) == "number" and cnt > 0 then
                            guard.acquired_souls[sid] = math.floor(cnt)
                        end
                    end
                end
            end
        end

        for _, p_fn in ipairs(safe_tarray(safe_prop(soul_sub, "PendingNextRoundSoulIDs", nil))) do
            local sid = safe_fname_str(p_fn)
            if sid and sid ~= "" then
                guard.pending_next_round_souls[#guard.pending_next_round_souls + 1] = sid
            end
        end

        -- DebugClearAll() also wipes key items and the recent-soul list, which story exploration needs for
        -- its interact points (Continue saves whatever is in memory). Snapshot them by name.
        guard.soul_name_arrays = {}
        for _, prop in ipairs(SOUL_NAME_ARRAY_PROPS) do
            guard.soul_name_arrays[prop] = read_fname_array(safe_prop(soul_sub, prop, nil))
        end
    end

    self.pb_save_guard = guard
    self.saved_pre_pb_difficulty = guard.difficulty
    self:log(string.format(
        "[PureBattle][SaveGuard] Captured pristine pre-PureBattle snapshot (disk_existed=%s, bytes=%d, stage=%s, plvl=%s, alc_max=%s, bonus=%s, coins=%s, lp=%s)",
        tostring(guard.disk_existed),
        type(guard.disk_bytes) == "string" and #guard.disk_bytes or 0,
        tostring(guard.game_level),
        tostring(guard.player_level),
        tostring(guard.alcohol_max),
        tostring(guard.persistent_alcohol_max_bonus),
        tostring(guard.coins),
        tostring(guard.lp)
    ))
    return guard
end

function save_guard:restore_save_guard_disk_now(guard, reason)
    if type(guard) ~= "table" or not guard.disk_path or guard.disk_path == "" then
        return false
    end
    local prog = safe_find_first("BCS_PlayerProgressSubsystem")
    if is_valid(prog) then
        local ok_sv, saving = safe_call(prog, "IsSaving")
        if ok_sv and saving == true then
            return false, "saving_in_progress"
        end
    end
    if guard.disk_existed and type(guard.disk_bytes) == "string" then
        local cur_bytes, cur_exists = read_binary_file_safe(guard.disk_path)
        if cur_exists == nil then return false end
        if (not cur_exists) or cur_bytes ~= guard.disk_bytes then
            local ok_w = write_binary_file_safe(guard.disk_path, guard.disk_bytes)
            if ok_w then
                self:log(string.format("[PureBattle][SaveGuard] Restored pristine GameData.sav on disk (%d bytes, reason=%s).", #guard.disk_bytes, tostring(reason)))
            end
            return ok_w
        end
        return true
    else
        local _, cur_exists = read_binary_file_safe(guard.disk_path)
        if cur_exists == nil then return false end
        if cur_exists then
            if not os.remove(guard.disk_path) then return false end
            self:log(string.format("[PureBattle][SaveGuard] Removed stray Pure Battle GameData.sav (reason=%s).", tostring(reason)))
        end
        return true
    end
end

function save_guard:finish_pure_battle_disk_guard(reason)
    local guard = self.pb_disk_guard
    if not guard then return true end
    if not self:restore_save_guard_disk_now(guard, reason) then return false end
    if not os.remove(guard.flag_path) then return false end
    self.pb_disk_guard = nil
    return true
end

-- A native title action can save immediately. Retire the guard before returning
-- to the engine so queued restores cannot write into the new story session.
function save_guard:close_pure_battle_for_title(reason)
    if self.pb_save_guard then
        self:restore_pure_battle_save_guard(reason)
    end
    local guard = self.pb_disk_guard
    if guard and not self:finish_pure_battle_disk_guard(reason) then
        self.pb_disk_guard = nil
        -- Leave the backup protected, but never auto-restore over a later story save.
        local marked = write_binary_file_safe(guard.flag_path, "manual_recovery\n")
        self:log("[PureBattle][SaveGuard] Title handoff failed. Backup needs manual recovery. Marker updated: " .. tostring(marked))
    end
end

function save_guard:schedule_save_guard_disk_restore(reason, clear_flag_after)
    local guard = self.pb_disk_guard
    if not guard then return end
    if clear_flag_after then guard.closing = true end
    if type(LoopInGameThreadWithDelay) ~= "function" then
        if guard.closing then return self:finish_pure_battle_disk_guard(reason) end
        return self:restore_save_guard_disk_now(guard, reason)
    end
    if guard.scheduled then return end
    guard.scheduled = true
    local function try_restore()
        -- A callback left behind by level travel may never write into another session.
        if self.pb_disk_guard ~= guard then return end
        guard.scheduled = false
        local ok, status = self:restore_save_guard_disk_now(guard, reason)
        if status == "saving_in_progress" then
            self:schedule_save_guard_disk_restore(reason, guard.closing)
        elseif not ok then
            self:log("[PureBattle][SaveGuard] Restore failed; keeping backup and recovery marker.")
        elseif guard.closing then
            self:defer_gt(600, function()
                if self.pb_disk_guard ~= guard then return end
                if not self:finish_pure_battle_disk_guard("verify_exit") then
                    self:schedule_save_guard_disk_restore("verify_exit", true)
                end
            end)
        end
    end
    self:defer_gt(150, try_restore)
end

-- Put back the TArray<FName> fields DebugClearAll() wiped (key items, recent souls). Owned keys go through
-- GrantKeyItem so OnKeyItemsChanged fires; every array is then written to the exact snapshot and re-read.
function save_guard:restore_soul_name_arrays(soul_sub, snapshot)
    if type(snapshot) ~= "table" or not is_valid(soul_sub) then
        return
    end
    for _, kid in ipairs(snapshot.OwnedKeyItemIDs or {}) do
        local ok_h, has = safe_call(soul_sub, "HasKeyItem", make_fname_safe(kid))
        if not (ok_h and has == true) then
            safe_call(soul_sub, "GrantKeyItem", make_fname_safe(kid))
        end
    end
    for _, prop in ipairs(SOUL_NAME_ARRAY_PROPS) do
        local want = snapshot[prop]
        if type(want) == "table" then
            local tarr = safe_prop(soul_sub, prop, nil)
            if tarr ~= nil and not same_name_list(read_fname_array(tarr), want) then
                pcall(function()
                    tarr:Empty()
                    for i, name in ipairs(want) do
                        tarr[i] = make_fname_safe(name)
                    end
                end)
            end
            local got = read_fname_array(safe_prop(soul_sub, prop, nil))
            if not same_name_list(got, want) then
                self:log(string.format("[PureBattle][SaveGuard] WARNING: %s restore mismatch (want=%d got=%d)",
                    prop, #want, #got))
            end
        end
    end
end

function save_guard:restore_pure_battle_save_guard(reason)
    local guard = self.pb_save_guard
    if type(guard) ~= "table" then
        return false
    end

    local prog = safe_find_first("BCS_PlayerProgressSubsystem")
    local soul_sub = safe_find_first("BCS_SoulSubsystem")

    -- 1. Restore UBCS_SoulSubsystem first so alcohol/hand modifiers recompute cleanly
    if is_valid(soul_sub) then
        safe_call(soul_sub, "SetDisableAutoLevelAdvance", guard.disable_auto_level_advance == true)
        safe_call(soul_sub, "DebugClearAll")
        for _, sid in ipairs(guard.pending_next_round_souls or {}) do
            safe_call(soul_sub, "AcquireSoul", make_fname_safe(sid))
        end
        for sid, cnt in pairs(guard.acquired_souls or {}) do
            local fn = make_fname_safe(sid)
            if not safe_call(soul_sub, "DebugSetSoulAcquiredCount", fn, cnt) then
                for _ = 1, cnt do
                    safe_call(soul_sub, "AcquireSoul", fn)
                end
            end
        end
        self:restore_soul_name_arrays(soul_sub, guard.soul_name_arrays)
    end

    -- 2. Restore UBCS_PlayerProgressSubsystem in-memory fields & SaveData/NormalSaveData mirrors
    if is_valid(prog) then
        if guard.difficulty ~= nil then
            pcall(function() prog.Difficulty = guard.difficulty end)
        end
        if guard.persistent_alcohol_max_bonus ~= nil then
            pcall(function() prog.PersistentAlcoholMaxBonus = guard.persistent_alcohol_max_bonus end)
        end
        if guard.player_level ~= nil then
            safe_call(prog, "SetPlayerLevel", guard.player_level)
        end
        if guard.total_xp ~= nil then
            pcall(function() prog.CurrentTotalXP = guard.total_xp end)
        end
        if guard.game_level ~= nil then
            safe_call(prog, "SetCurrentGameLevel", guard.game_level)
        end
        if guard.round_index ~= nil then
            safe_call(prog, "SetCurrentRoundIndex", guard.round_index)
        end
        if guard.cleared_round ~= nil then
            safe_call(prog, "SetClearedRoundIndex", guard.cleared_round)
        end
        if guard.level_win_count ~= nil then
            safe_call(prog, "SetCurrentLevelWinCount", guard.level_win_count)
        end
        if guard.coins ~= nil then
            safe_call(prog, "SetCoin", guard.coins)
        end
        if guard.lp ~= nil then
            safe_call(prog, "SetLP", guard.lp)
        end

        for skill_id = 1, 10 do
            local orig_rank = guard.skill_ranks and guard.skill_ranks[skill_id]
            if orig_rank ~= nil then
                safe_call(prog, "SetSkillRank", skill_id, orig_rank)
            end
        end

        for _, info in pairs(guard.unlocked_drinks or {}) do
            if is_valid(info.asset) then
                if info.unlocked then
                    safe_call(prog, "UnlockDrink", info.asset)
                else
                    safe_call(prog, "LockDrink", info.asset)
                end
            end
        end

        if not guard.saved_progress.SaveData then
            safe_call(prog, "ClearCurrentSkillItems")
            for _, it in ipairs(guard.current_skill_items) do
                if is_valid(it) then
                    if not safe_call(prog, "AddCurrentSkillItemAllowOverLimit", it) then
                        safe_call(prog, "AddCurrentSkillItem", it)
                    end
                end
            end
        end

        if guard.initial_active_trick_count ~= nil then prog.InitialActiveTrickCount = guard.initial_active_trick_count end

        -- Mirror restored values back onto in-memory SaveData & NormalSaveData so Continue loads pristine state
        for _, sd_prop in ipairs({ "SaveData", "NormalSaveData" }) do
            local sd = safe_prop(prog, sd_prop, nil)
            if is_valid(sd) then
                pcall(function()
                    if guard.difficulty ~= nil then sd.Difficulty = guard.difficulty end
                    if guard.game_level ~= nil then sd.GameLevel = guard.game_level end
                    if guard.cleared_round ~= nil then sd.ClearRoundIndex = guard.cleared_round end
                    if guard.level_win_count ~= nil then sd.LevelWinCount = guard.level_win_count end
                    if guard.player_level ~= nil then sd.PlayerLevel = guard.player_level end
                    if guard.total_xp ~= nil then sd.TotalXP = guard.total_xp end
                    if guard.coins ~= nil then sd.Coins = guard.coins end
                    if guard.lp ~= nil then sd.LP = guard.lp end
                end)
                -- SaveData stores the unmodified base. GetAlcoholMax includes the active souls.
                local saved = guard.saved_progress[sd_prop]
                if saved then
                    pcall(function()
                        if saved.alcohol_max ~= nil then sd.AlcoholMax = saved.alcohol_max end
                        if saved.bonus ~= nil then sd.PersistentAlcoholMaxBonus = saved.bonus end
                        if saved.run_consumed ~= nil then sd.RunAlcoholConsumed = saved.run_consumed end
                        local ids = sd.CurrentSkillItemIDs
                        if ids ~= nil then
                            ids:Empty()
                            for i, id in ipairs(saved.hand or {}) do ids[i] = id end
                        end
                    end)
                    -- Restore in-memory SearchState & story flags (#6 Finding 1C) so same-session Continue
                    -- never resumes polluted SearchState (e.g. RemainingSearchCount=0 / bWin=false).
                    if saved.search_state ~= nil then
                        restore_struct_fields(safe_prop(sd, "SearchState", nil), saved.search_state)
                    end
                    if saved.fam_in_room ~= nil then
                        pcall(function() sd.bFamInRoom = saved.fam_in_room end)
                    end
                    if saved.has_won_against_fam ~= nil then
                        pcall(function() sd.bHasWonAgainstFam = saved.has_won_against_fam end)
                    end
                    if saved.last_battle_snapshot ~= nil then
                        restore_struct_fields(safe_prop(sd, "LastBattleSnapshot", nil), saved.last_battle_snapshot)
                    end
                    if saved.retry_from_search_snapshot ~= nil then
                        restore_struct_fields(safe_prop(sd, "RetryFromSearchSnapshot", nil), saved.retry_from_search_snapshot)
                    end
                end
                if is_valid(soul_sub) then
                    safe_call(soul_sub, "WriteToSaveData", sd)
                end
            end
        end
        local saved = guard.saved_progress.SaveData
        if saved then
            safe_call(prog, "RestoreCurrentSkillItemsFromSaveData")
        end
        local consumed = saved and saved.run_consumed or guard.run_alcohol_consumed
        if consumed ~= nil then prog.CurrentRunAlcoholConsumed = consumed end
        if guard.alcohol_max ~= nil then prog.CurrentAlcoholMax = guard.alcohol_max end
        if guard.base_hand_limit ~= nil then prog.BaseHandLimit = guard.base_hand_limit end
        safe_call(prog, "HandleSoulModifiersChanged")
        safe_call(prog, "RefreshEffectiveAlcoholMax")
    end

    if self.reader then
        self.reader._souls_cache = nil
    end

    -- 3. Restore GameData.sav on disk (synchronously if idle + deferred verify after any in-flight AsyncSaveData)
    if type(LoopInGameThreadWithDelay) == "function" then
        self:restore_save_guard_disk_now(guard, reason)
    end
    self:schedule_save_guard_disk_restore(reason, true)

    self.pb_save_guard = nil
    self.saved_pre_pb_difficulty = nil
    self:log(string.format("[PureBattle][SaveGuard] Restored pristine player progress & save state (reason=%s).", tostring(reason)))
    return true
end

return save_guard
