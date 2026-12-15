local reader = require("state_reader")
local prethink = {}

local is_valid = reader.is_valid
local same_uobj = reader.same_uobj
local safe_call = reader.safe_call
local safe_prop = reader.safe_prop
local safe_find_first = reader.safe_find_first
local safe_find_all = reader.safe_find_all

-- ============================================================================
-- 3-Stage AI Pre-Thinking Latency Speedup Pipeline
-- Stage 1: Early goddess_shuffle_window at ShuffleDrinksOnBoard start + deferred visuals
-- Stage 2: Early goddess_propose_rule during Cheer / DrawCard animations
-- Stage 3: Early goddess_turn during Player's glass pickup animation
-- ============================================================================

function prethink:is_prethink_enabled(stage_key)
    local gcfg = self.cfg and self.cfg.goddess or nil
    if type(gcfg) == "table" and gcfg[stage_key] == false then
        return false
    end
    return true
end

function prethink:clear_shuffle_visual_state()
    self.shuffle_anim_active = false
    self.shuffle_ability = nil
    self.shuffle_visuals_deferred = false
    self.deferred_shuffle_visuals = nil
end

function prethink:clear_all_prethink_state()
    self:clear_shuffle_visual_state()
    self.shuffle_prethink_table_gen = nil
    self.prethink_rule = nil
    self.prethink_rule_committed = nil
    self.prethink_rule_offered_this_table = false
    self.prethink_rule_bypass_once = false
    self.triple_rule_active_this_table = false
    self.prethink_glass = nil
    self.buffered_goddess_glass_is_prethink = false
    self.prethink_glass_attempted_this_table = false
    self.player_played_twohand_this_table = false
    self.player_played_bell_this_table = false
end

function prethink:ensure_deferred_shuffle_visuals()
    if type(self.deferred_shuffle_visuals) ~= "table" then
        self.deferred_shuffle_visuals = {
            peek_banner = nil,
            dialogues = {},
            voices = {},
            directive_events = {},
        }
    end
    return self.deferred_shuffle_visuals
end

function prethink:flush_deferred_shuffle_visuals(reason)
    if not self.shuffle_visuals_deferred and self.deferred_shuffle_visuals == nil then
        return false
    end
    local q = self.deferred_shuffle_visuals
    self.shuffle_visuals_deferred = false
    self.deferred_shuffle_visuals = nil
    if type(q) ~= "table" then
        return false
    end
    if q.peek_banner ~= nil and self.ui and type(self.ui.show_peek_banner) == "function" then
        pcall(self.ui.show_peek_banner, self.ui, q.peek_banner)
    end
    if type(q.directive_events) == "table" and self.ui and type(self.ui.on_directive_event) == "function" then
        for _, ev in ipairs(q.directive_events) do
            local ok_ui, err_ui = pcall(self.ui.on_directive_event, self.ui, ev)
            if not ok_ui then
                self:log("Deferred ui:on_directive_event error: " .. tostring(err_ui))
            end
        end
    end
    if type(q.dialogues) == "table" and self.ui and type(self.ui.show_dialogue) == "function" then
        for _, d in ipairs(q.dialogues) do
            if not (d.seat == "goddess" and self:is_repeated_auto_goddess_line(d.text)) then
                self:show_action_dialogue(d.seat, d.text, d.emotion, d.voice_asset, d.voice_id, d.opts)
            end
        end
    end
    if type(q.voices) == "table" and self.ui and type(self.ui.play_voice) == "function" then
        for _, v in ipairs(q.voices) do
            pcall(self.ui.play_voice, self.ui, v.voice_asset, v.voice_id)
        end
    end
    self:log("Flushed deferred shuffle visuals (" .. tostring(reason or "settled") .. ").")
    if self.ipc then
        self.ipc:mark_dirty()
    end
    return true
end

function prethink:can_open_early_shuffle_window(main_game)
    if not self:is_prethink_enabled("prethink_shuffle") then
        return false, "prethink_disabled"
    end
    if not self.ipc
        or not self.ipc:is_goddess_can_peek()
        or not self.ipc:is_seat_mcp_active("goddess")
        or self.ipc:is_seat_paused("goddess") then
        return false, "goddess_peek_inactive"
    end
    if self.shuffle_window_offered_this_turn or self.player_used_trick_this_turn then
        return false, "already_offered_or_trick_used"
    end
    if self:is_gameplay_presentation_active() then
        return false, "presentation_active"
    end
    local blocked, block_reason = self:is_peek_blocked_by_rule_turn(main_game)
    if blocked then
        return false, block_reason
    end
    return true, nil
end

-- Shuffle transitions may expose only part of the tray or still show the old deal.
function prethink.shuffle_signature(glasses)
    if #glasses ~= 3 then return nil end
    local seen, parts = {}, {}
    for i, g in ipairs(glasses) do
        if g.consumed or g.known_by_player or seen[g.position] or type(g.drink_id) ~= "string" then
            return nil
        end
        seen[g.position] = true
        parts[i] = g.position .. ":" .. g.drink_id
    end
    return table.concat(parts, "|")
end

function prethink:on_shuffle_drinks_activate(ability)
    self.glass_settle_state = nil
    -- Clear any orphaned previous-turn Goddess hold/prethink state before the new turn's shuffle begins
    self.goddess_hold = nil
    self.buffered_goddess_glass = nil
    self.committed_goddess_glass = nil
    self.goddess_select_replay_active = false
    self.buffered_goddess_glass_is_prethink = false
    self.prethink_glass = nil
    self.prethink_glass_attempted_this_table = false
    self.player_played_twohand_this_table = false
    self.player_played_bell_this_table = false
    self.prethink_rule = nil
    self.prethink_rule_committed = nil
    self.prethink_rule_bypass_once = false
    self.buffered_goddess_rule = nil
    self.propose_rule_commit_in_flight = false
    if self.phase == "goddess_propose_rule" or self.phase == "goddess_turn" then
        self:set_phase("round_settlement")
    end
    self:reset_turn_peek_state()

    self.shuffle_anim_active = true
    self.shuffle_ability = ability
    self.shuffle_visuals_deferred = true
    self.deferred_shuffle_visuals = nil
    self.shuffle_prethink_table_gen = self.table_gen

    local main_game = safe_find_first("BCS_MainGameSubsystem")
    local can_open, block_reason = self:can_open_early_shuffle_window(main_game)
    if not can_open then
        if block_reason == "no_peek_deal" or block_reason == "rule_selection_turn" or block_reason == "rule_active_turn" then
            self.shuffle_window_offered_this_turn = true
            self:log("Skipping early shuffle Goddess peek window (" .. tostring(block_reason) .. ").")
        end
        return false
    end

    local cap_mgen, cap_tgen = self.match_gen, self.table_gen
    local previous_signature
    local attempts = 0
    local is_live = (type(LoopInGameThreadWithDelay) == "function" or type(LoopAsync) == "function")

    local function try_open_early_shuffle()
        attempts = attempts + 1
        if self.match_gen ~= cap_mgen or self.table_gen ~= cap_tgen then
            return
        end
        if self.shuffle_window_offered_this_turn or self.player_used_trick_this_turn then
            return
        end
        if self.phase == "player_turn" or self.phase == "player_select_glass"
            or self.phase == "goddess_turn" or self.phase == "match_over" then
            return
        end
        local mg_now = safe_find_first("BCS_MainGameSubsystem")
        local ok_open, why_no = self:can_open_early_shuffle_window(mg_now)
        if not ok_open then
            if why_no == "no_peek_deal" or why_no == "rule_selection_turn" or why_no == "rule_active_turn" then
                self.shuffle_window_offered_this_turn = true
            end
            return
        end
        local signature = prethink.shuffle_signature(self.reader:read_glasses(mg_now, true, nil))
        if not signature or (is_live and signature ~= previous_signature) then
            previous_signature = signature
            if is_live and attempts < 15 then
                self:defer_gt(40, try_open_early_shuffle)
            end
            return
        end
        local win_id = self:open_goddess_shuffle_window()
        if win_id ~= nil then
            self:record_timeline("prethink_shuffle_window_opened", {
                native_ability = "ShuffleDrinksOnBoard",
                callback_result = tostring(win_id),
            })
        end
    end

    if is_live then
        self:defer_gt(60, try_open_early_shuffle)
    else
        try_open_early_shuffle()
    end
    return true
end

function prethink:on_shuffle_drinks_end(ability)
    if self.shuffle_ability ~= nil and ability ~= nil and not same_uobj(self.shuffle_ability, ability) then
        return
    end
    self.shuffle_anim_active = false
    self.shuffle_ability = nil
    local is_live = (type(LoopInGameThreadWithDelay) == "function" or type(LoopAsync) == "function")
    if not is_live then
        self:flush_deferred_shuffle_visuals("shuffle_end")
        return
    end
    -- Safety fallback in live UE5: normally SelectTrickCard's settle gate flushes once cups land;
    -- if SelectTrickCard never follows (e.g. 0-hand skip), flush after a short settle grace.
    local cap_mgen, cap_tgen = self.match_gen, self.table_gen
    self:defer_gt(1200, function()
        if self.match_gen == cap_mgen and self.table_gen == cap_tgen and not self.shuffle_anim_active then
            self:flush_deferred_shuffle_visuals("shuffle_end_fallback")
        end
    end)
end

-- ---- Stage 2 helpers: Early Femme rule proposal during Cheer / DrawCard ----

function prethink:is_any_drinker_busted(main_game, cheer)
    if self.phase == "match_over" or self.winner ~= nil then
        return true
    end
    if type(cheer) == "table" and is_valid(cheer.ability) then
        if safe_prop(cheer.ability, "IsBustedPlayer", false) == true
            or safe_prop(cheer.ability, "IsBustedBartender", false) == true then
            return true
        end
    end
    if not is_valid(main_game) then
        return false
    end
    for _, which in ipairs({ "Player", "Bartender" }) do
        local st = self:drinker_status(main_game, which)
        if is_valid(st) then
            if safe_prop(st, "bBusted", false) == true then
                return true
            end
            local alc, max_alc = self:status_alcohol(st)
            if alc ~= nil and max_alc ~= nil and max_alc > 0 and alc >= max_alc then
                return true
            end
        end
    end
    return false
end

function prethink:detect_triple_rule_active(main_game)
    if self.triple_rule_active_this_table == true then
        return true
    end
    if not is_valid(main_game) or not self.reader or not self.reader.read_active_fam_rules then
        return false
    end
    for _, r in ipairs(self.reader:read_active_fam_rules(main_game)) do
        if type(r) == "table" and r.id == "DA_FamSkillItem_0002" then
            self.triple_rule_active_this_table = true
            return true
        end
    end
    return false
end

function prethink:will_femme_rule_trigger_next(main_game)
    if not is_valid(main_game) then
        return false, nil
    end
    local ok_gf, gf = safe_call(main_game, "IsFamRuleGaugeFull")
    if ok_gf and gf == true then
        return true, "gauge_full"
    end
    local ok_gv, g_val = safe_call(main_game, "GetFamRuleGauge")
    if not (ok_gv and type(g_val) == "number") then
        g_val = tonumber(safe_prop(main_game, "FamRuleGauge", nil))
    end
    local ok_gm, g_max = safe_call(main_game, "GetFamRuleGaugeMax")
    if not (ok_gm and type(g_max) == "number") then
        g_max = 3
    end
    if type(g_val) == "number" and type(g_max) == "number" and g_max > 0 and g_val >= g_max then
        return true, "gauge_full"
    end
    if self:detect_triple_rule_active(main_game) then
        return true, "triple_rule"
    end
    if (self.directives.rage_pending > 0 or self.no_drink_this_table == true)
        and not self.prohibition_proposal_triggered_this_table then
        return true, "rage_taunt"
    end
    return false, nil
end

function prethink:is_cheer_math_resolved(cheer)
    if type(cheer) ~= "table" then
        return false
    end
    if cheer.settled == true then
        return true
    end
    if self.kiss_settlement ~= nil then
        return self.kiss_settlement.applied == true
    end
    if self.no_drink_this_table == true then
        return cheer.player_drank == true
    end
    if self.skip_player_glass_active == true then
        return cheer.goddess_drank == true
    end
    return cheer.player_drank == true and cheer.goddess_drank == true
end

function prethink:read_live_candidate_fam_rules(main_game)
    local mg = is_valid(main_game) and main_game or safe_find_first("BCS_MainGameSubsystem")
    if not is_valid(mg) then
        return {}, {}, {}
    end
    local progress_sub = safe_find_first("BCS_PlayerProgressSubsystem")
    local g_alc, g_max = self:status_alcohol(self:drinker_status(mg, "Bartender"))
    local g_pct = (g_max and g_max > 0) and math.floor(((g_alc or 0) * 100) / g_max) or 0
    local cool_id = self.directives:balance_active(self:directive_mode_context()) and self.directives.cooling_rule_id or nil
    local opts, handles = self.reader:read_candidate_fam_rules(mg, progress_sub, g_pct, cool_id)
    local id_set = {}
    for _, o in ipairs(opts) do
        if type(o) == "table" and type(o.id) == "string" and o.id ~= "" then
            id_set[o.id] = true
        end
    end
    return opts, handles, id_set
end

function prethink.same_rule_order(a, b)
    if #a ~= #b then return false end
    for i, option in ipairs(a) do
        if option.id ~= b[i].id then return false end
    end
    return true
end

function prethink:try_start_prethink_propose_rule(reason)
    if not self:is_prethink_enabled("prethink_propose_rule") then
        return false
    end
    if self.prethink_rule_offered_this_table or self.prethink_rule ~= nil or self.prethink_rule_committed ~= nil then
        return false
    end
    if self.goddess_hold ~= nil or self.bypass_goddess_hijack_once or self.prethink_rule_bypass_once then
        return false
    end
    if not self.ipc or not self.ipc:is_seat_mcp_active("goddess") or self.ipc:is_seat_paused("goddess") then
        return false
    end
    if self.phase ~= "round_settlement" or self.active_seat ~= nil then
        return false
    end
    if self:is_gameplay_presentation_active() then
        return false
    end
    local main_game = safe_find_first("BCS_MainGameSubsystem")
    if not is_valid(main_game) then
        return false
    end
    if self:is_any_drinker_busted(main_game, self.pending_cheer) then
        return false
    end
    local will_trigger, trigger_reason = self:will_femme_rule_trigger_next(main_game)
    if not will_trigger then
        return false
    end

    -- Refresh post-cheer drink history and Goddess intoxication stage (stage change may clear cooldown)
    self:record_last_drinks()
    self.directives:on_goddess_stage_changed(self:read_goddess_stage())

    local opts, rule_handles, option_ids = self:read_live_candidate_fam_rules(main_game)
    if #opts == 0 then
        return false
    end

    self.prethink_rule_offered_this_table = true
    self.latest_handles = self.latest_handles or {}
    self.latest_handles.rules = rule_handles

    local did = self:set_phase("goddess_propose_rule", { force_new_decision = true, prethink = true })
    self.prethink_rule = {
        decision_id = did,
        option_ids = option_ids,
        options = opts,
        trigger_reason = trigger_reason,
        started_at = os.clock(),
        match_gen = self.match_gen,
        table_gen = self.table_gen,
    }
    self.ipc:push_event(
        "goddess_turn_awaiting_mcp",
        "goddess",
        string.format("Femme Soule (propose_rule) pre-thinking during %s (%s).", tostring(reason), tostring(trigger_reason)),
        { kind = "propose_rule", decision_id = did, prethink = true, trigger = trigger_reason },
        "goddess"
    )
    self:record_timeline("prethink_propose_rule_opened", {
        native_ability = "SuggestChangeRules",
        callback_result = string.format("%s:%s(opts=%d)", tostring(reason), tostring(trigger_reason), #opts),
    })
    return true
end

-- ---- Stage 3 helpers: Early Goddess select_glass during Player's pickup animation ----

function prethink:is_ability_class_active(class_name)
    for _, ab in ipairs(safe_find_all(class_name)) do
        if is_valid(ab) and safe_prop(ab, "bIsActive", false) == true then
            return true
        end
    end
    return false
end

function prethink:can_prethink_goddess_glass(player_glass, main_game)
    if not self:is_prethink_enabled("prethink_select_glass") then
        return false, "prethink_disabled"
    end
    if not self.ipc or not self.ipc:is_seat_mcp_active("goddess") or self.ipc:is_seat_paused("goddess") then
        return false, "goddess_not_mcp"
    end
    if self.goddess_hold ~= nil or self.prethink_glass ~= nil or self.prethink_glass_attempted_this_table then
        return false, "already_active"
    end
    if self.bypass_goddess_hijack_once or self.bypass_fam_select_glass_active then
        return false, "bypass_active"
    end
    if is_valid(self.buffered_goddess_glass) or is_valid(self.committed_goddess_glass) then
        return false, "already_buffered"
    end
    if self:is_prohibition_active() then
        return false, "prohibition"
    end
    local ae = self.directives and self.directives.active_effect
    if self.kiss_settlement ~= nil
        or (ae ~= nil and (ae.effect == "kiss_sync" or ae.effect == "goddess_first"
            or ae.effect == "force_glass" or ae.effect == "no_drink_taunt")) then
        return false, "directive_effect"
    end
    if self.directives and self.directives.dare and self.directives.dare.status == "forced" then
        return false, "dare_forced"
    end
    if self.twohand_active_this_turn or self.player_played_twohand_this_table then
        return false, "twohand_double_fist"
    end
    if self.player_played_bell_this_table then
        return false, "bell_of_confusion"
    end
    if self:is_trick_target_ability_active() or self:is_gameplay_presentation_active() then
        return false, "busy_presentation"
    end
    if self.phase == "match_over" or self.phase == "idle" or self.phase == "lobby" or self.phase == "player_choose_drinks" then
        return false, "wrong_phase"
    end
    if self:is_ability_class_active("GA_MainGameState_1stCheers_C") then
        return false, "first_cheers"
    end
    local mg = is_valid(main_game) and main_game or safe_find_first("BCS_MainGameSubsystem")
    if not is_valid(mg) then
        return false, "no_main_game"
    end
    local board = self:read_board_glasses(mg)
    local avail_positions = {}
    for _, g in ipairs(board) do
        if not g.consumed and not (is_valid(player_glass) and same_uobj(g.glass, player_glass)) then
            avail_positions[#avail_positions + 1] = g.position
        end
    end
    -- Require at least 2 remaining unconsumed glasses (1 remaining is auto-picked at 0ms!)
    if #avail_positions < 2 then
        return false, "fewer_than_2_glasses"
    end
    local allowed, constrained = self.directives:allowed_goddess_glasses(avail_positions)
    if constrained and #allowed <= 1 then
        return false, "constrained_single"
    end
    return true, nil
end

function prethink:on_player_glass_selected_post(glass, main_game)
    if not is_valid(glass) then
        return false, "invalid_glass"
    end
    local mg = is_valid(main_game) and main_game or safe_find_first("BCS_MainGameSubsystem")
    -- If on_player_glass_select redirected a reserved glass to Bartender, never pre-think
    if is_valid(mg) then
        local bartender = safe_prop(mg, "Bartender", nil)
        local sb = safe_prop(glass, "SelectedBy", nil)
        if is_valid(bartender) and is_valid(sb) and same_uobj(sb, bartender) then
            return false, "redirected_to_bartender"
        end
    end
    self:close_goddess_optional_window(false)
    local ok_pre, why_no = self:can_prethink_goddess_glass(glass, mg)
    if not ok_pre then
        return false, why_no
    end
    self.prethink_glass_attempted_this_table = true
    local did = self:set_phase("goddess_turn", { force_new_decision = true, prethink = true })
    self.prethink_glass = {
        decision_id = did,
        started_at = os.clock(),
        match_gen = self.match_gen,
        table_gen = self.table_gen,
        player_glass = glass,
    }
    self.ipc:push_event(
        "goddess_turn_awaiting_mcp",
        "goddess",
        "Femme Soule (select_glass) pre-thinking during player pickup animation.",
        { kind = "select_glass", decision_id = did, prethink = true },
        "goddess"
    )
    self:record_timeline("prethink_select_glass_opened", {
        native_ability = "SelectGlassBartender",
        callback_result = tostring(did),
    })
    return true, did
end

return prethink
