-- TipsyGoddessMCP Game State Reader & Fog-of-War Filter (UE 5.8 / /Script/Bacchus)
-- ALL UE UObject reads MUST run on the game thread (via ExecuteInGameThread or hook callback),
-- with :IsValid() checks. pcall isolates Lua errors, not native access violations.

local json = require("json")

local state_reader = {}
state_reader.__index = state_reader

-- Safe UObject utilities -----------------------------------------------------

local function is_valid(obj)
    if obj == nil then
        return false
    end
    local t = type(obj)
    if t == "boolean" or t == "number" or t == "string" or t == "function" then
        return false
    end
    local ok, valid = pcall(function()
        return obj.IsValid ~= nil and obj:IsValid() == true
    end)
    return ok and valid == true
end

local function same_uobj(a, b)
    if not is_valid(a) or not is_valid(b) then
        return false
    end
    local ok_a, addr_a = pcall(function() return a:GetAddress() end)
    local ok_b, addr_b = pcall(function() return b:GetAddress() end)
    if ok_a and ok_b and addr_a ~= nil and addr_b ~= nil then
        return addr_a == addr_b
    end
    return a == b
end

local function make_fname_safe(str)
    local s = tostring(str or "")
    if FName ~= nil then
        local ok, fn = pcall(FName, s)
        if ok and fn ~= nil then
            return fn
        end
    end
    return s
end

local function safe_fname_str(val)
    if val == nil then
        return nil
    end
    local s
    if type(val) == "string" then
        s = val
    else
        local ok, res = pcall(function()
            if val.ToString then
                return val:ToString()
            end
            return tostring(val)
        end)
        if ok and type(res) == "string" then
            s = res
        end
    end
    if not s or s == "" or s == "None" then
        return nil
    end
    return s
end

local function safe_prop(obj, key, default)
    if not is_valid(obj) then
        return default
    end
    local ok, val = pcall(function()
        return obj[key]
    end)
    if not ok or val == nil then
        return default
    end
    return val
end

local function safe_call(obj, method, ...)
    if not is_valid(obj) then
        return false, nil
    end
    local args = table.pack(...)
    return pcall(function()
        local fn = obj[method]
        if fn == nil then
            error("missing method: " .. tostring(method))
        end
        return fn(obj, table.unpack(args, 1, args.n))
    end)
end

local function safe_text(val, default)
    if val == nil then
        return default or ""
    end
    if type(val) == "string" then
        return val
    end
    local ok, str = pcall(function()
        if val.ToString then
            return val:ToString()
        end
        return tostring(val)
    end)
    if ok and type(str) == "string" then
        return str
    end
    return default or ""
end

local function safe_asset_id(obj, fallback_prefix, fallback_num)
    if is_valid(obj) then
        local ok, fname = pcall(function()
            return obj:GetFName():ToString()
        end)
        if ok and type(fname) == "string" and fname ~= "" and fname ~= "None" then
            -- Runtime-duplicated DataAssets (e.g. MakeDuplicatedDrinkDataAsset) get transient
            -- names like "BCS_DrinkDataAsset_2147481866"; normalize using canonical prefix + numeric ID!
            if fallback_prefix and fallback_num ~= nil
                and (fname:sub(1, 19) == "BCS_DrinkDataAsset_"
                     or fname:sub(1, 23) == "BCS_SkillItemDataAsset_"
                     or fname:sub(1, 26) == "BCS_FamSkillItemDataAsset_") then
                return string.format("%s_%04d", fallback_prefix, tonumber(fallback_num) or 0)
            end
            return fname
        end
        local ok2, full = pcall(function()
            return obj:GetFullName()
        end)
        if ok2 and type(full) == "string" and full ~= "" then
            local tail = full:match("([^%.%/]+)$")
            if tail and tail ~= "" then
                return tail
            end
        end
    end
    if fallback_prefix and fallback_num ~= nil then
        return string.format("%s_%04d", fallback_prefix, tonumber(fallback_num) or 0)
    end
    return fallback_prefix or "unknown"
end

local function unwrap_param(elem)
    if elem == nil then
        return nil
    end
    local ok_g, got = pcall(function()
        if elem.get then
            return elem:get()
        end
        return elem
    end)
    if ok_g and got ~= nil then
        return got
    end
    return elem
end

local function safe_tarray(tarr)
    local out = {}
    if tarr == nil then
        return out
    end
    local ok = pcall(function()
        if tarr.ForEach then
            tarr:ForEach(function(_, elem)
                local item = unwrap_param(elem)
                if item ~= nil then
                    out[#out + 1] = item
                end
            end)
        else
            local n = #tarr
            for i = 1, n do
                local item = unwrap_param(tarr[i])
                if item ~= nil then
                    out[#out + 1] = item
                end
            end
        end
    end)
    if not ok then
        return {}
    end
    return out
end

local function safe_find_first(class_name)
    if type(FindFirstOf) ~= "function" then
        return nil
    end
    local ok, obj = pcall(FindFirstOf, class_name)
    if ok and is_valid(obj) then
        return obj
    end
    return nil
end

local function safe_find_all(class_name)
    if type(FindAllOf) ~= "function" then
        return {}
    end
    local ok, list = pcall(FindAllOf, class_name)
    if not ok or type(list) ~= "table" then
        return {}
    end
    local out = {}
    for _, obj in ipairs(list) do
        if is_valid(obj) then
            out[#out + 1] = obj
        end
    end
    return out
end

local function safe_static_find(path)
    if type(path) ~= "string" or path == "" then
        return nil
    end
    if type(StaticFindObject) ~= "function" then
        return nil
    end
    local ok, obj = pcall(StaticFindObject, path)
    if ok and is_valid(obj) then
        return obj
    end
    return nil
end

local function resolve_soft_asset(soft_ptr, expected_prop)
    if soft_ptr == nil then
        return nil
    end
    -- A TSoftObjectPtr wrapper can pass generic IsValid() in UE4SS without being the target UObject!
    -- Verify expected_prop (e.g. "SkillItemID") before treating it as already dereferenced.
    if is_valid(soft_ptr) then
        if expected_prop == nil or safe_prop(soft_ptr, expected_prop, nil) ~= nil then
            return soft_ptr
        end
    end
    local ok, obj = pcall(function()
        if soft_ptr.Get then
            local got = soft_ptr:Get()
            if is_valid(got) then
                return got
            end
        end
        if soft_ptr.ToSoftObjectPath then
            local p = soft_ptr:ToSoftObjectPath():ToString()
            if p and p ~= "" then
                return StaticFindObject(p) or (LoadAsset and LoadAsset(p))
            end
        end
        return nil
    end)
    if ok and is_valid(obj) then
        if expected_prop == nil or safe_prop(obj, expected_prop, nil) ~= nil then
            return obj
        end
    end
    return nil
end

local function alcohol_stage_from_drinker(status_comp, alcohol, max_alcohol)
    local enum_val = safe_prop(status_comp, "AlcoholState", nil)
    if enum_val == 0 then
        return "A"
    elseif enum_val == 1 then
        return "B"
    elseif enum_val == 2 then
        return "C"
    end
    local denom = (max_alcohol and max_alcohol > 0) and max_alcohol or 100
    local ratio = (alcohol or 0) / denom
    if ratio < 0.35 then
        return "A"
    elseif ratio < 0.70 then
        return "B"
    end
    return "C"
end

--- "hard" | "normal" from UBCS_PlayerProgressSubsystem; a Pure Battle config (only passed while that
--- mode is on) wins over the save's difficulty.
local function read_difficulty(progress_sub, pure_battle_config)
    local diff_val = nil
    if is_valid(progress_sub) then
        local ok_diff, got = safe_call(progress_sub, "GetDifficulty")
        if not ok_diff or got == nil then
            diff_val = safe_prop(progress_sub, "Difficulty", nil)
        else
            diff_val = got
        end
        if diff_val == nil then
            local sd = safe_prop(progress_sub, "SaveData", nil)
            if is_valid(sd) then
                diff_val = safe_prop(sd, "Difficulty", nil)
            end
        end
    end
    if diff_val == 1 or diff_val == "hard" then
        return "hard"
    end
    local pb_diff = type(pure_battle_config) == "table" and pure_battle_config.difficulty or nil
    if pb_diff == "hard" or pb_diff == "normal" then
        return pb_diff
    end
    return "normal"
end

-- Canonical phase -> (active_seat, decision_type) mapping (docs/protocol.md Section 5)
local PHASE_METADATA = {
    lobby                    = { active_seat = nil,       decision_type = nil },
    idle                     = { active_seat = nil,       decision_type = nil },
    player_choose_drinks     = { active_seat = "player",  decision_type = "respond_drink_deal" },
    player_turn              = { active_seat = "player",  decision_type = "player_turn_action" },
    player_select_glass      = { active_seat = "player",  decision_type = "select_glass" },
    player_choose_skill_item = { active_seat = "player",  decision_type = "choose_skill_item" },
    player_respond_rule      = { active_seat = "player",  decision_type = "respond_rule_proposal" },
    -- Hand-overflow discard prompt ("超出手牌上限" / "弃牌 (0/N)") surfaced to an MCP-controlled Player
    player_discard           = { active_seat = "player",  decision_type = "discard_cards" },
    goddess_turn             = { active_seat = "goddess", decision_type = "select_glass" },
    goddess_propose_rule     = { active_seat = "goddess", decision_type = "propose_rule" },
    round_settlement         = { active_seat = nil,       decision_type = nil },
    match_over               = { active_seat = nil,       decision_type = nil },
}

function state_reader.new(cfg)
    local self = setmetatable({}, state_reader)
    self.cfg = cfg
    self.loc_cache = {}
    self.loc_miss = {}
    self.loc_loaded = false
    self.match_counter = 0
    self.active_match_id = nil
    -- Cached UObject subsystem refs (guarded by :IsValid() + negative-lookup throttle to eliminate 50Hz FindFirstOf)
    self._sub_cache = {}
    self._sub_neg_clock = {}
    -- Cached Souls snapshot (avoids 54x IsSoulAcquired/GetSoulAcquiredCount calls per tick!)
    self._souls_cache = nil
    self._souls_cache_clock = -10.0
    self._souls_cache_round = -1
    self._souls_cache_sub = nil
    return self
end

function state_reader:find_cached_subsystem(class_name)
    local cached = self._sub_cache[class_name]
    if is_valid(cached) then
        return cached
    end
    local now = os.clock()
    local last_neg = self._sub_neg_clock[class_name] or -10.0
    if (now - last_neg) < 0.75 and type(LoopInGameThreadWithDelay) == "function" then
        return nil
    end
    local found = safe_find_first(class_name)
    if is_valid(found) then
        self._sub_cache[class_name] = found
        self._sub_neg_clock[class_name] = nil
        return found
    end
    self._sub_cache[class_name] = nil
    self._sub_neg_clock[class_name] = now
    return nil
end

-- ============================================================================
-- Localization Layer (UBCS_LocalizedTextSubsystem + ULocalizeTextData)
-- ============================================================================

function state_reader:ensure_localization_cache()
    if self.loc_loaded then
        return
    end

    -- Attempt to read ULocalizeTextData assets via DeveloperSettings CDO or LoadAsset() paths
    local data_assets = {}
    local dev_settings = safe_static_find("/Script/Bacchus.Default__BCS_DeveloperSettings_LocalizedText")
    if is_valid(dev_settings) then
        local arr = safe_prop(dev_settings, "LocalizeTextDataAsset", nil)
        for _, da in ipairs(safe_tarray(arr)) do
            if is_valid(da) then
                data_assets[#data_assets + 1] = da
            end
        end
    end

    if #data_assets == 0 and self.cfg and self.cfg.assets and self.cfg.assets.localize_text_assets then
        for _, path in ipairs(self.cfg.assets.localize_text_assets) do
            local da = safe_static_find(path)
            if not is_valid(da) and type(LoadAsset) == "function" then
                local ok_l, loaded = pcall(LoadAsset, path)
                if ok_l and is_valid(loaded) then
                    da = loaded
                end
            end
            if is_valid(da) then
                data_assets[#data_assets + 1] = da
            end
        end
    end

    for _, da in ipairs(data_assets) do
        pcall(function()
            local langs = {}
            for _, lang_elem in ipairs(safe_tarray(da.Languages)) do
                langs[#langs + 1] = safe_text(lang_elem, "")
            end
            -- Prefer zh-Hans / zh-CN -> en -> ja -> column 1
            local preferred_idx = 1
            for _, wanted in ipairs({ "zh-Hans", "zh-CN", "zh", "en", "ja" }) do
                local found = nil
                for idx, code in ipairs(langs) do
                    if code:lower():find(wanted:lower(), 1, true) then
                        found = idx
                        break
                    end
                end
                if found then
                    preferred_idx = found
                    break
                end
            end

            for _, entry in ipairs(safe_tarray(da.LocalizeTexts)) do
                local k = safe_text(entry.Key, "")
                if k ~= "" then
                    local texts = safe_tarray(entry.Texts)
                    local chosen = texts[preferred_idx] or texts[1]
                    if chosen ~= nil then
                        local val_str = safe_text(chosen, "")
                        if val_str ~= "" then
                            self.loc_cache[k] = val_str
                        end
                    end
                end
            end
        end)
    end

    if #data_assets > 0 then
        self.loc_loaded = true
    end
end

function state_reader:localize_key(key, fallback)
    if type(key) ~= "string" or key == "" then
        return fallback or ""
    end
    -- O(1) cache hit first (eliminates repeated FindFirstOf + GetLocalizedText on GameThread!)
    local cached = self.loc_cache[key]
    if cached ~= nil then
        return cached
    end
    if self.loc_miss[key] then
        return fallback or ""
    end
    -- Try cached UBCS_LocalizedTextSubsystem (authoritative runtime culture)
    local loc_sub = self:find_cached_subsystem("BCS_LocalizedTextSubsystem")
    if is_valid(loc_sub) and FName ~= nil then
        local ok_fn, fn = pcall(FName, key)
        if ok_fn and fn ~= nil then
            local ok, ftext = safe_call(loc_sub, "GetLocalizedText", fn)
            if ok and ftext ~= nil then
                local s = safe_text(ftext, "")
                if s ~= "" and s ~= key then
                    self.loc_cache[key] = s
                    return s
                end
            end
        end
    end
    self:ensure_localization_cache()
    if self.loc_cache[key] then
        return self.loc_cache[key]
    end
    if self.loc_loaded or is_valid(loc_sub) then
        self.loc_miss[key] = true
    end
    return fallback or ""
end

-- ============================================================================
-- Component Readers
-- ============================================================================

function state_reader:get_subsystems()
    local main_game = self:find_cached_subsystem("BCS_MainGameSubsystem")
    local progress = self:find_cached_subsystem("BCS_PlayerProgressSubsystem")
    local souls = self:find_cached_subsystem("BCS_SoulSubsystem")
    local game_mode = self:find_cached_subsystem("BP_GameMode_MainGame_C")
    return main_game, progress, souls, game_mode
end

function state_reader:is_in_match(main_game, game_mode)
    if not is_valid(main_game) then
        return false
    end
    local ok, in_phase = safe_call(main_game, "IsInGamePhase")
    if ok and type(in_phase) == "boolean" then
        return in_phase
    end
    local flag = safe_prop(main_game, "bIsGamePhase", false)
    if flag == true then
        return true
    end
    return is_valid(game_mode) and is_valid(safe_prop(main_game, "Player", nil))
end

local function read_drink_base_alcohol(drink_data)
    if not is_valid(drink_data) then
        return 0
    end
    -- Live UE 5.8 verified: FinalAlcohol and ResultAlcohol stay 0 until consumed;
    -- Alcohol (or DefaultAlcohol) holds the live glass ABV on the table!
    local alc = tonumber(safe_prop(drink_data, "Alcohol", nil))
    if alc ~= nil then
        return alc
    end
    local def_alc = tonumber(safe_prop(drink_data, "DefaultAlcohol", nil))
    if def_alc ~= nil then
        return def_alc
    end
    local fin_alc = tonumber(safe_prop(drink_data, "FinalAlcohol", nil))
    if fin_alc ~= nil then
        return fin_alc
    end
    return tonumber(safe_prop(drink_data, "ResultAlcohol", 0)) or 0
end

function state_reader:read_drink_effects(drink_data)
    local effects = json.empty_array()
    if not is_valid(drink_data) then
        return effects
    end
    if safe_prop(drink_data, "bIsSpecial", false) == true then
        effects[#effects + 1] = "special"
    end
    local abv = read_drink_base_alcohol(drink_data)
    if abv <= 0 then
        effects[#effects + 1] = "sober"
    elseif abv >= 40 then
        effects[#effects + 1] = "high_proof"
    end
    local blessing_count = tonumber(safe_prop(drink_data, "AppliedBlessingCount", 0)) or 0
    if blessing_count > 0 then
        effects[#effects + 1] = "blessed_" .. tostring(blessing_count)
    end
    for _, eff in ipairs(safe_tarray(safe_prop(drink_data, "Effects", nil))) do
        if is_valid(eff) then
            local ok, cls_name = pcall(function()
                return eff:GetClass():GetFName():ToString()
            end)
            if ok and type(cls_name) == "string" and cls_name ~= "" then
                effects[#effects + 1] = cls_name
            end
        end
    end
    return effects
end

function state_reader:read_glasses(main_game, omniscient, runtime_ctx)
    local result = json.empty_array()
    local raw_handles = {}

    if not is_valid(main_game) then
        return result, raw_handles
    end
    local handler = safe_prop(main_game, "GlassPlacementHandler", nil)
    if not is_valid(handler) then
        return result, raw_handles
    end

    local board_glasses = safe_tarray(safe_prop(handler, "GlassesOnBoard", nil))

    -- Live UE 5.8 verified: GetDisplayIndex() returns signed coordinates (+1 Left, 0 Center, -1 Right),
    -- while GetGlassLeft()/GetGlassCenter()/GetGlassRight() return the canonical left-to-right actors.
    -- Sort deterministically Left -> Center -> Right and assign strictly unique 0..N-1 indices + position!
    local ok_gl, glass_left = safe_call(handler, "GetGlassLeft")
    local ok_gc, glass_center = safe_call(handler, "GetGlassCenter")
    local ok_gr, glass_right = safe_call(handler, "GetGlassRight")

    local function contains_uobj(list, obj)
        for _, existing in ipairs(list) do
            if same_uobj(existing, obj) then
                return true
            end
        end
        return false
    end

    local deduped = {}
    for _, g in ipairs(board_glasses) do
        if is_valid(g) and not contains_uobj(deduped, g) then
            deduped[#deduped + 1] = g
        end
    end

    -- Live UE 5.8 verified: during shuffle / rematch transitions, `GlassesOnBoard` can briefly contain
    -- 5-6 glass actors (previous turn's lingering actors alongside the 3 active tray glasses).
    -- When >3 distinct actors appear, select only the canonical tray slots (GetGlassLeft/Center/Right),
    -- falling back to non-hidden / newest 3 actors if slot getters are unavailable.
    local source_glasses = deduped
    if #deduped > 3 then
        local canonical = {}
        local slot_candidates = {
            [1] = (ok_gl and is_valid(glass_left)) and glass_left or nil,
            [2] = (ok_gc and is_valid(glass_center)) and glass_center or nil,
            [3] = (ok_gr and is_valid(glass_right)) and glass_right or nil,
        }
        for i = 1, 3 do
            local sg = slot_candidates[i]
            if sg ~= nil and not contains_uobj(canonical, sg) then
                canonical[#canonical + 1] = sg
            end
        end
        if #canonical >= 1 then
            source_glasses = canonical
        else
            local visible_only = {}
            for _, g in ipairs(deduped) do
                local ok_h, is_h = safe_call(g, "IsHidden")
                local hidden = (ok_h and is_h == true) or (safe_prop(g, "bActorHiddenInGame", false) == true)
                if not hidden then
                    visible_only[#visible_only + 1] = g
                end
            end
            local pool = (#visible_only >= 1) and visible_only or deduped
            if #pool > 3 then
                source_glasses = { pool[#pool - 2], pool[#pool - 1], pool[#pool] }
            else
                source_glasses = pool
            end
        end
    end

    local indexed = {}
    for pos, glass in ipairs(source_glasses) do
        if is_valid(glass) then
            local sort_rank = pos
            local position_label = nil
            if ok_gl and same_uobj(glass, glass_left) then
                sort_rank = 0
                position_label = "left"
            elseif ok_gc and same_uobj(glass, glass_center) then
                sort_rank = 1
                position_label = "center"
            elseif ok_gr and same_uobj(glass, glass_right) then
                sort_rank = 2
                position_label = "right"
            else
                local ok_idx, disp = safe_call(handler, "GetDisplayIndex", glass)
                if ok_idx and type(disp) == "number" then
                    -- +1 (left) -> -1, 0 (center) -> 0, -1 (right) -> +1
                    sort_rank = -disp
                    if disp > 0 then
                        position_label = "left"
                    elseif disp < 0 then
                        position_label = "right"
                    else
                        position_label = "center"
                    end
                end
            end
            indexed[#indexed + 1] = {
                sort_rank = sort_rank,
                orig_pos = pos,
                position = position_label,
                glass = glass,
            }
        end
    end

    table.sort(indexed, function(a, b)
        if a.sort_rank ~= b.sort_rank then
            return a.sort_rank < b.sort_rank
        end
        return a.orig_pos < b.orig_pos
    end)

    local peek_flags = runtime_ctx and runtime_ctx.goddess_peeked_this_turn or nil
    local opt_win = runtime_ctx and runtime_ctx.goddess_optional_window or nil
    -- Post-shuffle single peek ONLY: glasses are revealed ONLY while the post-shuffle window is open
    -- (never live-updated during goddess_turn after player trick cards mutate/swap glasses!).
    local shuffle_peek_active = (peek_flags and peek_flags.shuffle == true)
        and (opt_win and opt_win.open == true)
    local POSITION_FALLBACK = { [0] = "left", [1] = "center", [2] = "right" }

    for canonical_pos, entry in ipairs(indexed) do
        local glass = entry.glass
        local idx = canonical_pos - 1
        local position = entry.position or POSITION_FALLBACK[idx] or "center"
        raw_handles[idx] = glass

        local selected_by = safe_prop(glass, "SelectedBy", nil)
        local ok_sel, is_sel_drinker = safe_call(glass, "IsSelectedByDrinker")
        local ok_hid, is_hidden = safe_call(glass, "IsHidden")
        -- Authoritative C++ selection/hidden state only (BP_Glass_C.IsSelected can stay stale after Deselect()!)
        local consumed = (ok_sel and is_sel_drinker == true)
            or is_valid(selected_by)
            or (ok_hid and is_hidden == true)
            or (safe_prop(glass, "bActorHiddenInGame", false) == true)

        local opened_to_player = safe_prop(glass, "bIsOpenedToPlayer", false) == true

        -- Live UE 5.8 verified (Tournament #142/#144): ABCS_Glass.bIsKnownToPlayer & bIsKnownToBartender
        -- stay `true` after ShuffleDrinksOnBoard even while all 3 glasses show `?` on screen!
        -- `bIsOpenedToPlayer` (set by OpenToPlayer / cleared by CloseFromPlayer) is the authoritative
        -- per-glass reveal flag for Player.
        -- IMPORTANT (Anti-X-Ray Fog of War): `consumed == true` means a glass was picked up into the
        -- drinker's hand (or shattered) BEFORE both sides clink & drink — it is NOT revealed yet!
        -- Neither Player (if blind-picked) nor Goddess may see the contents of an unrevealed `consumed`
        -- glass during `goddess_turn`; actual drinks are publicly revealed only after settlement via
        -- `drink_history`. Goddess knows unconsumed hidden glasses ONLY via Hell Mode peek()!
        local known_by_player = opened_to_player
        local hyp = runtime_ctx and runtime_ctx.directives and runtime_ctx.directives.hypnosis
        local effect = hyp and hyp.active_effect
        local known_by_goddess = opened_to_player and type(effect) == "table"
            and effect.effect == "goddess_first" and effect.goddess_position == position
        -- Hell Mode post-shuffle peek reveals current base drink ONLY (never player-applied effects/modifiers!)
        local peeked_by_goddess = (not consumed) and shuffle_peek_active
        local effects_known_by_goddess = false

        local modifiers = json.empty_array()
        local mult = 1.0
        local eff_struct = safe_prop(glass, "EffectToDrink", nil)
        if eff_struct ~= nil then
            local ok_m, m_val = pcall(function() return eff_struct.Multiplier end)
            if ok_m and type(m_val) == "number" and m_val > 0 then
                mult = m_val
                if math.abs(mult - 1.0) > 0.001 then
                    modifiers[#modifiers + 1] = string.format("multiplier_x%.2g", mult)
                end
            end
        end
        if safe_prop(glass, "IsLieToPlayerWhenUnknown", false) == true then
            modifiers[#modifiers + 1] = "illusion_lie"
        end
        if opened_to_player then
            modifiers[#modifiers + 1] = "opened_face_up"
        end

        -- Source-level Fog of War: omit hidden drink fields when NEITHER seat knows/peeked the glass
        -- and debug.omniscient is false. When at least one seat knows/peeked (or omniscient=true),
        -- emit split base drink (abv_default) & effective drink (effective_abv/modifiers) so Python MCP
        -- Server's defense-in-depth projection serves each seat strictly its own knowledge.
        local reveal_contents = omniscient or known_by_player or known_by_goddess or peeked_by_goddess

        local drink_id = json.null
        local drink_name = json.null
        local abv_default = json.null
        local effective_abv = json.null
        local abv = json.null
        local tp = json.null
        local effects = json.empty_array()

        if reveal_contents then
            local drink_data = safe_prop(glass, "DrinkData", nil)
            if is_valid(drink_data) then
                local raw_id = safe_prop(drink_data, "DrinkID", nil)
                drink_id = safe_asset_id(drink_data, "DA_Drink", raw_id)
                local dname = safe_text(safe_prop(drink_data, "DrinkName", nil), "")
                if dname == "" then
                    dname = self:localize_key(drink_id, drink_id)
                end
                drink_name = dname

                local base_alc = read_drink_base_alcohol(drink_data)
                abv_default = math.floor(base_alc + 0.5)
                effective_abv = math.floor((base_alc * mult) + 0.5)
                abv = effective_abv
                local raw_tp = tonumber(safe_prop(drink_data, "TP", nil))
                if raw_tp ~= nil then
                    tp = math.floor(raw_tp)
                end
                effects = self:read_drink_effects(drink_data)
            end
        end

        result[#result + 1] = json.object({
            index = idx,
            position = position,
            consumed = consumed,
            known_by_player = known_by_player,
            known_by_goddess = known_by_goddess,
            peeked_by_goddess = peeked_by_goddess,
            effects_known_by_goddess = effects_known_by_goddess,
            drink_id = drink_id,
            drink_name = drink_name,
            abv_default = abv_default,
            effective_abv = effective_abv,
            abv = abv,
            tp = tp,
            effects = effects,
            modifiers = modifiers,
        })
    end

    return result, raw_handles
end

function state_reader:read_base_drinks_for_peek(main_game)
    -- Reads ONLY current base drink fields for unconsumed glasses (ZERO modifiers/effective_abv).
    local glasses = self:read_glasses(main_game, true, nil)
    local out = json.empty_array()
    for _, g in ipairs(glasses) do
        if g.consumed ~= true then
            out[#out + 1] = json.object({
                index = g.index,
                position = g.position,
                drink_id = g.drink_id,
                drink_name = g.drink_name,
                abv_default = g.abv_default,
                tp = g.tp,
            })
        end
    end
    return out
end

function state_reader:read_reroll_cost(main_game, runtime_ctx)
    local active_abilities = runtime_ctx and runtime_ctx.active_abilities or nil
    if active_abilities and is_valid(active_abilities.play_drink_to_board) then
        local rc = tonumber(safe_prop(active_abilities.play_drink_to_board, "RerollCost", nil))
        if rc ~= nil then
            return math.floor(rc)
        end
    end
    if is_valid(main_game) then
        local ok_rc, rc = safe_call(main_game, "GetRerollCost", 0)
        if ok_rc and type(rc) == "number" then
            return math.floor(rc)
        end
    end
    return json.null
end

function state_reader:read_dealt_drinks(main_game, runtime_ctx)
    local drinks = json.empty_array()
    local phase = runtime_ctx and runtime_ctx.phase or nil
    local opt_open = runtime_ctx and runtime_ctx.goddess_optional_window
        and runtime_ctx.goddess_optional_window.open == true
    if phase == "goddess_propose_rule"
        or phase == "player_respond_rule"
        or phase == "player_discard"
        or phase == "match_over"
        or (phase == "round_settlement" and not opt_open) then
        return drinks
    end
    -- After PlayDrinkToBoard confirms, prefer the exact 3 dealt drinks captured at confirm
    -- so internal DrinkDeck refills between rounds (which may temporarily have >3 items) never leak.
    if phase ~= nil and phase ~= "player_choose_drinks"
        and runtime_ctx and type(runtime_ctx.dealt_drinks) == "table" and #runtime_ctx.dealt_drinks > 0 then
        for i = 1, #runtime_ctx.dealt_drinks do
            drinks[i] = runtime_ctx.dealt_drinks[i]
        end
        return drinks
    end
    if is_valid(main_game) then
        local deck = safe_tarray(safe_prop(main_game, "DrinkDeck", nil))
        if #deck > 0 and (phase == nil or phase == "player_choose_drinks" or #deck <= 3) then
            for _, d in ipairs(deck) do
                if is_valid(d) then
                    local raw_id = safe_prop(d, "DrinkID", nil)
                    local did = safe_asset_id(d, "DA_Drink", raw_id)
                    local dname = safe_text(safe_prop(d, "DrinkName", nil), "")
                    if dname == "" then
                        dname = self:localize_key(did, did)
                    end
                    local abv = math.floor(read_drink_base_alcohol(d) + 0.5)
                    local tp = tonumber(safe_prop(d, "TP", 0)) or 0
                    local is_spec = safe_prop(d, "bIsSpecial", false) == true
                    drinks[#drinks + 1] = json.object({
                        drink_id = did,
                        drink_name = dname,
                        abv = abv,
                        tp = math.floor(tp),
                        is_special = is_spec,
                    })
                end
            end
        end
    end
    if #drinks == 0 and runtime_ctx and type(runtime_ctx.dealt_drinks) == "table" and #runtime_ctx.dealt_drinks > 0 then
        for i = 1, #runtime_ctx.dealt_drinks do
            drinks[i] = runtime_ctx.dealt_drinks[i]
        end
    end
    return drinks
end

function state_reader:read_economy_costs(main_game, runtime_ctx)
    local active_abilities = runtime_ctx and runtime_ctx.active_abilities or nil
    local reroll_cost = self:read_reroll_cost(main_game, runtime_ctx)
    local reroll_count = 0
    if active_abilities and is_valid(active_abilities.play_drink_to_board) then
        local rc = tonumber(safe_prop(active_abilities.play_drink_to_board, "RerollCount", nil))
        if rc ~= nil then
            reroll_count = math.floor(rc)
        end
    end

    local free_rerolls = json.null
    local reroll_schedule = json.empty_array()
    local rule_change_cost = json.null
    local rule_change_schedule = json.empty_array()
    local trick_tax_cost = 0

    if is_valid(main_game) then
        local ok_fr, fr = safe_call(main_game, "GetFreeChangeCountPerTurn")
        if ok_fr and type(fr) == "number" then
            free_rerolls = math.floor(fr)
        end
        for k = 0, 5 do
            local ok_rk, rk = safe_call(main_game, "GetRerollCost", k)
            if ok_rk and type(rk) == "number" then
                reroll_schedule[#reroll_schedule + 1] = math.floor(rk)
            else
                break
            end
        end
        local ok_fc, fc = safe_call(main_game, "GetFamRuleChangeCost")
        if ok_fc and type(fc) == "number" then
            rule_change_cost = math.floor(fc)
        end
        for k = 0, 5 do
            local ok_ck, ck = safe_call(main_game, "GetCoinChangeFamRuleCost", k)
            if ok_ck and type(ck) == "number" then
                rule_change_schedule[#rule_change_schedule + 1] = math.floor(ck)
            else
                break
            end
        end
        local ok_tt, tt = safe_call(main_game, "GetTrickUseCoinCost")
        if ok_tt and type(tt) == "number" then
            trick_tax_cost = math.floor(tt)
        end
    end

    -- Also cross-check active SuggestChangeRules WB_Choise displayed cost when present
    if active_abilities and is_valid(active_abilities.suggest_change_rules) then
        local wc = safe_prop(active_abilities.suggest_change_rules, "WB_Choise", nil)
        if is_valid(wc) then
            local left_uses = safe_prop(wc, "UseMoney", false) == true
            local right_uses = safe_prop(wc, "UseMoneyRight", false) == true
            if left_uses then
                local c = tonumber(safe_prop(wc, "UseMoneyCount", nil))
                if c ~= nil and c >= 0 then rule_change_cost = math.floor(c) end
            elseif right_uses then
                local c = tonumber(safe_prop(wc, "UseMoneyCountRight", nil))
                if c ~= nil and c >= 0 then rule_change_cost = math.floor(c) end
            end
        end
    end

    return {
        reroll_cost = reroll_cost,
        reroll_count = reroll_count,
        free_rerolls_per_turn = free_rerolls,
        reroll_cost_schedule = reroll_schedule,
        rule_change_cost = rule_change_cost,
        rule_change_cost_schedule = rule_change_schedule,
        trick_tax_cost = trick_tax_cost,
    }
end

function state_reader:read_souls(soul_sub, round_num)
    if not is_valid(soul_sub) then
        self._souls_cache = nil
        return json.empty_array()
    end

    local now = os.clock()
    local rn = tonumber(round_num) or 0
    if self._souls_cache ~= nil
        and self._souls_cache_sub == soul_sub
        and self._souls_cache_round == rn
        and (now - self._souls_cache_clock) < 2.0
        and type(LoopInGameThreadWithDelay) == "function" then
        return self._souls_cache
    end

    local out = json.empty_array()
    -- Safe C++ getter path (never iterate TMap AcquiredSoulCounts directly in Lua)
    local ok, all_souls = safe_call(soul_sub, "GetAllSouls")
    if not ok or all_souls == nil then
        return out
    end

    for _, soul in ipairs(safe_tarray(all_souls)) do
        if is_valid(soul) then
            local soul_fname = safe_prop(soul, "SoulID", nil)
            if soul_fname ~= nil then
                local ok_acq, acquired = safe_call(soul_sub, "IsSoulAcquired", soul_fname)
                if ok_acq and acquired == true then
                    local sid = safe_asset_id(soul, safe_text(soul_fname, "DA_Soul"))
                    local sname = safe_text(safe_prop(soul, "SoulName", nil), "")
                    if sname == "" then
                        sname = self:localize_key(safe_text(soul_fname, sid), sid)
                    end
                    local desc_main = safe_text(safe_prop(soul, "DescriptionMain", nil), "")
                    local desc_sub = safe_text(safe_prop(soul, "DescriptionSub", nil), "")
                    local desc = desc_main
                    if desc_sub ~= "" then
                        desc = (desc ~= "" and (desc .. " " .. desc_sub) or desc_sub)
                    end
                    local ok_cnt, cnt = safe_call(soul_sub, "GetSoulAcquiredCount", soul_fname)
                    local extra = json.empty_object()
                    if ok_cnt and type(cnt) == "number" and cnt > 1 then
                        extra.count = math.floor(cnt)
                    end
                    out[#out + 1] = json.object({
                        id = sid,
                        name = sname,
                        description = desc,
                        extra = extra,
                    })
                end
            end
        end
    end

    self._souls_cache = out
    self._souls_cache_clock = now
    self._souls_cache_round = rn
    self._souls_cache_sub = soul_sub
    return out
end

local function format_rank_label(rank_1based)
    local r = math.floor(tonumber(rank_1based) or 1)
    if r >= 4 then
        return "Lv.MAX"
    elseif r < 1 then
        r = 1
    end
    return string.format("Lv.%d", r)
end

function state_reader:read_skill_item_rank(skill_asset, progress_sub, main_game)
    if not is_valid(skill_asset) then
        return 1
    end
    local raw_id = tonumber(safe_prop(skill_asset, "SkillItemID", 0)) or 0
    -- Passive cards 0101..0104 (Demon's Liver) & 0201..0204 (Bad Buzz) encode tier 1..4 in ID
    if (raw_id >= 101 and raw_id <= 104) or (raw_id >= 201 and raw_id <= 204) then
        return raw_id % 100
    end
    -- C++ GetSkillRank / GetSkillRankByAsset / GetEffectiveTrickRank are 0-based:
    -- 0 = Lv.1, 1 = Lv.2, 2 = Lv.3, 3 = Lv.MAX (mapped to 1..4 for protocol clarity).
    local raw_rank = nil
    local lib = safe_static_find("/Script/Bacchus.Default__BCS_SkillDataFunctionLibrary")
    if is_valid(lib) and is_valid(main_game) then
        local ok_r2, eff_rank = safe_call(lib, "GetEffectiveTrickRank", main_game, skill_asset)
        if ok_r2 and type(eff_rank) == "number" then
            raw_rank = math.floor(eff_rank)
        end
    end
    if raw_rank == nil and is_valid(progress_sub) then
        local ok_r, r = safe_call(progress_sub, "GetSkillRankByAsset", skill_asset)
        if ok_r and type(r) == "number" then
            raw_rank = math.floor(r)
        elseif raw_id > 0 then
            local ok_ri, ri = safe_call(progress_sub, "GetSkillRank", raw_id)
            if ok_ri and type(ri) == "number" then
                raw_rank = math.floor(ri)
            end
        end
    end
    if raw_rank == nil then
        return 1
    end
    local rank_1based = raw_rank + 1
    if rank_1based < 1 then rank_1based = 1 end
    if rank_1based > 4 then rank_1based = 4 end
    return rank_1based
end

function state_reader:read_skill_item_description(skill_asset, progress_sub, main_game, rank_override)
    if not is_valid(skill_asset) then
        return ""
    end
    local asset_id = safe_asset_id(skill_asset, "DA_SkillItem", safe_prop(skill_asset, "SkillItemID", 0))
    -- Try localized text lookup by asset ID / SkillItemID
    local loc = self:localize_key(asset_id, "")
    if loc ~= "" and loc ~= asset_id then
        return loc
    end
    local rank_1based = rank_override or self:read_skill_item_rank(skill_asset, progress_sub, main_game)
    return format_rank_label(rank_1based)
end

function state_reader:read_native_hand_items(progress_sub)
    local ok, items = safe_call(progress_sub, "GetCurrentSkillItems")
    if ok and items ~= nil then
        return safe_tarray(items)
    end
    items = safe_prop(progress_sub, "CurrentSkillItems", nil)
    return items ~= nil and safe_tarray(items) or nil
end

function state_reader:read_player_hand(main_game, progress_sub, mod_hand)
    local hand = json.empty_array()
    local items = self:read_native_hand_items(progress_sub)
    if items == nil and is_valid(main_game) then
        local placement = safe_prop(main_game, "SkillItemPlacementHandler", nil)
        if is_valid(placement) then
            local ok_p, arr = safe_call(placement, "GetPlacementSkillItems")
            if ok_p and arr ~= nil then
                items = safe_tarray(arr)
            end
        end
    end
    items = items or {}

    local skill_lib = safe_static_find("/Script/Bacchus.Default__BCS_SkillDataFunctionLibrary")

    for i, item in ipairs(items) do
        if is_valid(item) then
            -- ABCS_SkillItem actor wraps SkillItemData; UBCS_SkillItemDataAsset is direct
            local asset = safe_prop(item, "SkillItemData", nil)
            if not is_valid(asset) then
                asset = item
            end

            local raw_id = safe_prop(asset, "SkillItemID", i)
            local card_id = safe_asset_id(asset, "DA_SkillItemV2", raw_id)
            local name = safe_text(safe_prop(asset, "ItemName", nil), "")
            if name == "" then
                name = self:localize_key(card_id, card_id)
            end
            local card_rank = self:read_skill_item_rank(asset, progress_sub, main_game)
            local desc = self:read_skill_item_description(asset, progress_sub, main_game, card_rank)

            -- Authoritative C++ playability check via UBCS_MainGameSubsystem:CanUseTrick
            local playable = (safe_prop(asset, "bCanSelect", true) == true)
                and (safe_prop(asset, "bIsSealed", false) ~= true)
            if is_valid(main_game) then
                local out_reason = { OutReason = 0 }
                local ok_can, can_res = safe_call(main_game, "CanUseTrick", asset, out_reason)
                if ok_can and type(can_res) == "boolean" then
                    playable = can_res
                elseif ok_can and type(out_reason.OutReason) == "number" then
                    playable = (out_reason.OutReason == 0)
                end
            end

            local req_alc = tonumber(safe_prop(asset, "RequiredAlcohol", 0)) or 0
            if is_valid(skill_lib) and is_valid(main_game) then
                local ok_ra, eff_alc = safe_call(skill_lib, "GetEffectiveTrickRequiredAlcohol", main_game, asset)
                if ok_ra and type(eff_alc) == "number" then
                    req_alc = math.floor(eff_alc)
                end
            end

            -- Per docs/reflection/game_api_map.md §2.3: bRequiresUnopenedGlass is only true on 0001 (查验),
            -- while 0004 (恶魔的祝福), 0006 (碎杯破局), and 0008 (天堂地狱) also require a secondary target glass!
            local raw_id_num = tonumber(raw_id) or -1
            local requires_target = (safe_prop(asset, "bRequiresUnopenedGlass", false) == true)
                or raw_id_num == 1 or raw_id_num == 4 or raw_id_num == 6 or raw_id_num == 8
                or card_id == "DA_SkillItemV2_0001" or card_id == "DA_SkillItemV2_0004"
                or card_id == "DA_SkillItemV2_0006" or card_id == "DA_SkillItemV2_0008"

            hand[#hand + 1] = json.object({
                index = i - 1,
                id = card_id,
                name = name,
                description = desc,
                rank = card_rank,
                playable = playable,
                requires_target_glass = requires_target,
                min_alcohol = req_alc,
            })
        end
    end

    for i, card in ipairs(mod_hand or {}) do
        hand[#hand + 1] = json.object({
            index = #items + i - 1,
            id = card.id,
            name = card.name,
            playable = card.playable == true,
            unplayable_reason = card.unplayable_reason,
            requires_target_glass = false,
            min_alcohol = card.min_alcohol,
            success_chance = card.success_chance,
        })
    end
    return hand
end

function state_reader:read_skill_item_choices(phase, progress_sub, main_game, runtime_ctx)
    local choices = json.empty_array()
    if phase ~= "player_choose_skill_item" then
        return choices
    end

    local seen = {}
    local idx = 0
    local function push_asset(asset)
        if not is_valid(asset) then
            return
        end
        local cid = safe_asset_id(asset, "DA_SkillItemV2", safe_prop(asset, "SkillItemID", idx))
        if not seen[cid] then
            seen[cid] = true
            local name = safe_text(safe_prop(asset, "ItemName", nil), cid)
            choices[#choices + 1] = json.object({
                id = cid,
                name = name,
                description = self:read_skill_item_description(asset, progress_sub, main_game),
                index = idx,
                extra = json.empty_object(),
            })
            idx = idx + 1
        end
    end

    -- 1. Live-verified GA_MainGameState_ChoiseSkillItem_C["SkillItem Optionss"] (double 'ss')
    local active_abilities = runtime_ctx and runtime_ctx.active_abilities or nil
    local bp_syms = self.cfg and self.cfg.probe_overrides and self.cfg.probe_overrides.bp_symbols or {}
    if active_abilities and is_valid(active_abilities.choose_skill_item) then
        local opts_prop = bp_syms.skill_options_prop or "SkillItem Optionss"
        for _, actor in ipairs(safe_tarray(safe_prop(active_abilities.choose_skill_item, opts_prop, nil))) do
            if is_valid(actor) then
                local asset = safe_prop(actor, "SkillItemData", nil)
                push_asset(is_valid(asset) and asset or actor)
            end
        end
    end

    -- 2. Live-verified GA_MainGameState_DrawCard_C["Skill Item Datas"]
    if #choices == 0 and active_abilities and is_valid(active_abilities.draw_card) then
        local draw_prop = bp_syms.draw_card_datas_prop or "Skill Item Datas"
        for _, asset in ipairs(safe_tarray(safe_prop(active_abilities.draw_card, draw_prop, nil))) do
            push_asset(asset)
        end
    end

    -- 3. Fallback: visible WB_MainGame_SkillCard_C widgets
    if #choices == 0 then
        local card_widgets = safe_find_all("WB_MainGame_SkillCard_C")
        for _, widget in ipairs(card_widgets) do
            local ok_vis, is_vis = safe_call(widget, "IsVisible")
            if (not ok_vis) or is_vis == true then
                local asset = safe_prop(widget, "SkillData", nil)
                push_asset(asset)
            end
        end
    end

    return choices
end

function state_reader:format_fam_rule_item(rule_asset, idx_opt)
    if not is_valid(rule_asset) then
        return nil
    end
    local raw_id = safe_prop(rule_asset, "SkillItemID", 0)
    local rid = safe_asset_id(rule_asset, "DA_FamSkillItem", raw_id)
    local rname = safe_text(safe_prop(rule_asset, "ItemName", nil), "")
    if rname == "" then
        rname = self:localize_key(rid, rid)
    end
    local rdesc = self:localize_key(rid .. "_Desc", "")
    local item = {
        id = rid,
        name = rname,
        description = rdesc,
        extra = json.object({
            required_fam_alcohol_percent = tonumber(safe_prop(rule_asset, "RequiredFamAlcoholPercent", 0)) or 0,
        }),
    }
    if idx_opt ~= nil then
        item.index = idx_opt
    end
    return json.object(item)
end

function state_reader.is_fivefold_pair(primary, partner)
    local a = safe_prop(primary, "SkillItemID", nil)
    local b = safe_prop(partner, "SkillItemID", nil)
    return (a == 1 and b == 2) or (a == 2 and b == 1)
end

function state_reader:read_active_fam_rules(main_game)
    local rules = json.empty_array()
    if not is_valid(main_game) then
        return rules
    end

    local seen = {}
    local ok_g, arr = safe_call(main_game, "GetCurrentFamSkills")
    local raw_list = (ok_g and arr ~= nil) and safe_tarray(arr) or safe_tarray(safe_prop(main_game, "CurrentFamSkills", nil))

    for _, asset in ipairs(raw_list) do
        local formatted = self:format_fam_rule_item(asset, nil)
        if formatted and not seen[formatted.id] then
            seen[formatted.id] = true
            rules[#rules + 1] = formatted
        end
    end

    local single = safe_prop(main_game, "CurrentFamSkill", nil)
    if is_valid(single) then
        local formatted = self:format_fam_rule_item(single, nil)
        if formatted and not seen[formatted.id] then
            seen[formatted.id] = true
            rules[#rules + 1] = formatted
        end
    end

    return rules
end

function state_reader:get_fam_rule_assets(main_game)
    -- Cache resolved UBCS_FamSkillItemDataAsset* pool (prefers MainGameRule soft refs,
    -- falls back to verified cooked paths DA_FamSkillItem_0001..0019 if TSoftObjectPtr is unresolvable).
    local assets = {}
    local seen = {}

    local rule_da = is_valid(main_game) and safe_prop(main_game, "MainGameRule", nil) or nil
    if is_valid(rule_da) then
        local soft_list = safe_tarray(safe_prop(rule_da, "FamSkillItemDataAssets", nil))
        for _, soft_entry in ipairs(soft_list) do
            local asset = resolve_soft_asset(soft_entry, "SkillItemID")
            if is_valid(asset) then
                local sid = safe_prop(asset, "SkillItemID", 0)
                if sid ~= nil and sid > 0 and not seen[sid] then
                    seen[sid] = true
                    assets[#assets + 1] = asset
                end
            end
        end
    end

    if #assets == 0 then
        local expected = self.cached_fam_rule_expected or 0
        if self.cached_fam_rules and #self.cached_fam_rules > 0 then
            for _, a in ipairs(self.cached_fam_rules) do
                if is_valid(a) then
                    assets[#assets + 1] = a
                end
            end
        end
        -- Reload full 1..19 pool if empty OR if UE 5.8 GC swept any previously cached DataAssets!
        if #assets == 0 or (expected > 0 and #assets < expected) then
            assets = {}
            self.cached_fam_rules = {}
            for i = 1, 19 do
                local path = string.format(
                    "/Game/Bacchus/Gameplay/MainGame/SkillItem/FamSkill/DA_FamSkillItem_%04d.DA_FamSkillItem_%04d",
                    i, i
                )
                local a = safe_static_find(path)
                if not is_valid(a) and LoadAsset ~= nil then
                    local ok_l, loaded = pcall(LoadAsset, path)
                    if ok_l and is_valid(loaded) then
                        a = loaded
                    end
                end
                if is_valid(a) and safe_prop(a, "bIsEnabled", true) ~= false then
                    assets[#assets + 1] = a
                    self.cached_fam_rules[#self.cached_fam_rules + 1] = a
                end
            end
            self.cached_fam_rule_expected = #self.cached_fam_rules
        end
    end

    return assets
end

function state_reader:read_candidate_fam_rules(main_game, progress_sub, goddess_alc_pct, cooling_rule_id)
    local options = json.empty_array()
    local asset_handles = {}
    if not is_valid(main_game) then
        return options, asset_handles
    end

    local unlocked_drinks = is_valid(progress_sub) and safe_prop(progress_sub, "UnlockedDrinks", nil) or nil
    local rule_assets = self:get_fam_rule_assets(main_game)
    local idx = 0
    local cooled_asset

    for _, asset in ipairs(rule_assets) do
        if is_valid(asset) then
            local allowed = (safe_prop(asset, "bIsEnabled", true) ~= false)
            local req_pct = tonumber(safe_prop(asset, "RequiredFamAlcoholPercent", 0)) or 0
            if allowed and goddess_alc_pct ~= nil and req_pct > goddess_alc_pct then
                allowed = false
            end
            if allowed and unlocked_drinks ~= nil then
                local ok_cond, cond_met = safe_call(asset, "IsAppearConditionMet", unlocked_drinks)
                if ok_cond and cond_met == false then
                    allowed = false
                end
            end
            if allowed then
                local formatted = self:format_fam_rule_item(asset, idx)
                if formatted and formatted.id == cooling_rule_id then
                    cooled_asset = asset
                elseif formatted then
                    options[#options + 1] = formatted
                    asset_handles[idx] = asset
                    asset_handles[formatted.id] = asset
                    idx = idx + 1
                end
            end
        end
    end

    -- A single unlocked rule must not leave the proposal screen without a move.
    if idx == 0 and cooled_asset then
        options[1] = self:format_fam_rule_item(cooled_asset, 0)
        asset_handles[0] = cooled_asset
        asset_handles[cooling_rule_id] = cooled_asset
    end
    return options, asset_handles
end

function state_reader:build_legal_actions(phase, glasses, player_state, goddess_state, main_game, runtime_ctx, economy)
    local player_actions = json.empty_array()
    local goddess_actions = json.empty_array()

    local unconsumed_indices = json.empty_array()
    for _, g in ipairs(glasses) do
        if g.consumed ~= true then
            unconsumed_indices[#unconsumed_indices + 1] = g.index
        end
    end

    if phase == "player_choose_drinks" then
        local rc = economy and economy.reroll_cost or nil
        if rc == json.null then rc = nil end
        local rcount = economy and economy.reroll_count or 0
        local coins = player_state.coins or 0
        local can_reroll = (rc == nil) or (coins >= rc)
        local decisions = json.array({ "confirm" })
        if can_reroll then
            decisions[#decisions + 1] = "reroll"
        end
        player_actions[#player_actions + 1] = json.object({
            tool = "respond_drink_deal",
            valid_decisions = decisions,
            reroll_cost = rc ~= nil and rc or json.null,
            reroll_count = rcount,
            can_reroll = can_reroll,
        })
    elseif phase == "player_turn" then
        local playable_cards = json.empty_array()
        local target_cards = json.empty_array()
        for _, card in ipairs(player_state.hand) do
            if card.playable == true and card.id ~= "MOD_HYPNOSIS" then
                playable_cards[#playable_cards + 1] = card.index
                if card.requires_target_glass == true then
                    target_cards[#target_cards + 1] = card.index
                end
            end
        end
        if #playable_cards > 0 then
            player_actions[#player_actions + 1] = json.object({
                tool = "play_trick_card",
                valid_card_indices = playable_cards,
                cards_requiring_target_glass = target_cards,
                valid_target_glasses = unconsumed_indices,
            })
        end
        if #unconsumed_indices > 0 then
            player_actions[#player_actions + 1] = json.object({
                tool = "select_glass",
                valid_glass_indices = unconsumed_indices,
            })
        end
    elseif phase == "player_select_glass" then
        if #unconsumed_indices > 0 then
            player_actions[#player_actions + 1] = json.object({
                tool = "select_glass",
                valid_glass_indices = unconsumed_indices,
            })
        end
    elseif phase == "player_choose_skill_item" then
        local item_indices = json.empty_array()
        for i, item in ipairs(player_state.skill_item_choices) do
            item_indices[#item_indices + 1] = (item.index ~= nil) and item.index or (i - 1)
        end
        player_actions[#player_actions + 1] = json.object({
            tool = "choose_skill_item",
            valid_item_indices = item_indices,
        })
    elseif phase == "player_respond_rule" then
        local decisions = json.array({ "accept" })
        local reject_cost = economy and economy.rule_change_cost or nil
        if reject_cost == json.null then reject_cost = nil end
        local coins = player_state.coins or 0
        local can_reject = false
        if reject_cost ~= nil then
            can_reject = (coins >= reject_cost)
        elseif is_valid(main_game) then
            local ok_cost, cost = safe_call(main_game, "GetFamRuleChangeCost")
            if ok_cost and type(cost) == "number" then
                reject_cost = math.floor(cost)
                can_reject = (coins >= reject_cost)
            else
                can_reject = (coins > 0)
            end
        elseif coins > 0 then
            can_reject = true
        end
        if can_reject then
            decisions[#decisions + 1] = "reject"
            decisions[#decisions + 1] = "reroll"
        end
        player_actions[#player_actions + 1] = json.object({
            tool = "respond_rule_proposal",
            valid_decisions = decisions,
            reject_cost = reject_cost ~= nil and reject_cost or json.null,
            can_reject = can_reject,
        })
    elseif phase == "player_discard" then
        -- discard_ctx is refreshed by action_executor:tick_hand_overflow() while the prompt is open.
        local dctx = runtime_ctx and runtime_ctx.discard_ctx or nil
        local valid = json.empty_array()
        if type(dctx) == "table" and type(dctx.valid_indices) == "table" then
            for _, vi in ipairs(dctx.valid_indices) do
                valid[#valid + 1] = vi
            end
        else
            for _, card in ipairs(player_state.hand) do
                valid[#valid + 1] = card.index
            end
        end
        local required = (player_state.discard_required ~= nil and player_state.discard_required > 0)
            and player_state.discard_required or 1
        player_actions[#player_actions + 1] = json.object({
            tool = "discard_cards",
            required_count = required,
            valid_card_indices = valid,
            hand_limit = (player_state.hand_limit ~= nil and player_state.hand_limit ~= json.null)
                and player_state.hand_limit or json.null,
        })
    elseif phase == "goddess_turn" then
        -- Balanced Single-Peek Rule: peek() is strictly post-shuffle window ONLY (never advertised in goddess_turn)
        if #unconsumed_indices > 0 then
            goddess_actions[#goddess_actions + 1] = json.object({
                tool = "select_glass",
                valid_glass_indices = unconsumed_indices,
            })
        end
    elseif phase == "goddess_propose_rule" then
        local rule_indices = json.empty_array()
        local rule_ids = json.empty_array()
        for i, r in ipairs(goddess_state.rule_proposal_options) do
            rule_indices[#rule_indices + 1] = (r.index ~= nil) and r.index or (i - 1)
            rule_ids[#rule_ids + 1] = r.id
        end
        goddess_actions[#goddess_actions + 1] = json.object({
            tool = "propose_rule",
            param = "rule_index_or_id",
            valid_rule_indices = rule_indices,
            valid_rule_ids = rule_ids,
        })
    end

    return json.object({
        player = player_actions,
        goddess = goddess_actions,
    })
end

--- Protocol v1.2 directive system (docs/directive_system_design.md §7.2, contract §6.2): fold the
--- executor's `runtime_ctx.directive_legal` merge rules into the native legal_actions lists.
--- action_executor owns the policy (it holds the directives instance); this only rewrites entries:
--- tokens are objects with a `tool` key, exactly like the native ones.
local function merge_directive_legal_actions(phase, glasses, player_state, player_actions, goddess_actions, runtime_ctx)
    local dl = runtime_ctx and runtime_ctx.directive_legal
    if type(dl) ~= "table" then
        return player_actions, goddess_actions
    end

    local function keep_only(list, keep)
        local out = json.empty_array()
        for _, entry in ipairs(list) do
            if keep(entry) then
                out[#out + 1] = entry
            end
        end
        return out
    end

    local function filter_indices(indices, keep)
        local out = json.empty_array()
        for _, idx in ipairs(indices) do
            if keep(idx) then
                out[#out + 1] = idx
            end
        end
        return out
    end

    -- Player seat
    if dl.player_only_choose then
        local ce = dl.choose_effect
        player_actions = json.array({ json.object({
            tool = "choose_hypnosis_effect",
            valid_effects = ce.valid_effects,
            valid_target_positions = ce.valid_target_positions,
        }) })
    else
        local glass_blocked = dl.player_glass_blocked or {}
        if dl.player_select_blocked or next(glass_blocked) ~= nil then
            player_actions = keep_only(player_actions, function(entry)
                if entry.tool ~= "select_glass" then
                    return true
                end
                if dl.player_select_blocked then
                    return false
                end
                entry.valid_glass_indices = filter_indices(entry.valid_glass_indices, function(idx)
                    return not glass_blocked[idx]
                end)
                return #entry.valid_glass_indices > 0
            end)
        end
        local card_blocked = dl.player_card_blocked or {}
        if dl.player_cards_all_blocked or next(card_blocked) ~= nil then
            local card_id_by_index = {}
            for _, card in ipairs(player_state.hand) do
                card_id_by_index[card.index] = card.id
            end
            player_actions = keep_only(player_actions, function(entry)
                if entry.tool ~= "play_trick_card" then
                    return true
                end
                local still_valid = {}
                entry.valid_card_indices = filter_indices(entry.valid_card_indices, function(idx)
                    local blocked = dl.player_cards_all_blocked or card_blocked[card_id_by_index[idx]]
                    if not blocked then
                        still_valid[idx] = true
                    end
                    return not blocked
                end)
                entry.cards_requiring_target_glass = filter_indices(entry.cards_requiring_target_glass, function(idx)
                    return still_valid[idx] == true
                end)
                return #entry.valid_card_indices > 0
            end)
        end
        if dl.play_hypnosis then
            player_actions[#player_actions + 1] = json.object({
                tool = "play_hypnosis", success_chance = dl.play_hypnosis.success_chance,
            })
        end
        if dl.offer_deal then
            player_actions[#player_actions + 1] = json.object({
                tool = "offer_deal",
                valid_deal_kinds = dl.offer_deal.valid_deal_kinds,
                min_price = dl.offer_deal.min_price,
                max_price = dl.offer_deal.max_price,
            })
        end
    end
    if dl.respond_deal_counter then
        player_actions[#player_actions + 1] = json.object({
            tool = "respond_deal_counter",
            deal_id = dl.respond_deal_counter.deal_id,
            counter_price = dl.respond_deal_counter.counter_price,
        })
    end

    -- Goddess seat
    if dl.goddess_glass_allowed then
        local allowed = {}
        for _, pos in ipairs(dl.goddess_glass_allowed) do
            for _, g in ipairs(glasses) do
                if g.position == pos then
                    allowed[g.index] = true
                end
            end
        end
        goddess_actions = keep_only(goddess_actions, function(entry)
            if entry.tool ~= "select_glass" then
                return true
            end
            entry.valid_glass_indices = filter_indices(entry.valid_glass_indices, function(idx)
                return allowed[idx] == true
            end)
            return #entry.valid_glass_indices > 0
        end)
    end
    if dl.push_glass then
        goddess_actions[#goddess_actions + 1] = json.object({
            tool = "push_glass",
            valid_glass_indices = dl.push_glass.valid_glass_indices,
            via_deal = dl.push_glass.via_deal == true,
        })
    end
    if dl.respond_deal then
        goddess_actions[#goddess_actions + 1] = json.object({
            tool = "respond_deal",
            deal_id = dl.respond_deal.deal_id,
            deal_kind = dl.respond_deal.deal_kind,
            price = dl.respond_deal.price,
            text = dl.respond_deal.text,
        })
    end

    return player_actions, goddess_actions
end

function state_reader:start_new_match_id()
    self.match_counter = self.match_counter + 1
    self.active_match_id = string.format("match_%03d_%d", self.match_counter, os.time())
    return self.active_match_id
end

--- Read a complete RawStateSnapshot body from UE 5.8 (must be called on game thread).
--- `runtime_ctx` provides hook-tracked phase/decision_id/winner/pending overrides from action_executor.
function state_reader:read_snapshot(runtime_ctx, omniscient)
    runtime_ctx = runtime_ctx or {}
    local main_game, progress_sub, soul_sub, game_mode = self:get_subsystems()
    local in_match = self:is_in_match(main_game, game_mode)

    if in_match and not self.active_match_id then
        self:start_new_match_id()
    elseif not in_match then
        self.active_match_id = nil
    end

    local round_num = 0
    local turn_num = 0
    if is_valid(main_game) then
        local ok_r, r = safe_call(main_game, "GetCurrentRoundNumber")
        if ok_r and type(r) == "number" then
            round_num = math.floor(r)
        end
        turn_num = math.floor(tonumber(safe_prop(main_game, "CurrentTurn", 0)) or 0)
    end
    if round_num == 0 and is_valid(progress_sub) then
        round_num = math.floor(tonumber(safe_prop(progress_sub, "CurrentRound", 0)) or 0)
    end

    local phase = runtime_ctx.phase
    if not phase then
        phase = in_match and "round_settlement" or "idle"
    end
    local meta = PHASE_METADATA[phase] or { active_seat = nil, decision_type = nil }
    local active_seat = runtime_ctx.active_seat ~= nil and runtime_ctx.active_seat or meta.active_seat
    local decision_type = runtime_ctx.decision_type ~= nil and runtime_ctx.decision_type or meta.decision_type
    local decision_id = runtime_ctx.decision_id
    local winner = runtime_ctx.winner

    -- Player & Goddess DrinkerStatusComponent
    local p_alc, p_max, p_stage = 0, 100, "A"
    local g_alc, g_max, g_stage = 0, 100, "A"
    local p_busted, g_busted = false, false

    if is_valid(main_game) then
        local p_drinker = safe_prop(main_game, "Player", nil)
        local p_status = is_valid(p_drinker) and safe_prop(p_drinker, "DrinkerStatus", nil) or nil
        if is_valid(p_status) then
            p_alc = math.floor(tonumber(safe_prop(p_status, "AlcoholCurrent", 0)) or 0)
            p_max = math.floor(tonumber(safe_prop(p_status, "AlcoholMax", 100)) or 100)
            p_stage = alcohol_stage_from_drinker(p_status, p_alc, p_max)
            p_busted = safe_prop(p_status, "bBusted", false) == true
        end

        local b_drinker = safe_prop(main_game, "Bartender", nil)
        local b_status = is_valid(b_drinker) and safe_prop(b_drinker, "DrinkerStatus", nil) or nil
        if is_valid(b_status) then
            g_alc = math.floor(tonumber(safe_prop(b_status, "AlcoholCurrent", 0)) or 0)
            g_max = math.floor(tonumber(safe_prop(b_status, "AlcoholMax", 100)) or 100)
            g_stage = alcohol_stage_from_drinker(b_status, g_alc, g_max)
            g_busted = safe_prop(b_status, "bBusted", false) == true
        end
    end

    -- Progression: candles (LP), coins, max alcohol, player level, initial hand count, difficulty
    local p_candles, p_max_candles, p_coins = 3, 3, 0
    local p_level = nil
    local p_initial_hand_count = nil
    local game_difficulty = "normal"
    if is_valid(progress_sub) then
        local ok_lp, lp = safe_call(progress_sub, "GetLP")
        p_candles = math.floor(tonumber(ok_lp and lp or safe_prop(progress_sub, "CurrentLP", 3)) or 3)
        local ok_mlp, mlp = safe_call(progress_sub, "GetMaxLP")
        p_max_candles = math.floor(tonumber(ok_mlp and mlp or safe_prop(progress_sub, "CurrentMaxLP", 3)) or 3)
        local ok_c, c = safe_call(progress_sub, "GetCoin")
        p_coins = math.floor(tonumber(ok_c and c or safe_prop(progress_sub, "CurrentCoins", 0)) or 0)
        if p_max <= 0 then
            local ok_am, am = safe_call(progress_sub, "GetAlcoholMax")
            p_max = math.floor(tonumber(ok_am and am or safe_prop(progress_sub, "CurrentAlcoholMax", 100)) or 100)
        end
        local ok_pl, pl = safe_call(progress_sub, "GetPlayerLevel")
        if ok_pl and type(pl) == "number" and pl > 0 then
            p_level = math.floor(pl)
        else
            local raw_pl = tonumber(safe_prop(progress_sub, "CurrentPlayerLevel", nil))
            if raw_pl ~= nil and raw_pl > 0 then
                p_level = math.floor(raw_pl)
            end
        end
        local ok_ih, ih = safe_call(progress_sub, "GetInitialActiveTrickCount")
        if ok_ih and type(ih) == "number" and ih >= 0 then
            p_initial_hand_count = math.floor(ih)
        else
            local raw_ih = tonumber(safe_prop(progress_sub, "InitialActiveTrickCount", nil))
            if raw_ih ~= nil and raw_ih >= 0 then
                p_initial_hand_count = math.floor(raw_ih)
            end
        end
    end
    local pb_cfg_for_difficulty = (runtime_ctx.pure_battle_mode == true) and runtime_ctx.pure_battle_config or nil
    game_difficulty = read_difficulty(progress_sub, pb_cfg_for_difficulty)

    local g_candles = g_busted and 0 or 1
    local g_max_candles = 1
    if is_valid(main_game) then
        -- If bartender has LP/candle equivalent in future rounds, default 1 candle per round duel
        g_candles = g_busted and 0 or 1
    end

    -- Glasses + Fog of War (Protocol v1.1 split base drink vs effects + position)
    local glasses, glass_handles = self:read_glasses(main_game, omniscient == true, runtime_ctx)
    local economy = self:read_economy_costs(main_game, runtime_ctx)
    local dealt_drinks = self:read_dealt_drinks(main_game, runtime_ctx)

    local peeked_flags = runtime_ctx.goddess_peeked_this_turn or {}
    local goddess_peeked_this_turn = json.object({
        shuffle = peeked_flags.shuffle == true,
        select = peeked_flags.select == true,
    })

    local opt_win_out = json.null
    if type(runtime_ctx.goddess_optional_window) == "table" then
        local ow = runtime_ctx.goddess_optional_window
        opt_win_out = json.object({
            window = ow.window or "shuffle",
            window_id = ow.window_id or "",
            open = ow.open == true,
            opened_at = tonumber(ow.opened_at) or 0,
            can_peek = ow.can_peek ~= false,
        })
    end

    local function copy_array_or_empty(src)
        local out = json.empty_array()
        if type(src) == "table" then
            for i = 1, #src do
                out[i] = src[i]
            end
        end
        return out
    end

    -- Player hand, souls, skill item choices
    local p_souls = self:read_souls(soul_sub, round_num)
    local hypnosis = runtime_ctx.directives and runtime_ctx.directives.hypnosis
    local p_hand = self:read_player_hand(main_game, progress_sub, hypnosis and hypnosis.mod_hand)
    if hypnosis and hypnosis.pukey_kiss and hypnosis.pukey_kiss.active then
        for _, card in ipairs(p_hand) do
            if card.id == "DA_SkillItemV2_0009" then
                card.description = "梵已有防备。50% 将你的增醉全部转给梵，50% 平分你的增醉（奇数多 1 点归你）。清牌规则不变。"
            end
        end
    end
    local p_choices = self:read_skill_item_choices(phase, progress_sub, main_game, runtime_ctx)

    -- Goddess active rules, pending proposal, and candidate options
    local g_active_rules = self:read_active_fam_rules(main_game)
    local g_pending_rule = json.null
    if is_valid(main_game) then
        local suggested = safe_prop(main_game, "LastSuggestedFamSkill", nil)
        local partner = safe_prop(main_game, "LastSuggestedFamSkillPartner", nil)
        if not is_valid(suggested) then
            suggested = safe_prop(main_game, "PendingNextFamSkill", nil)
            partner = safe_prop(main_game, "PendingNextFamSkillPartner", nil)
        end
        if is_valid(suggested) and (phase == "player_respond_rule" or phase == "goddess_propose_rule") then
            local fmt = self:format_fam_rule_item(suggested, nil)
            if fmt then
                if economy and economy.rule_change_cost ~= nil and economy.rule_change_cost ~= json.null then
                    fmt.extra = fmt.extra or json.object({})
                    fmt.extra.reject_cost = economy.rule_change_cost
                end
                fmt.extra.partner = self:format_fam_rule_item(partner)
                if runtime_ctx.directives and runtime_ctx.directives.enabled
                    and state_reader.is_fivefold_pair(suggested, partner) then
                    fmt.extra.combined_multiplier = 5
                end
                g_pending_rule = fmt
            end
        end
    end

    local g_rule_options = json.empty_array()
    local rule_handles = {}
    if phase == "goddess_propose_rule" or omniscient == true then
        local g_pct = (g_max > 0) and math.floor((g_alc * 100) / g_max) or 0
        g_rule_options, rule_handles = self:read_candidate_fam_rules(main_game, progress_sub, g_pct, runtime_ctx.cooling_rule_id)
    end

    -- v1.2: Femme rule gauge (docs/directive_system_design.md §7.1 goddess.rule_gauge)
    local g_rule_gauge = json.null
    if is_valid(main_game) then
        local ok_gv, gauge_value = safe_call(main_game, "GetFamRuleGauge")
        if not (ok_gv and type(gauge_value) == "number") then
            gauge_value = tonumber(safe_prop(main_game, "FamRuleGauge", nil))
        end
        local ok_gm, gauge_max = safe_call(main_game, "GetFamRuleGaugeMax")
        if type(gauge_value) == "number" and ok_gm and type(gauge_max) == "number" then
            g_rule_gauge = json.object({ value = math.floor(gauge_value), max = math.floor(gauge_max) })
        end
    end

    -- Hand limit (UBCS_PlayerProgressSubsystem:GetHandLimit(): per-player-level HandLimit + soul/difficulty bonus)
    -- and pending overflow-discard count (only non-zero while phase == "player_discard").
    local p_hand_limit = nil
    if is_valid(progress_sub) then
        local ok_hl, hl = safe_call(progress_sub, "GetHandLimit")
        if ok_hl and type(hl) == "number" and hl > 0 then
            p_hand_limit = math.floor(hl)
        end
    end
    local p_discard_required = 0
    if phase == "player_discard" then
        local dctx = runtime_ctx.discard_ctx
        if type(dctx) == "table" then
            if tonumber(dctx.required_count) then
                p_discard_required = math.max(1, math.floor(tonumber(dctx.required_count)))
            end
            if p_hand_limit == nil and tonumber(dctx.hand_limit) then
                p_hand_limit = math.floor(tonumber(dctx.hand_limit))
            end
        end
        if p_discard_required <= 0 then
            p_discard_required = math.max(1, #p_hand - (p_hand_limit or #p_hand))
        end
    end

    local player_state = json.object({
        alcohol = p_alc,
        max_alcohol = p_max,
        intoxication_stage = p_stage,
        candles = p_candles,
        max_candles = p_max_candles,
        coins = p_coins,
        level = p_level or json.null,
        initial_hand_count = (p_initial_hand_count ~= nil) and p_initial_hand_count or json.null,
        souls = p_souls,
        hand = p_hand,
        hand_limit = p_hand_limit or json.null,
        discard_required = p_discard_required,
        skill_item_choices = p_choices,
        drink_history = copy_array_or_empty(runtime_ctx.player_drink_history),
        special_drinks_drunk = copy_array_or_empty(runtime_ctx.player_special_drinks_drunk),
        tricks_used = copy_array_or_empty(runtime_ctx.player_tricks_used),
    })

    local goddess_state = json.object({
        alcohol = g_alc,
        max_alcohol = g_max,
        intoxication_stage = g_stage,
        candles = g_candles,
        max_candles = g_max_candles,
        souls = json.empty_array(),
        active_rules = g_active_rules,
        rule_proposal_options = g_rule_options,
        pending_rule_proposal = g_pending_rule,
        rule_gauge = g_rule_gauge,
        drink_history = copy_array_or_empty(runtime_ctx.goddess_drink_history),
        shuffle_peek_memory = (type(runtime_ctx.shuffle_peek_memory) == "table")
            and runtime_ctx.shuffle_peek_memory
            or json.null,
    })

    local peek_blocked_reason = runtime_ctx.goddess_peek_blocked_reason
    if peek_blocked_reason == nil and type(g_active_rules) == "table" and #g_active_rules > 0 then
        peek_blocked_reason = "rule_active_turn"
    end

    local legal_actions = self:build_legal_actions(phase, glasses, player_state, goddess_state, main_game, runtime_ctx, economy)
    local merged_player, merged_goddess = merge_directive_legal_actions(
        phase, glasses, player_state, legal_actions.player, legal_actions.goddess, runtime_ctx
    )
    legal_actions = json.object({ player = merged_player, goddess = merged_goddess })

    local pure_battle_config_out = json.null
    if runtime_ctx.pure_battle_mode == true and type(runtime_ctx.pure_battle_config) == "table" then
        local pbc = runtime_ctx.pure_battle_config
        local temp_arr = json.empty_array()
        if type(pbc.temp_souls) == "table" then
            for i = 1, #pbc.temp_souls do
                temp_arr[i] = pbc.temp_souls[i]
            end
        end
        local pb_mode = (pbc.goddess_hp_mode == "endless") and "endless" or "fixed"
        pure_battle_config_out = json.object({
            difficulty = (pbc.difficulty == "hard") and "hard" or "normal",
            goddess_hp_mode = pb_mode,
            goddess_fixed_hp = (pb_mode ~= "endless" and tonumber(pbc.goddess_fixed_hp))
                and math.floor(tonumber(pbc.goddess_fixed_hp)) or json.null,
            endless_round = (pb_mode == "endless" and tonumber(runtime_ctx.endless_round))
                and math.floor(tonumber(runtime_ctx.endless_round)) or json.null,
            virtue_souls_count = math.floor(tonumber(pbc.virtue_souls_count) or 0),
            gold_silver_souls_count = math.floor(tonumber(pbc.gold_silver_souls_count) or 0),
            temp_souls = temp_arr,
        })
    end

    local snapshot_body = {
        game = json.object({
            in_match = in_match,
            match_id = self.active_match_id or json.null,
            round_number = round_num,
            turn_number = turn_num,
            phase = phase,
            active_seat = active_seat or json.null,
            decision_id = decision_id or json.null,
            decision_type = decision_type or json.null,
            winner = winner or json.null,
            difficulty = game_difficulty,
            pure_battle_mode = (runtime_ctx.pure_battle_mode == true),
            fast_forward = (runtime_ctx.fast_forward == true),
            pure_battle_config = pure_battle_config_out,
        }),
        goddess_optional_window = opt_win_out,
        table = json.object({
            glasses = glasses,
            goddess_peeked_this_turn = goddess_peeked_this_turn,
            goddess_peek_blocked_reason = peek_blocked_reason or json.null,
            reroll_cost = economy.reroll_cost,
            reroll_count = economy.reroll_count,
            free_rerolls_per_turn = economy.free_rerolls_per_turn,
            reroll_cost_schedule = economy.reroll_cost_schedule,
            rule_change_cost = economy.rule_change_cost,
            rule_change_cost_schedule = economy.rule_change_cost_schedule,
            trick_tax_cost = economy.trick_tax_cost,
            dealt_drinks = dealt_drinks,
        }),
        player = player_state,
        goddess = goddess_state,
        legal_actions = legal_actions,
        -- v1.2 directive system block (docs/directive_system_design.md §7.1); pre-v1.2 bridges omit it
        directives = runtime_ctx.directives,
    }

    -- Deterministic fingerprint for dirty detection (excludes timestamps/seq)
    local fingerprint = json.encode(snapshot_body)

    local handles = {
        main_game = main_game,
        progress = progress_sub,
        souls = soul_sub,
        glasses = glass_handles,
        rules = rule_handles,
        player_busted = p_busted,
        goddess_busted = g_busted,
    }

    return snapshot_body, fingerprint, handles
end

--- Strict Fog-of-War perspective projection helper (mirrors mcp_server/fog_of_war.py).
--- Produces strictly isolated `player_view` or `goddess_view` tables unless `omniscient == true`.
function state_reader.project_seat_view(snapshot_body, seat, omniscient)
    local is_omni = (omniscient == true)
    local glasses_out = json.empty_array()

    for _, g in ipairs(snapshot_body.table.glasses) do
        local known
        if seat == "player" then
            known = (g.known_by_player == true)
        else
            known = (g.known_by_goddess == true) or (g.peeked_by_goddess == true)
        end
        local base_abv = (g.abv_default ~= nil) and g.abv_default or g.abv
        local eff_abv = (g.effective_abv ~= nil) and g.effective_abv or g.abv
        local entry = {
            index = g.index,
            position = g.position,
            consumed = g.consumed,
            known = known,
        }
        if is_omni then
            entry.known_by_player = g.known_by_player
            entry.known_by_goddess = g.known_by_goddess
            entry.peeked_by_goddess = g.peeked_by_goddess
            entry.effects_known_by_goddess = g.effects_known_by_goddess
            entry.drink_id = g.drink_id
            entry.drink_name = g.drink_name
            entry.abv_default = base_abv
            entry.effective_abv = eff_abv
            entry.abv = eff_abv
            entry.tp = g.tp
            entry.effects = g.effects
            entry.modifiers = g.modifiers
        elseif seat == "player" then
            entry.modifiers = g.modifiers
            if known then
                entry.drink_id = g.drink_id
                entry.drink_name = g.drink_name
                entry.abv_default = base_abv
                entry.effective_abv = eff_abv
                entry.abv = eff_abv
                entry.tp = g.tp
                entry.effects = g.effects
            else
                entry.drink_id = json.null
                entry.drink_name = json.null
                entry.abv_default = json.null
                entry.effective_abv = json.null
                entry.abv = json.null
                entry.tp = json.null
                entry.effects = json.empty_array()
            end
        else
            -- Goddess perspective: split base drink vs player-applied effects
            local effects_visible = (g.effects_known_by_goddess == true)
            if effects_visible then
                entry.drink_id = g.drink_id
                entry.drink_name = g.drink_name
                entry.abv_default = base_abv
                entry.effective_abv = eff_abv
                entry.abv = eff_abv
                entry.tp = g.tp
                entry.effects = g.effects
                entry.modifiers = g.modifiers
            elseif known then
                entry.drink_id = g.drink_id
                entry.drink_name = g.drink_name
                entry.abv_default = base_abv
                entry.abv = base_abv
                entry.tp = g.tp
            else
                entry.drink_id = json.null
                entry.drink_name = json.null
                entry.abv_default = json.null
                entry.abv = json.null
                entry.tp = json.null
            end
        end
        glasses_out[#glasses_out + 1] = json.object(entry)
    end

    local p_view = {
        alcohol = snapshot_body.player.alcohol,
        max_alcohol = snapshot_body.player.max_alcohol,
        intoxication_stage = snapshot_body.player.intoxication_stage,
        candles = snapshot_body.player.candles,
        max_candles = snapshot_body.player.max_candles,
        coins = snapshot_body.player.coins,
        souls = snapshot_body.player.souls,
        hand_count = #snapshot_body.player.hand,
    }
    if seat == "player" or is_omni then
        p_view.level = snapshot_body.player.level
        p_view.initial_hand_count = snapshot_body.player.initial_hand_count
        p_view.hand_limit = snapshot_body.player.hand_limit
        p_view.hand = snapshot_body.player.hand
        p_view.skill_item_choices = snapshot_body.player.skill_item_choices
    end

    local g_view = {
        alcohol = snapshot_body.goddess.alcohol,
        max_alcohol = snapshot_body.goddess.max_alcohol,
        intoxication_stage = snapshot_body.goddess.intoxication_stage,
        candles = snapshot_body.goddess.candles,
        max_candles = snapshot_body.goddess.max_candles,
        souls = snapshot_body.goddess.souls,
        active_rules = snapshot_body.goddess.active_rules,
        pending_rule_proposal = snapshot_body.goddess.pending_rule_proposal,
    }
    if seat == "goddess" or is_omni then
        g_view.rule_proposal_options = snapshot_body.goddess.rule_proposal_options
    end

    return json.object({
        perspective = seat,
        omniscient_debug = is_omni,
        game = snapshot_body.game,
        glasses = glasses_out,
        player = json.object(p_view),
        goddess = json.object(g_view),
        legal_actions = (seat == "player") and snapshot_body.legal_actions.player or snapshot_body.legal_actions.goddess,
    })
end

state_reader.make_fname_safe = make_fname_safe
state_reader.safe_fname_str = safe_fname_str
state_reader.is_valid = is_valid
state_reader.same_uobj = same_uobj
state_reader.alcohol_stage_from_drinker = alcohol_stage_from_drinker
state_reader.read_drink_base_alcohol = read_drink_base_alcohol
state_reader.read_difficulty = read_difficulty
state_reader.safe_asset_id = safe_asset_id
state_reader.safe_prop = safe_prop
state_reader.safe_call = safe_call
state_reader.safe_text = safe_text
state_reader.safe_tarray = safe_tarray
state_reader.safe_find_first = safe_find_first
state_reader.safe_find_all = safe_find_all
state_reader.safe_static_find = safe_static_find
state_reader.PHASE_METADATA = PHASE_METADATA

return state_reader
