"""Drive the real selection hooks and timer queue against the offline UE world."""
from pathlib import Path

import pytest
from lupa.lua54 import LuaRuntime

from ue4ss_mod.TipsyGoddessMCP.verify_directives_integration import build_world


@pytest.fixture
def selection(tmp_path: Path):
    lua = LuaRuntime(unpack_returned_tuples=True)
    scripts = Path(__file__).resolve().parents[1] / "ue4ss_mod/TipsyGoddessMCP/Scripts"
    lua.execute("package.path = ... .. '/?.lua;' .. package.path", scripts.as_posix())
    world = build_world(lua, tmp_path.as_posix())
    return lua.eval("""
    function(w)
        local ex, ipc = w.ex, w.ipc
        local now, seq = 0, 0
        os.clock = function() return now end
        LoopInGameThreadWithDelay = function() end
        local hooks = {}
        local after = {}
        RegisterHook = function(name, pre, post) hooks[name], after[name] = pre, post end
        StaticFindObject = function(path) return {IsValid=w.valid, cls=path} end
        ex:install_cpp_override_hooks()
        ex:install_blueprint_ability_hooks()
        local name = require("config").assets.state_abilities.select_glass_player
        local ability = {IsValid=w.valid, bIsActive=true}
        local function fire(event)
            hooks[name .. ":" .. event]({get=function() return ability end})
        end
        ipc:toggle_seat_pause("player")
        ex.active_abilities.select_trick_card = {
            IsValid=w.valid, bIsActive=true, ["On Battle Start"]=function() end,
        }
        ex:set_phase("player_turn", {force_new_decision=true})
        return {
            ex=ex,
            select=function(index, decision)
                seq = seq + 1
                ex:handle_command("player", {
                    cmd_id="cmd_" .. seq, seq=seq, action="select_glass",
                    params={glass_index=index}, decision_id=decision or ex.decision_id,
                })
                return ipc.pending_acks[#ipc.pending_acks]
            end,
            enter=function() fire("K2_ActivateAbility") end,
            queue_deal_change=function()
                ex:defer_gt(300, function() ex:on_new_deal() end)
            end,
            activate_synchronously=function()
                ex.active_abilities.select_trick_card["On Battle Start"] = function()
                    fire("K2_ActivateAbility")
                end
            end,
            interrupt=function(reason)
                if reason == "invalid" then
                    ability = nil
                    fire("K2_ActivateAbility")
                elseif reason == "ended" then
                    fire("K2_OnEndAbility")
                    ability.bIsActive = false
                elseif reason == "replaced" then
                    ability = {IsValid=w.valid, bIsActive=true}
                    fire("K2_ActivateAbility")
                elseif reason == "paused" then ex:on_seat_lease_changed("player", false, "pause")
                elseif reason == "decision" then ex:set_phase("player_turn", {force_new_decision=true})
                elseif reason == "left" then ex:on_left_match()
                elseif reason == "deal" then ex:on_new_deal()
                elseif reason == "taken" then w.g1.SelectedBy = w.bartender
                elseif reason == "human" then
                    local select = "/Script/Bacchus.BCS_Glass:Select"
                    local ctx = {get=function() return w.g2 end}
                    local who = {get=function() return w.player end}
                    hooks[select](ctx, who)
                    w.g2:Select(w.player)
                    after[select](ctx, who)
                elseif reason == "removed" or reason == "destroyed" then
                    if reason == "destroyed" then w.g1.IsValid = function() return false end end
                    local other = w.glass(0, w.drink("other", 20))
                    other.addr = 8888
                    w.handler.GlassesOnBoard[1] = other
                else error(reason) end
            end,
            advance=function(seconds)
                now = now + seconds
                ex:tick_deferred()
                return table.concat(w.W.select_log, ",")
            end,
        }
    end
    """)(world)


def test_one_choice_survives_duplicate_command_and_timeout(selection):
    assert selection.select(0).status == "ok"
    selection.enter()
    assert selection.select(1).error_code == "STALE_DECISION"
    assert selection.advance(1) == "player:left"
    selection.enter()
    assert selection.ex.phase == "round_settlement"
    assert selection.advance(1) == "player:left"


@pytest.mark.parametrize("reason", [
    "invalid", "ended", "replaced", "paused", "decision", "left", "deal", "taken", "removed", "destroyed",
])
def test_invalidated_selection_never_commits(selection, reason):
    assert selection.select(0).status == "ok"
    if reason != "invalid":
        selection.enter()
    selection.interrupt(reason)
    assert selection.advance(2) == ""


def test_late_activation_after_timeout_does_not_reopen_decision(selection):
    assert selection.select(0).status == "ok"
    assert selection.advance(2) == "player:left"
    assert selection.ex.phase == "round_settlement"
    selection.enter()
    assert selection.ex.phase == "round_settlement"
    assert selection.advance(2) == "player:left"


def test_no_activation_cannot_force_consumed_glass(selection):
    assert selection.select(0).status == "ok"
    selection.interrupt("taken")
    assert selection.advance(2) == ""


def test_twohand_issues_a_distinct_second_selection(selection):
    selection.ex.twohand_active_this_turn = True
    first = selection.ex.decision_id
    assert selection.select(0).status == "ok"
    selection.enter()
    assert selection.advance(1) == "player:left"
    selection.enter()
    assert selection.ex.phase == "round_settlement"
    assert selection.advance(1.5) == "player:left"
    assert selection.ex.phase == "player_select_glass"
    assert selection.ex.decision_id != first
    assert selection.select(1).status == "ok"
    assert selection.advance(2) == "player:left,player:center"


def test_activation_near_timeout_owns_the_remaining_delay(selection):
    assert selection.select(0).status == "ok"
    assert selection.advance(1.3) == ""
    selection.enter()
    assert selection.advance(0.2) == ""
    assert selection.advance(0.8) == "player:left"


def test_same_tick_deal_change_cancels_other_due_selection(selection):
    selection.queue_deal_change()
    assert selection.select(0).status == "ok"
    selection.enter()
    assert selection.advance(2) == ""


def test_synchronous_transition_and_watchdog_cannot_replace_the_choice(selection):
    selection.activate_synchronously()
    assert selection.select(1).status == "ok"
    assert selection.ex.execute_fallback_turn(selection.ex, "player", selection.ex.decision_id, "timeout")[0]
    assert selection.advance(2) == "player:center"


def test_human_input_closes_the_queued_command_decision(selection):
    decision = selection.ex.decision_id
    assert selection.select(0).status == "ok"
    selection.enter()
    selection.interrupt("human")
    assert selection.select(2, decision).error_code == "STALE_DECISION"
    assert selection.advance(2) == "player:center"
