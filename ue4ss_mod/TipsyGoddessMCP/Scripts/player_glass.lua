-- A selection has one owner from On Battle Start through the native activation
-- or the timeout. Deferred callbacks hold the same request, never just a slot.
local reader = require("state_reader")
local is_valid, same_uobj = reader.is_valid, reader.same_uobj
local safe_prop, safe_call = reader.safe_prop, reader.safe_call
local safe_find_first = reader.safe_find_first
local player_glass = {}

function player_glass.reset(ex)
    ex.pending_player_glass = nil
    ex.awaiting_late_glass_activation = false
end

local function current_target(ex, request)
    if ex:is_goddess_first_awaiting() then return nil end
    for _, target in ipairs(ex:read_board_glasses()) do
        if target.index == request.index and not target.consumed
            and same_uobj(target.glass, request.glass)
            and ex:player_may_take_glass(target.position) then
            return target.glass
        end
    end
end

local function finish(ex, request)
    if ex.pending_player_glass ~= request then return end
    ex.pending_player_glass = nil
    if request.match ~= ex.match_gen or request.table_gen ~= ex.table_gen
        or request.decision ~= ex.decision_id then
        ex:trace_glass("queued_pick", "skip", nil, "stale_decision", request.cmd_id)
        return
    end
    local ability = request.ability
    if ability and (not same_uobj(ability, ex.active_abilities.select_glass_player)
        or safe_prop(ability, "bIsActive", true) == false) then
        ex:trace_glass("queued_pick", "skip", nil, "ability_ended", request.cmd_id)
        return
    end
    local glass = current_target(ex, request)
    if not glass then
        ex:trace_glass("queued_pick", "skip", nil, "target_changed", request.cmd_id)
        ex:publish_player_input(ability and "player_select_glass" or "player_turn")
        return
    end
    -- The transition can arrive after the fallback already selected the glass.
    -- Twohand still needs its second native activation if the first one was missed.
    ex.awaiting_late_glass_activation = not ability and not ex.twohand_active_this_turn
    local ok, code = player_glass.commit(ex, request.index, glass, request.cmd_id)
    if not ok then
        ex.awaiting_late_glass_activation = false
        ex:trace_glass("queued_pick", "skip", nil, code, request.cmd_id)
        if ex.decision_id == request.decision then
            ex:publish_player_input(ability and "player_select_glass" or "player_turn")
        end
    end
end

function player_glass.activate(ex, ability, overrides)
    if ex.awaiting_late_glass_activation then
        ex.awaiting_late_glass_activation = false
        ex:trace_glass("select_glass_enter", "skip", nil, "already_committed")
        return true
    end
    local request = ex.pending_player_glass
    if not request then return false end
    if request.ability then
        ex.pending_player_glass = nil
        return false
    end
    request.ability = ability
    local delay = ex.ipc:is_fast_forward()
        and (overrides.player_glass_after_battle_start_delay_ff_ms or 100)
        or (overrides.player_glass_after_battle_start_delay_ms or 850)
    ex:defer_gt(delay, function() finish(ex, request) end)
    return true
end

function player_glass.choose(ex, index, glass, cmd_id)
    local abilities = ex.active_abilities
    local trick, active = abilities.select_trick_card, abilities.select_glass_player
    if ex.phase == "player_turn" and is_valid(trick)
        and not (is_valid(active) and safe_prop(active, "bIsActive", true) ~= false) then
        local request = {
            index = index, glass = glass, cmd_id = cmd_id,
            match = ex.match_gen, table_gen = ex.table_gen, decision = ex.decision_id,
        }
        ex.pending_player_glass = request
        -- The game may synchronously fire K2_ActivateAbility inside this call.
        local started = ex:begin_player_glass_selection(trick)
        if started or request.ability or ex.pending_player_glass ~= request then
            if ex.pending_player_glass == request and not request.ability then
                ex:defer_gt(ex.ipc:is_fast_forward() and 600 or 1400, function()
                    if not request.ability then finish(ex, request) end
                end)
            end
            return true, nil, "Transitioning to glass selection for glass #" .. tostring(index)
        end
        ex.pending_player_glass = nil
    end
    return player_glass.commit(ex, index, glass, cmd_id)
end

function player_glass.finish_decision(self)
    -- Transition into round_settlement immediately so wait_next cannot wake on the old decision_id;
    -- ONLY when DA_SkillItemV2_0002 (双杯双饮 Twohand) was played this turn, mint a fresh
    -- player_select_glass decision_id after the 1st pick anim settles so Player picks the 2nd glass!
    local prev_sg = self.active_abilities.select_glass_player
    local expect_second_glass = (self.twohand_active_this_turn == true)
    self.twohand_active_this_turn = false
    -- Preserve Stage-3 prethink_glass if BCS_Glass:Select post-hook already opened goddess_turn!
    if self.prethink_glass == nil then
        self:set_phase("round_settlement")
    end
    if expect_second_glass and is_valid(prev_sg) then
        local ff = self.ipc and self.ipc:is_fast_forward() or false
        local cap_mgen, cap_tgen = self.match_gen, self.table_gen
        self:defer_gt(ff and 950 or 1250, function()
            if self.match_gen ~= cap_mgen or self.table_gen ~= cap_tgen then
                return
            end
            if self.phase == "round_settlement"
                and self.goddess_hold == nil
                and same_uobj(self.active_abilities.select_glass_player, prev_sg)
                and is_valid(prev_sg)
                and safe_prop(prev_sg, "bIsActive", true) ~= false then
                local new_id = self:set_phase("player_select_glass", { force_new_decision = true })
                self:log("Minted Twohand 2nd-glass player_select_glass decision_id=" .. tostring(new_id))
            end
        end)
    end
    return expect_second_glass
end

function player_glass.commit(self, glass_index, glass, cmd_id)
    local main_game = safe_find_first("BCS_MainGameSubsystem")
    local player = is_valid(main_game) and safe_prop(main_game, "Player", nil) or nil
    if not is_valid(player) then
        return false, "EXECUTION_FAILED", "Player drinker actor not valid"
    end

    local op = self:trace_glass("commit_player", "begin", nil, nil, cmd_id)
    local sel_sub = safe_find_first("BCS_ActorSelectionSubsystem")
    if is_valid(sel_sub) then
        safe_call(sel_sub, "SetSelectedActor", glass)
    end

    local ok_sel = safe_call(glass, "Select", player)
    if not ok_sel then
        -- Fallback to live-verified GA_MainGameState_SelectGlassPlayer_C:OnGlassSelected(glass)
        local active_sg = self.active_abilities.select_glass_player
        local confirm_fn = self:bp_sym("player_glass_confirm_fn", "OnGlassSelected")
        if is_valid(active_sg) and safe_call(active_sg, confirm_fn, glass) then
            ok_sel = true
        end
    end

    self:trace_glass("commit_player", "end", op, ok_sel and "ok" or "failed", cmd_id)
    if not ok_sel then
        return false, "EXECUTION_FAILED", "ABCS_Glass:Select(Player) and OnGlassSelected fallback both failed"
    end

    self.ipc:push_event(
        "glass_selected",
        "player",
        string.format("Darling selected glass #%d.", glass_index),
        { glass_index = glass_index },
        "public"
    )
    local expect_second_glass = player_glass.finish_decision(self)
    if not expect_second_glass and not self.prethink_glass then
        self:on_player_glass_selected_post(glass, main_game)
    end
    return true, nil, "Player selected glass #" .. tostring(glass_index)
end

return player_glass
