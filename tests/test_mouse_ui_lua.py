"""Offline Lua 5.4 tests for pure-mouse UI improvements & E-key input-lock/3D-bar fixes in ui_immersion.lua.

Covers:
1. Restrained & accurate bar-deal entry visibility, labels (买闭眼 / 吧台交易 + 余N), and fade/glow appearance cue.
2. Independent mouse-clickable 「买台词」 / 「逼推杯」 buttons, -50/-10/+10/+50 price buttons, cancel/send/counter,
   and click-through blocking (Visible=0 on bill_blocker and every interactive button).
3. Small round pure-mouse chat button (chat_fab): RoundedBox styling, tabletop-only visibility (hidden in 3D bar,
   Title, Native mode, cutscenes, modals, Esc menu, open chat), mouse-only chat & 「用催眠卡发送」 flow.
4. E-key 3D bar regression fixes (#6/#7):
   - modal_input_release() and close_chat_input() always restore GameOnly + hidden cursor in 3D bar SearchMode
     even when pre_cursor_visible was true.
   - acquire_input_lock() / release_input_lock() store and release FBCS_InputLockHandle via ReleaseLock(handle)
     even after the widget owner becomes invalid across level travel.
"""

from __future__ import annotations

import tempfile
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SCRIPTS_DIR = REPO_ROOT / "ue4ss_mod" / "TipsyGoddessMCP" / "Scripts"


def _make_lua():
    try:
        from lupa.lua54 import LuaRuntime
    except ImportError:
        from lupa import LuaRuntime  # type: ignore[no-redef]
    lua = LuaRuntime(unpack_returned_tuples=True)
    scripts_posix = str(SCRIPTS_DIR).replace("\\", "/")
    lua.execute(f'package.path = "{scripts_posix}/?.lua;" .. package.path')
    lua.execute("_G.TIPSY_MCP_NO_AUTOSTART = true")
    return lua


HARNESS_LUA = r"""
function(ipc_dir)
    local json = require("json")
    local function ftext(s) return { ToString = function() return tostring(s or "") end } end
    _G.FText = ftext
    _G.FName = ftext
    _G.ExecuteInGameThread = nil

    local fake_now = 30000.0
    os.clock = function() return fake_now end

    local constructed = {}
    local function mk_widget(kind)
        local w = {
            kind = kind,
            texts = {},
            children = {},
            _valid = true,
            Background = {
                DrawAs = 0,
                OutlineSettings = {
                    RoundingType = 0,
                    CornerRadii = { X = 0, Y = 0, Z = 0, W = 0 },
                    Width = 0,
                    Color = { SpecifiedColor = nil, ColorUseRule = 0 },
                    bUseBrushTransparency = true,
                },
            },
        }
        w.IsValid = function(self) return self._valid == true end
        w.Invalidate = function(self) self._valid = false end
        w.SetText = function(self, ft)
            local s = (type(ft) == "table" and ft.ToString) and ft:ToString() or tostring(ft)
            self.text = s
            self.texts[#self.texts + 1] = s
        end
        w.GetText = function(self) return ftext(self.text or "") end
        w.SetVisibility = function(self, v) self.vis = v end
        w.GetVisibility = function(self) return self.vis end
        w.SetRenderOpacity = function(self, v) self.opacity = v end
        w.SetBrushColor = function(self, c) self.brush = c end
        w.SetColorAndOpacity = function(self, v) self.color = v and v.SpecifiedColor or v end
        w.SetPadding = function(self, p) self.padding = p end
        w.SetContent = function(self, c)
            self.content = c
            if type(c) == "table" then c._parent = self end
        end
        w.AddToViewport = function(self, z) self._in_viewport = true; self._z = z end
        w.RemoveFromParent = function(self) self._in_viewport = false; self._parent = nil end
        w.ClearChildren = function(self) self.children = {} end
        w.IsInViewport = function(self) return self._valid and self._in_viewport ~= false end
        w.IsVisible = function(self) return self._valid and self.vis ~= 1 and self.vis ~= 2 end
        w.IsPressed = function() return false end
        w.IsHovered = function() return false end
        w.HasKeyboardFocus = function() return false end
        w.GetParent = function(self) return self._valid and self._parent or nil end
        return setmetatable(w, {
            __index = function(_, k)
                if type(k) == "string" and k:find("^AddChild") then
                    return function(s, c)
                        if type(c) == "table" then
                            c._parent = s
                            s.children[#s.children + 1] = c
                        end
                        return mk_widget("slot")
                    end
                end
                return function() return nil end
            end,
        })
    end

    local input_calls = {}
    local wbl = {
        IsValid = function() return true end,
        Create = function(_, _, cls)
            local widget = mk_widget("UserWidget")
            if cls and cls.kind == "choice" then
                widget.NavButton = mk_widget("NavButton")
                widget.NavText = mk_widget("NavText")
                widget.SwitchButtonStyle = function(selfc, idx) selfc._btn_style_idx = idx end
                widget.SwitchTextColorToNavigated = function(selfc) selfc._text_nav = true end
                widget.SwitchTextColorToDefault = function(selfc) selfc._text_nav = false end
            end
            return widget
        end,
        SetInputMode_GameOnly = function() input_calls[#input_calls + 1] = "GameOnly" end,
        SetInputMode_GameAndUIEx = function() input_calls[#input_calls + 1] = "GameAndUI" end,
        SetFocusToGameViewport = function() input_calls[#input_calls + 1] = "FocusViewport" end,
    }
    local mouse = { vx = 0.0, vy = 0.0, px = 0.0, py = 0.0 }
    local wll = {
        IsValid = function() return true end,
        GetViewportSize = function() return { X = 3840.0, Y = 2160.0 } end,
        GetViewportScale = function() return 2.0 end,
        GetMousePositionOnViewport = function() return { X = mouse.vx, Y = mouse.vy } end,
        GetMousePositionOnPlatform = function() return { X = mouse.px, Y = mouse.py } end,
    }
    local sbl = {
        IsValid = function() return true end,
        LocalToAbsolute = function(_, geo) return geo.tl end,
        GetAbsoluteSize = function(_, geo) return geo.size end,
    }
    _G.StaticFindObject = function(path)
        if type(path) == "string" and path:find("WB_ChoiseSimpleButton_C", 1, true) then
            return mk_widget("choice")
        end
        if path == "/Script/UMG.Default__WidgetBlueprintLibrary" then return wbl end
        if path == "/Script/UMG.Default__WidgetLayoutLibrary" then return wll end
        if path == "/Script/UMG.Default__SlateBlueprintLibrary" then return sbl end
        if type(path) == "string" and path:find("^/Script/UMG%.") and not path:find("Default__") then
            return { IsValid = function() return true end, path = path }
        end
        return nil
    end
    _G.StaticConstructObject = function(cls)
        constructed[#constructed + 1] = tostring(cls.path)
        return mk_widget(cls.path)
    end

    local reg_keybind_calls = 0
    local binds = {}
    _G.Key = setmetatable({}, { __index = function(_, k) return k end })
    _G.RegisterKeyBind = function() reg_keybind_calls = reg_keybind_calls + 1 end

    local pc = mk_widget("pc")
    pc.bShowMouseCursor = true
    local key_down, key_just = {}, {}
    local function key_id(k)
        if type(k) == "table" then
            local kn = k.KeyName
            if type(kn) == "table" and kn.ToString then return kn:ToString() end
            return tostring(kn or "")
        end
        return tostring(k or "")
    end
    pc.IsInputKeyDown = function(_, k) return key_down[key_id(k)] == true end
    pc.WasInputKeyJustPressed = function(_, k) return key_just[key_id(k)] == true end
    binds.LEFT_MOUSE_BUTTON = function()
        key_just.LeftMouseButton = true
        key_down.LeftMouseButton = true
    end
    local env = {
        in_match = false,
        in_search = false,
        script_running = false,
        gm_open = false,
        coins = 200,
        expose_progress = true,
        lock_handles = {},
        released_handles = {},
        released_owners = {},
        next_handle = 1,
    }
    local lock_sub = {
        IsValid = function() return true end,
        AcquireLock = function(_, owner, reason, max_s)
            local h = { id = env.next_handle, owner = owner, reason = reason and reason:ToString() or "", max_s = max_s }
            env.next_handle = env.next_handle + 1
            env.lock_handles[#env.lock_handles + 1] = h
            return h
        end,
        ReleaseLock = function(_, handle)
            env.released_handles[#env.released_handles + 1] = handle
            return true
        end,
        ReleaseLocksByOwner = function(_, owner, reason)
            env.released_owners[#env.released_owners + 1] = { owner = owner, reason = reason and reason:ToString() or "" }
        end,
        IsInputLocked = function() return false end,
    }
    local main_sub = { IsValid = function() return true end, IsInGamePhase = function() return env.in_match end }
    local search_sub = { IsValid = function() return true end, IsInGamePhase = function() return env.in_search end }
    local script_sub = { IsValid = function() return true end, IsAnyScriptRunning = function() return env.script_running end }
    local prog_sub = { IsValid = function() return true end, GetCoin = function() return env.coins end }
    local settings_sub = { IsValid = function() return true end, IsGameMenuOpen = function() return env.gm_open end }

    _G.FindFirstOf = function(cls)
        if cls == "BP_PlayerController_MainGame_C" then return pc end
        if cls == "BCS_InputLockSubsystem" then return lock_sub end
        if cls == "BCS_MainGameSubsystem" then return main_sub end
        if cls == "BCS_SearchModeSubsystem" then return search_sub end
        if cls == "CBS_ScriptSubsystem" then return script_sub end
        if cls == "BCS_PlayerProgressSubsystem" then return env.expose_progress and prog_sub or nil end
        if cls == "BCS_UserSettingsSubsystem" then return settings_sub end
        return nil
    end
    _G.FindAllOf = function() return {} end

    local config = require("config")
    local ipc_mod = require("ipc")
    local ui_immersion = require("ui_immersion")
    config.ipc.dir = ipc_dir

    local ipc_client = ipc_mod.new(config, {})
    local pushed_chats = {}
    ipc_client.push_human_chat = function(_, txt, tgt)
        pushed_chats[#pushed_chats + 1] = { text = txt, target = tgt }
        return #pushed_chats
    end

    local exec = { view = nil, calls = {}, phase = nil, native_discard = nil }
    exec.get_directives_view = function(selfx)
        selfx.view.native_discard_active = selfx.native_discard ~= nil
        return selfx.view
    end
    exec.human_offer_deal = function(selfx, kind, price, text)
        selfx.calls[#selfx.calls + 1] = { name = "human_offer_deal", kind = kind, price = price, text = text }
        return { ok = true }
    end
    exec.human_respond_deal_counter = function(selfx, accept, deal_id)
        selfx.calls[#selfx.calls + 1] = { name = "human_respond_deal_counter", accept = accept, deal_id = deal_id }
        selfx.view.pending_deal = nil
        return { ok = true }
    end
    exec.human_play_hypnosis = function(selfx, opts)
        selfx.calls[#selfx.calls + 1] = { name = "human_play_hypnosis", opts = opts }
        return { ok = true }
    end

    local ui = ui_immersion.new(config, ipc_client)
    ui:attach_executor(exec)

    local function set_view(over)
        local v = {
            phase = "player_turn",
            hypnosis_hand_phase = true,
            can_buy_dare = true,
            can_buy_no_peek = false,
            mode = "hell",
            enabled = true,
            goddess_is_mcp = true,
            deal_enabled = true,
            deal_index = 1,
            deals_this_deal = 0,
            deals_accepted_this_match = 0,
            dare = { enabled = true, uses_remaining = 1, status = "none", via_deal = false },
            hypnosis = {
                enabled = true, mod_hand = {}, mod_hand_count = 0,
                current_chance = 0.65, chance_stage = "B",
                pending_effect_choice = false, kiss_sync_used = false,
            },
        }
        if over then
            for k, val in pairs(over) do v[k] = val end
        end
        exec.view = v
        exec.phase = v.phase
        return v
    end

    local function tick(seconds)
        local t = 0
        repeat
            fake_now = fake_now + 0.05
            t = t + 0.05
            ui:tick_game_thread()
            key_down.LeftMouseButton = false
            key_just.LeftMouseButton = false
        until t >= (seconds or 0.05)
    end

    local function click_at(x, y)
        mouse.vx, mouse.vy = x, y
        tick(0.05)
        key_just.LeftMouseButton = true
        key_down.LeftMouseButton = true
        tick(0.05)
        assert(reg_keybind_calls == 0, "ui_immersion must never call off-GameThread RegisterKeyBind")
    end

    return {
        ui = ui,
        ipc = ipc_client,
        exec = exec,
        env = env,
        pc = pc,
        mouse = mouse,
        binds = binds,
        input_calls = input_calls,
        pushed_chats = pushed_chats,
        constructed = constructed,
        mk_widget = mk_widget,
        set_view = set_view,
        tick = tick,
        click_at = click_at,
        now = function() return fake_now end,
        advance = function(dt) fake_now = fake_now + dt end,
    }
end
"""


def test_deal_entry_visibility_labels_and_restrained_appear_cue():
    lua = _make_lua()
    with tempfile.TemporaryDirectory(prefix="tipsy_mouse_ui_") as tmp:
        h = lua.eval(HARNESS_LUA)(str(Path(tmp)).replace("\\", "/"))
        run = lua.eval(
            r"""
            function(h)
                local ui, env, exec = h.ui, h.env, h.exec
                -- Mount outside match: completely hidden
                h.tick(0.6)
                assert(ui._dl == nil, "no directive layer outside match")

                -- Enter match in player_choose_drinks WITHOUT can_buy_no_peek -> entry hidden
                env.in_match = true
                h.set_view({ phase = "player_choose_drinks", can_buy_no_peek = false, can_buy_dare = false })
                h.tick(0.6)
                local e = ui._dl.e
                assert(e.deal_btn.vis == 1 and e.deal_btn_glow.vis == 1,
                    "choose_drinks without can_buy_no_peek must hide deal entry & glow completely")

                -- Switch to can_buy_no_peek=true -> appears with "买闭眼 · 余2 · B" + restrained fade & glow
                h.set_view({ phase = "player_choose_drinks", can_buy_no_peek = true, can_buy_dare = false, deals_accepted_this_match = 0 })
                h.tick(0.1)
                assert(e.deal_btn.vis == 0, "no_peek deal entry must become Visible (0)")
                assert(e.deal_btn.text == "买闭眼 · 余2 · B", "no_peek label: " .. tostring(e.deal_btn.text))
                assert(e.deal_btn.text:find("催眠", 1, true) == nil, "deal label must never mention 催眠")
                assert(e.deal_btn_glow.vis == 3, "appear glow halo must be HitTestInvisible (3) during brief cue")
                assert((e.deal_btn_glow.w.opacity or 0) > 0 and (e.deal_btn_glow.w.opacity or 1) <= 0.56,
                    "glow opacity must stay restrained (<=0.55), got " .. tostring(e.deal_btn_glow.w.opacity))
                assert((e.deal_btn.w.opacity or 1) < 1.0, "fade-in starts smoothly below 1.0")

                -- After ~1.1s: fade reaches 1.0 and glow cleanly collapses (zero permanent clutter)
                h.tick(1.15)
                assert(e.deal_btn.vis == 0 and e.deal_btn.w.opacity == 1.0, "button settles at opacity 1.0")
                assert(e.deal_btn_glow.vis == 1, "restrained glow collapses after ~1.05s")

                -- Transition into player_turn with 1 deal already accepted -> re-triggers brief cue & shows "吧台交易 · 余1 · B"
                h.set_view({ phase = "player_turn", can_buy_no_peek = false, can_buy_dare = true, deals_accepted_this_match = 1 })
                h.tick(0.15)
                assert(e.deal_btn.vis == 0 and e.deal_btn.text == "吧台交易 · 余1 · B",
                    "player_turn label with 1 remaining: " .. tostring(e.deal_btn.text))
                assert(e.deal_btn_glow.vis == 3, "kind transition (no_peek -> table) triggers restrained glow cue")

                -- Unavailable phases / conditions MUST completely hide deal_btn & deal_btn_glow
                for _, bad in ipairs({
                    { phase = "player_select_glass" },
                    { phase = "round_settlement" },
                    { phase = "goddess_turn" },
                    { phase = "match_over" },
                    { phase = "player_turn", deals_this_deal = 1 },
                    { phase = "player_turn", deals_accepted_this_match = 2 },
                    { phase = "player_turn", deal_enabled = false },
                    { phase = "player_turn", pending_deal = { deal_id = "d1", kind = "dialogue", price = 50, state = "awaiting_goddess", deadline_at = os.time() + 10 } },
                    { phase = "player_turn", dare = { enabled = true, status = "awaiting_push" } },
                }) do
                    h.set_view(bad)
                    h.tick(0.2)
                    assert(e.deal_btn.vis == 1 and e.deal_btn_glow.vis == 1,
                        "deal entry must hide completely when unusable (phase=" .. tostring(bad.phase) .. ")")
                end

                -- Insufficient coins (< min_price 10) hides entry cleanly
                env.coins = 5
                h.set_view({ phase = "player_turn", can_buy_dare = true })
                h.tick(0.2)
                assert(e.deal_btn.vis == 1, "deal entry hides when player coins < min_price")
                env.coins = 200
                h.tick(0.2)
                assert(e.deal_btn.vis == 0, "deal entry reappears once player coins >= min_price")

                -- Hand overflow discard / Esc game menu / settings page hide deal entry
                exec.native_discard = {}
                h.tick(0.15)
                assert(e.deal_btn.vis == 1, "deal entry hides during native_discard")
                exec.native_discard = nil
                env.gm_open = true
                h.tick(0.6)
                assert(e.deal_btn.vis == 1, "deal entry hides while Esc game menu is visible")
                env.gm_open = false
                h.tick(0.6)
                assert(e.deal_btn.vis == 0, "deal entry returns cleanly after Esc menu closes")
                return "ok"
            end
            """
        )
        assert run(h) == "ok"


def test_deal_compose_mouse_buttons_dialogue_dare_price_cancel_and_counter():
    lua = _make_lua()
    with tempfile.TemporaryDirectory(prefix="tipsy_mouse_ui_") as tmp:
        h = lua.eval(HARNESS_LUA)(str(Path(tmp)).replace("\\", "/"))
        run = lua.eval(
            r"""
            function(h)
                local ui, env, exec = h.ui, h.env, h.exec
                env.in_match = true
                h.set_view({ phase = "player_turn", mode = "hell", can_buy_dare = true })
                h.tick(0.6)
                local e = ui._dl.e

                -- Click the deal entry button at bottom-right with pure mouse
                h.click_at(1760, 1024)
                assert(ui.chat_open == true and ui.chat_mode == "deal", "clicking deal entry opens deal compose")
                h.tick(0.15)

                -- Verify click-through blocker and ALL compose buttons are Visible (0)
                assert(e.bill_blocker.vis == 0, "bill_blocker must be Visible (0) to block click-through")
                for _, key in ipairs({
                    "deal_minus50", "deal_minus", "deal_plus", "deal_plus50",
                    "deal_kind_dialogue", "deal_kind_dare", "deal_cancel",
                }) do
                    assert(e[key] ~= nil and e[key].vis == 0, key .. " must be Visible (0) in Hell player_turn compose")
                end
                assert(ui.chat_send_label.text == "开价", "send button displays 开价 in deal mode")
                assert(e.deal_kind_dialogue.text == "● 买台词" and e.deal_kind_dialogue.selected == true,
                    "dialogue button starts clearly highlighted: " .. tostring(e.deal_kind_dialogue.text))
                assert(e.deal_kind_dare.text == "逼推杯" and e.deal_kind_dare.selected == false,
                    "dare button starts unhighlighted: " .. tostring(e.deal_kind_dare.text))

                -- Click empty area on the deal bill (top-left inside 984x234 bill) -> MUST NOT close compose!
                h.tick(0.15)
                h.click_at(540, 710)
                assert(ui.chat_open == true and ui.chat_mode == "deal",
                    "clicking blank area on deal bill must not close compose")

                -- Pure-mouse price adjustments: default 50 -> +50 (100) -> +10 (110) -> -10 (100) -> -50 (50) -> +50 (100)
                assert(ui._deal.price == 50, "default price 50")
                h.tick(0.1); h.click_at(1344, 793) -- +50 (bill 384, 16 -> 1344, 793.6)
                assert(ui._deal.price == 100 and ui.chat_open, "+50 click -> 100, got " .. tostring(ui._deal.price))
                h.tick(0.1); h.click_at(1226, 793) -- +10 (bill 266, 16 -> 1226, 793.6)
                assert(ui._deal.price == 110, "+10 click -> 110, got " .. tostring(ui._deal.price))
                h.tick(0.1); h.click_at(694, 793) -- -10 (bill -266, 16 -> 694, 793.6)
                assert(ui._deal.price == 100, "-10 click -> 100, got " .. tostring(ui._deal.price))
                h.tick(0.1); h.click_at(576, 793) -- -50 (bill -384, 16 -> 576, 793.6)
                assert(ui._deal.price == 50, "-50 click -> 50, got " .. tostring(ui._deal.price))
                h.tick(0.1); h.click_at(1344, 793) -- +50 -> 100
                assert(ui._deal.price == 100)

                -- Pure-mouse switch to 「逼推杯」 (bill 116, 77 -> 1076, 854.6)
                h.tick(0.1); h.click_at(1076, 854)
                assert(ui.chat_open and ui._deal.kind == "dare", "clicking 逼推杯 selects dare")
                assert(e.deal_kind_dare.text == "● 逼推杯" and e.deal_kind_dare.selected == true, "逼推杯 highlighted")
                assert(e.deal_kind_dialogue.text == "买台词" and e.deal_kind_dialogue.selected == false, "买台词 unhighlighted")

                -- Pure-mouse switch back to 「买台词」 (bill -116, 77 -> 844, 854.6)
                h.tick(0.1); h.click_at(844, 854)
                assert(ui.chat_open and ui._deal.kind == "dialogue", "clicking 买台词 selects dialogue")
                assert(e.deal_kind_dialogue.text == "● 买台词" and e.deal_kind_dialogue.selected == true, "买台词 highlighted")
                assert(e.deal_kind_dare.text == "逼推杯" and e.deal_kind_dare.selected == false, "逼推杯 unhighlighted")

                -- Pure-mouse 「取消」 button (bill 346, 77 -> 1306, 854.6) closes compose cleanly
                h.tick(0.1); h.click_at(1306, 854)
                assert(ui.chat_open == false and ui._deal.stage == nil and #exec.calls == 0,
                    "clicking 取消 closes compose without offering")

                -- Hell mode when can_buy_dare == false: 「逼推杯」 is clearly disabled, clicking shows toast & stays dialogue
                h.set_view({ phase = "player_turn", mode = "hell", can_buy_dare = false })
                h.tick(0.3)
                assert(ui:open_deal_bar() == true)
                h.tick(0.2)
                assert(e.deal_kind_dialogue.vis == 0 and e.deal_kind_dare.vis == 0,
                    "Hell mode shows both buttons with dare disabled")
                assert(e.deal_kind_dare.disabled == true and e.deal_kind_dare.text == "逼推杯 · 不可用",
                    "disabled dare copy: " .. tostring(e.deal_kind_dare.text))
                assert((e.deal_kind_dare.w.opacity or 1) < 0.5, "disabled dare is dimmed")
                h.click_at(1076, 854)
                assert(ui._deal.kind == "dialogue" and ui.chat_open == true,
                    "clicking disabled 逼推杯 must keep kind=dialogue")
                assert(ui.toast_text.text:find("无法逼推杯", 1, true) ~= nil, "disabled dare toast shown")
                assert(ui.toast_text.text:find("催眠", 1, true) == nil, "toast must not mention 催眠")
                ui:close_chat_input()

                -- Chaos mode: 「逼推杯」 is cleanly hidden (Collapsed), 「买台词」 remains visible & active
                h.set_view({ phase = "player_turn", mode = "chaos", can_buy_dare = false, dare = { enabled = false } })
                h.tick(0.3)
                assert(ui:open_deal_bar() == true)
                h.tick(0.2)
                assert(e.deal_kind_dialogue.vis == 0 and e.deal_kind_dare.vis == 1,
                    "Chaos mode shows 买台词 and hides 逼推杯")
                -- Clicking 开价 with empty text in 买台词 mode must show validation toast & stay open
                ui.chat_input.text = ""
                h.click_at(1320, 982)
                assert(ui.chat_open == true and #exec.calls == 0,
                    "empty dialogue 开价 click keeps compose open without submitting")
                assert(ui.toast_text.text:find("写下你想听她说的话", 1, true) ~= nil,
                    "empty dialogue 开价 click shows validation toast: " .. tostring(ui.toast_text.text))
                ui.chat_input.text = "给我笑一个"
                h.tick(0.15)
                h.click_at(1320, 982) -- right-side 开价 pill
                assert(ui.chat_open == false and #exec.calls == 1, "clicking 开价 submits deal")
                assert(exec.calls[1].kind == "dialogue" and exec.calls[1].price == 100 and exec.calls[1].text == "给我笑一个")

                -- Counter-offer mouse buttons: 成交 (1038, 854) and 算了 (1240, 854)
                h.set_view({
                    phase = "player_turn",
                    pending_deal = { deal_id = "d1", kind = "dialogue", price = 100, counter_price = 140,
                                     state = "awaiting_player", deadline_at = os.time() + 15, deal_index = 1 },
                })
                h.tick(0.3)
                assert(e.bill_blocker.vis == 0 and e.deal_yes.vis == 0 and e.deal_no.vis == 0,
                    "counter bill and both buttons must be Visible (0)")
                local counter_handle = ui._locks.deal_counter.handle
                assert(counter_handle.owner == ui._dl.host and counter_handle.reason == "TipsyMCP_DealCounter"
                    and counter_handle.max_s > 0 and counter_handle.max_s < 16,
                    "the bill owns a native lock capped by the remaining counter deadline")
                h.tick(0.3)
                assert(ui._locks.deal_counter.handle == counter_handle, "counter refresh does not renew its lock")
                -- Esc Game Menu or modal MUST hide counter bill/blocker & suppress counter clicks
                env.gm_open = true
                h.tick(0.2)
                assert(e.bill_blocker.vis == 1 and e.deal_yes.vis == 1 and e.deal_no.vis == 1,
                    "Esc game menu hides deal bill_blocker and counter buttons")
                assert(not ui._locks.deal_counter and env.released_handles[#env.released_handles] == counter_handle,
                    "opening the native menu releases just the bill's handle")
                h.click_at(1038, 854)
                assert(#exec.calls == 1, "clicking under Esc game menu must not fire counter response")
                env.gm_open = false
                assert(ui:modal_input_acquire("modal_over_bill") == true)
                h.tick(0.2)
                assert(e.bill_blocker.vis == 1 and e.deal_yes.vis == 1 and e.deal_no.vis == 1,
                    "modal overlay hides deal bill_blocker and counter buttons")
                assert(ui._locks.modal and not ui._locks.deal_counter, "settings owns its own lock over the hidden bill")
                ui:modal_input_release("modal_over_bill")
                h.tick(0.3)
                assert(e.bill_blocker.vis == 0 and e.deal_yes.vis == 0 and e.deal_no.vis == 0,
                    "counter bill returns after menu/modal closes")
                h.tick(0.25)
                h.click_at(1240, 854) -- 算了
                assert(#exec.calls == 2 and exec.calls[2].name == "human_respond_deal_counter" and exec.calls[2].accept == false,
                    "clicking 算了 declines counter")
                h.set_view({
                    pending_deal = { deal_id = "d2", kind = "dialogue", price = 100, counter_price = 140,
                                     state = "awaiting_player", deadline_at = os.time() + 15, deal_index = 1 },
                })
                h.tick(0.3)
                h.click_at(1038, 854) -- 成交
                assert(#exec.calls == 3 and exec.calls[3].name == "human_respond_deal_counter"
                    and exec.calls[3].accept and exec.calls[3].deal_id == "d2",
                    "clicking 成交 accepts counter")
                return "ok"
            end
            """
        )
        assert run(h) == "ok"


def test_small_round_chat_fab_visibility_styling_and_mouse_chat_flow():
    lua = _make_lua()
    with tempfile.TemporaryDirectory(prefix="tipsy_mouse_ui_") as tmp:
        h = lua.eval(HARNESS_LUA)(str(Path(tmp)).replace("\\", "/"))
        run = lua.eval(
            r"""
            function(h)
                local ui, env, exec, ipc = h.ui, h.env, h.exec, h.ipc
                h.tick(0.6)

                -- Zero UMG.Button constructed anywhere on overlay
                for _, cls_path in ipairs(h.constructed) do
                    assert(cls_path ~= "/Script/UMG.Button", "must not construct UMG.Button")
                end
                assert(ui.chat_fab ~= nil and ui.chat_fab_label ~= nil, "chat_fab constructed")
                assert(ui.chat_fab_label.text == "说", "concise CJK label without tofu glyphs")
                assert(ui.chat_fab.IsFocusable == false, "chat_fab must never steal Slate focus")
                assert(ui.chat_fab.Background.DrawAs == 4 and ui.chat_fab.Background.OutlineSettings.RoundingType == 1,
                    "chat_fab uses RoundedBox + HalfHeightRadius (circle)")

                -- Outside match (Title / 3D bar): hidden and overlay host stays HitTestInvisible (3)
                assert(ui.chat_fab.vis == 1 and ui.host_widget.vis == 3,
                    "chat_fab hidden outside match and host passive")

                -- Enter active AI match tabletop -> small round button appears
                env.in_match = true
                h.set_view({ phase = "player_turn" })
                h.tick(0.4)
                assert(ui.chat_fab.vis == 0 and ui.host_widget.vis == 4,
                    "chat_fab Visible (0) on tabletop and host SelfHitTestInvisible (4)")
                -- Fallback subtitle on the same overlay canvas MUST stay HitTestInvisible (3) so it never blocks clicks
                assert(ui:show_fallback_subtitle("goddess", "测试字幕") == true)
                assert(ui.fallback_border.vis == 3,
                    "fallback_border must be HitTestInvisible (3) while overlay host is SelfHitTestInvisible (4)")

                -- Hidden in 3D bar SearchMode
                env.in_search = true
                h.tick(0.15)
                assert(ui.chat_fab.vis == 1 and ui.host_widget.vis == 3, "chat_fab hides in 3D bar exploration")
                env.in_search = false
                h.tick(0.15)
                assert(ui.chat_fab.vis == 0, "chat_fab returns on tabletop")

                -- Hidden in Native mode (goddess_mode == "off")
                ipc.paused_seats.goddess = true
                h.tick(0.15)
                assert(ui.chat_fab.vis == 1, "chat_fab hides in Native mode")
                ipc.paused_seats.goddess = false
                h.tick(0.15)
                assert(ui.chat_fab.vis == 0, "chat_fab returns in AI mode")

                -- Hidden during cutscene/script in non-interactive phase, match_over, Esc menu, modals, HandCheck, discard
                h.set_view({ phase = "round_settlement" })
                env.script_running = true
                h.tick(0.15)
                assert(ui.chat_fab.vis == 1, "chat_fab hides during cutscene/script in settlement")
                env.script_running = false
                h.set_view({ phase = "match_over" })
                h.tick(0.15)
                assert(ui.chat_fab.vis == 1, "chat_fab hides on match_over")
                h.set_view({ phase = "player_turn" })
                env.gm_open = true
                h.tick(0.6)
                assert(ui.chat_fab.vis == 1, "chat_fab hides under Esc game menu")
                env.gm_open = false
                exec.native_discard = {}
                h.tick(0.6)
                assert(ui.chat_fab.vis == 1, "chat_fab hides during native discard prompt")
                exec.native_discard = nil
                h.tick(0.2)
                assert(ui.chat_fab.vis == 0, "chat_fab visible again on clean tabletop")

                -- Pure-mouse click on chat_fab (48, 1036 inside [26,70]x[1014,1058]) opens chat & auto-hides fab!
                h.tick(0.3)
                h.click_at(48, 1036)
                assert(ui.chat_open == true and ui.chat_mode == "chat", "clicking round chat button opens chat")
                assert(ui.chat_fab.vis == 1, "chat_fab auto-hides while chat bar is open")

                -- Pure-mouse outside-click right over the fab corner closes chat WITHOUT immediately reopening!
                h.tick(0.2)
                h.click_at(48, 1036)
                assert(ui.chat_open == false, "outside click closes chat")
                h.tick(0.05)
                assert(ui.chat_open == false, "arming guard prevents immediate reopen on same corner click")

                -- Pure-mouse chat + 「用催眠卡发送」 flow when hypnosis card is held
                h.set_view({
                    phase = "player_turn",
                    hypnosis_hand_phase = true,
                    hypnosis = {
                        enabled = true, mod_hand_count = 1,
                        mod_hand = { { index = 0, id = "MOD_HYPNOSIS", name = "催眠", playable = true,
                                       min_alcohol = 8, success_chance = 0.70 } },
                        current_chance = 0.70, chance_stage = "B",
                        pending_effect_choice = false, kiss_sync_used = false,
                    },
                })
                h.tick(0.35)
                assert(ui._chat_fab_state.hyp_ready == true, "chat_fab notices hypnosis card readiness")
                h.click_at(48, 1036)
                assert(ui.chat_open == true, "reopened chat via mouse fab")
                h.tick(0.3)
                assert(ui._chat_hyp_shown == true, "用催眠卡发送 pill available when opened from mouse fab")
                ui.chat_input.text = "纯鼠标催眠台词"
                h.click_at(1200, 982) -- 用催眠卡发送 pill
                assert(ui.chat_open == false and #h.pushed_chats == 1, "sent chat with hypnosis via mouse")
                assert(#exec.calls == 1 and exec.calls[1].name == "human_play_hypnosis"
                    and exec.calls[1].opts.direct_effect == "dialogue_only"
                    and exec.calls[1].opts.text == "纯鼠标催眠台词")
                return "ok"
            end
            """
        )
        assert run(h) == "ok"


def test_e_key_3d_bar_input_restore_and_cross_travel_lock_handle():
    lua = _make_lua()
    with tempfile.TemporaryDirectory(prefix="tipsy_mouse_ui_") as tmp:
        h = lua.eval(HARNESS_LUA)(str(Path(tmp)).replace("\\", "/"))
        run = lua.eval(
            r"""
            function(h)
                local ui, env, pc, input_calls = h.ui, h.env, h.pc, h.input_calls
                env.in_match = true
                h.set_view({ phase = "player_turn" })
                h.tick(0.6)

                -- 1. Chat opened on tabletop (pc.bShowMouseCursor == true), then scene transitions into 3D Bar SearchMode
                pc.bShowMouseCursor = true
                assert(ui:open_chat_input() == true)
                env.in_match = false
                env.in_search = true
                for i = #input_calls, 1, -1 do input_calls[i] = nil end
                ui:close_chat_input()
                assert(input_calls[1] == "GameOnly" and pc.bShowMouseCursor == false,
                    "close_chat_input in 3D bar MUST restore GameOnly + hidden cursor despite stale pre_cursor=true")
                assert(input_calls[2] == "FocusViewport", "close_chat_input must focus game viewport")

                -- 2. Modal opened on tabletop (pc.bShowMouseCursor == true), then scene transitions into 3D Bar SearchMode
                env.in_search = false
                env.in_match = true
                pc.bShowMouseCursor = true
                assert(ui:modal_input_acquire("settings_test") == true)
                env.in_match = false
                env.in_search = true
                for i = #input_calls, 1, -1 do input_calls[i] = nil end
                ui:modal_input_release("settings_test")
                assert(input_calls[1] == "GameOnly" and pc.bShowMouseCursor == false,
                    "modal_input_release in 3D bar MUST restore GameOnly + hidden cursor despite stale pre_cursor=true")
                assert(input_calls[2] == "FocusViewport", "modal_input_release must focus game viewport")

                -- 2b. Modal opened over native Esc game menu while _gm_visible == true keeps native menu input intact
                pc.bShowMouseCursor = true
                ui._gm_visible = true
                assert(ui:modal_input_acquire("over_gm", { keep_input_mode = true }) == true)
                for i = #input_calls, 1, -1 do input_calls[i] = nil end
                ui:modal_input_release("over_gm")
                assert(#input_calls == 0 and pc.bShowMouseCursor == true,
                    "modal over active Esc game menu must not force GameOnly")
                ui._gm_visible = false

                -- 3. Cross-travel lock handle release: owner widget becomes invalid before release_input_lock()
                local travel_owner = h.mk_widget("TravelHostWidget")
                local handles_before = #env.released_handles
                local owners_before = #env.released_owners
                assert(ui:acquire_input_lock("travel_tag", pc, "TipsyMCP_Travel", 60.0, travel_owner) == true)
                assert(ui._locks.travel_tag ~= nil and ui._locks.travel_tag.handle ~= nil,
                    "acquire_input_lock must store returned FBCS_InputLockHandle")
                local saved_handle = ui._locks.travel_tag.handle
                travel_owner:Invalidate()
                ui:release_input_lock("travel_tag", pc)
                assert(ui._locks.travel_tag == nil, "lock entry cleared")
                assert(#env.released_handles == handles_before + 1 and env.released_handles[#env.released_handles] == saved_handle,
                    "release_input_lock must call ReleaseLock(handle) even when owner became invalid across travel")
                assert(#env.released_owners == owners_before,
                    "must NOT call ReleaseLocksByOwner on invalid owner or substitute pc")
                return "ok"
            end
            """
        )
        assert run(h) == "ok"


def test_single_frame_taps_between_bridge_ticks(tmp_path: Path) -> None:
    lua = _make_lua()
    lua.execute("""
        local cfg = require("config")
        cfg.ipc.dir = ...
        local bridge = require("main")
        local now, frame, pressed = 0, nil, false
        local key_count, clicks, bridge_ticks = 0, 0, 0
        os.clock = function() return now end
        EngineTickAvailable = true
        ExecuteInGameThread = function() end -- do not launch a live server
        LoopInGameThreadWithDelay = function() error("expected the frame scheduler") end
        LoopInGameThreadAfterFrames = function(n, callback)
            assert(n == 1)
            frame = callback
        end
        local pc = {
            IsValid = function() return true end,
            IsInputKeyDown = function() return false end,
            WasInputKeyJustPressed = function(_, k) return pressed and k.KeyName == "F5" end,
        }
        bridge.ui.get_cached_pc = function() return pc end
        bridge.ui.toggle_ai_settings_page = function() key_count = key_count + 1 end
        bridge.hotkeys:install()
        bridge.ui.get_lmb_state = function() return pressed, pressed end
        bridge.ui.tick_game_thread = function() if pressed then clicks = clicks + 1 end end
        bridge.executor.tick_deferred = function() bridge_ticks = bridge_ticks + 1 end
        bridge.start()
        now = 1
        frame()
        now, pressed = 1.008, true
        frame()
        now, pressed = 1.016, false
        frame()
        assert(key_count == 1 and clicks == 1, "one-frame key and mouse edges must reach the UI once")
        assert(bridge_ticks == 1, "mouse edge must not accelerate timers or IPC")
    """, tmp_path.as_posix())


def test_modal_input_is_delivered_once_from_isolated_lua_state(tmp_path: Path) -> None:
    shared: dict[str, float] = {}
    relay = _make_lua()
    relay.globals().put = shared.__setitem__
    relay.execute("""
        Key = setmetatable({}, {__index = function(_, name) return name end})
        ModRef = {SetSharedVariable = function(_, k, v) put(k, v) end}
        handlers = {}
        RegisterKeyBind = function(key, handler) handlers[key] = handler end
        os.clock = function() return now end
        dofile(...)
    """, (SCRIPTS_DIR.parents[1] / "TipsyGoddessInput/Scripts/main.lua").as_posix())
    game = _make_lua()
    game.globals().get_stamp = shared.get
    game.execute("""
        require("config").ipc.dir = ...
        ModRef = {GetSharedVariable = function(_, k) return get_stamp(k) end}
        EngineTickAvailable = true
        LoopInGameThreadWithDelay = function() error("must use EngineTick") end
        LoopInGameThreadAfterFrames = function(_, cb) frame = cb end
        ExecuteInGameThread = function() end
        os.clock = function() return now end
        now = 1
        local bridge = require("main")
        local pc = { IsValid=function() return true end,
            IsInputKeyDown=function() return false end, WasInputKeyJustPressed=function() return false end }
        local ui = bridge.ui
        ui.get_cached_pc = function() return pc end
        ui._locks.modal = {}
        simulated_ui = ui
        clicks, escapes = 0, 0
        ui.tick_game_thread = function()
            if ui:get_lmb_active() then clicks = clicks + 1 end
        end
        ui.handle_escape = function() escapes = escapes + 1 end
        bridge.hotkeys:install()
        bridge.start()
    """, tmp_path.as_posix())
    relay.execute("now = 1; handlers.ESCAPE()")
    game.execute("frame(); assert(escapes == 0)")
    relay.execute("now = 1.02; handlers.LEFT_MOUSE_BUTTON(); handlers.ESCAPE()")
    game.execute("now = 1.03; frame(); now = 1.06; frame(); assert(clicks == 1 and escapes == 1)")
    relay.execute("now = 2; handlers.LEFT_MOUSE_BUTTON()")
    game.execute("now = 5; frame(); assert(clicks == 1)")
    game.execute("""
        simulated_ui._locks = {chat={}}
        simulated_ui._deferred_lock_releases.chat = {release_at=5.18, hard_deadline=5.35}
    """)
    relay.execute("now = 5.01; handlers.LEFT_MOUSE_BUTTON(); handlers.ESCAPE()")
    game.execute("now = 5.02; frame(); assert(clicks == 1 and escapes == 1)")
    game.execute("""
        simulated_ui._deferred_lock_releases.chat = nil
        simulated_ui._locks = {deal_counter={}}
        now = 5.1
        frame()
        assert(clicks == 1 and escapes == 1)
    """)
