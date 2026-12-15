-- TipsyGoddessMCP In-Game Hotkeys Module (100% GameThread APlayerController polling)
-- Never uses UE4SS RegisterKeyBind: in RE-UE4SS v4.0.0, RegisterKeyBind callbacks run on the
-- UE4SS Event Loop thread directly inside the mod's shared lua_State concurrently with GameThread
-- LoopInGameThreadWithDelay / RegisterHook callbacks, causing Lua VM stack/table corruption crashes.
-- Instead, tick_game_thread() polls APlayerController:IsInputKeyDown / WasInputKeyJustPressed on the
-- UE GameThread at 50Hz with rising-edge + debounce guards.
-- Provides debounced hotkeys for:
-- - F8:  Toggle global AI takeover pause/resume (releases any held Goddess turn immediately)
-- - F9:  Toggle Player AI takeover pause/resume
-- - F10: Toggle Goddess AI takeover pause/resume
-- - T:     Open the in-game chat line (tabletop only; ignored while typing inside the chat box!)
-- - Enter: Submit the in-game chat line when open (IME-safe 60ms text-delta check); when the chat line is
--          closed, Enter handles a cutscene, discard prompt or bar-deal counter-offer.
-- - F7:    Cycle the chat target ("all" -> "goddess" -> "player")
-- - F5:    Open/close the "AI 对局设置" page (title, match, story)
-- - Esc:   Close the chat input or top-most settings page, then the v2.0 directive layer (点杯模式 / 还价条 /
--          催眠选项) via ui:handle_escape — only acts while something is open; never consumes the key
-- - H/B:   Directive hotkeys (config.directives.hotkeys): H plays 催眠 from the hand (or reopens a pending
--          choice), B opens the bar-deal compose strip; set the config
--          value to false to disable either one. Both are ignored while typing / while any page is open.
-- All feedback is shown via ui:show_system_toast (top-left system channel, plain Chinese, no speaker names).

local state_reader = require("state_reader")
local is_valid     = state_reader.is_valid
local safe_call    = state_reader.safe_call
local same_uobj    = state_reader.same_uobj

local hotkeys = {}
hotkeys.__index = hotkeys

-- Map config/UE4SS key names to Unreal Engine EKeys FName strings.
local UE_KEY_ALIASES = {
    ESCAPE = "Escape",
    ESC = "Escape",
    RETURN = "Enter",
    ENTER = "Enter",
    SPACE = "SpaceBar",
    SPACEBAR = "SpaceBar",
    TAB = "Tab",
    BACKSPACE = "BackSpace",
    DELETE = "Delete",
    INSERT = "Insert",
    HOME = "Home",
    END = "End",
    PAGEUP = "PageUp",
    PAGEDOWN = "PageDown",
    LEFT = "Left",
    RIGHT = "Right",
    UP = "Up",
    DOWN = "Down",
    LEFT_MOUSE_BUTTON = "LeftMouseButton",
    RIGHT_MOUSE_BUTTON = "RightMouseButton",
    MIDDLE_MOUSE_BUTTON = "MiddleMouseButton",
    ["0"] = "Zero",
    ["1"] = "One",
    ["2"] = "Two",
    ["3"] = "Three",
    ["4"] = "Four",
    ["5"] = "Five",
    ["6"] = "Six",
    ["7"] = "Seven",
    ["8"] = "Eight",
    ["9"] = "Nine",
}

local function make_fname(str)
    if type(FName) == "function" then
        local ok, fn = pcall(FName, str)
        if ok and fn ~= nil then
            return fn
        end
    end
    return str
end

local function resolve_ue_key_name(key_name)
    if type(key_name) ~= "string" or key_name == "" then
        return nil
    end
    local trimmed = key_name:gsub("^%s+", ""):gsub("%s+$", "")
    if trimmed == "" then
        return nil
    end
    local upper = trimmed:upper()
    if UE_KEY_ALIASES[upper] ~= nil then
        return UE_KEY_ALIASES[upper]
    end
    if upper:match("^F%d+$") or upper:match("^[A-Z]$") then
        return upper
    end
    return trimmed
end

function hotkeys.new(cfg, ipc_client, ui, executor)
    local self = setmetatable({}, hotkeys)
    self.cfg = cfg
    self.ipc = ipc_client
    self.ui = ui
    self.executor = executor
    self.last_trigger = {}
    self.bindings = {}
    self._last_pc = nil
    self.installed = false
    -- Let the UI follow action_executor's per-turn peek flags (T5 residual marker) without touching main.lua
    if ui and type(ui.attach_executor) == "function" and executor ~= nil then
        pcall(function() ui:attach_executor(executor) end)
    end
    return self
end

-- System feedback goes to the top-left toast channel (never a character subtitle)
function hotkeys:toast(text, level)
    if self.ui and type(self.ui.show_system_toast) == "function" then
        self.ui:show_system_toast(text, level or "info")
    end
end

function hotkeys:log(msg)
    local prefix = (self.cfg.logging and self.cfg.logging.prefix) or "[TipsyGoddessMCP]"
    print(string.format("%s [Hotkeys] %s\n", prefix, tostring(msg)))
end

function hotkeys:can_trigger(action_name, custom_debounce_s)
    local debounce = custom_debounce_s or (self.cfg.hotkeys and self.cfg.hotkeys.debounce_s) or 0.25
    local now = os.clock()
    local prev = self.last_trigger[action_name] or 0
    if (now - prev) < debounce then
        return false
    end
    self.last_trigger[action_name] = now
    return true
end

function hotkeys:get_player_controller()
    if self.ui and type(self.ui.get_cached_pc) == "function" then
        local pc = self.ui:get_cached_pc()
        if is_valid(pc) then
            return pc
        end
    end
    if type(FindFirstOf) == "function" then
        local ok1, pc1 = pcall(FindFirstOf, "BP_PlayerController_MainGame_C")
        if ok1 and is_valid(pc1) then
            return pc1
        end
        local ok2, pc2 = pcall(FindFirstOf, "PlayerController")
        if ok2 and is_valid(pc2) then
            return pc2
        end
    end
    return nil
end

function hotkeys:bind_safe(action_name, key_name, callback, custom_debounce_s)
    local ue_key_name = resolve_ue_key_name(key_name)
    if not ue_key_name then
        self:log("Skipping unknown hotkey '" .. tostring(key_name) .. "' for " .. action_name)
        return false
    end
    self.bindings[#self.bindings + 1] = {
        action_name = action_name,
        key_name = tostring(key_name),
        ue_key_name = ue_key_name,
        fkey = nil,
        callback = callback,
        debounce_s = custom_debounce_s,
        was_down = false,
    }
    self:log(string.format("Bound %s (%s) -> %s [GameThread]", tostring(key_name), ue_key_name, action_name))
    return true
end

--- Poll all registered hotkeys 100% on the UE GameThread (called from main.lua 50Hz tick).
function hotkeys:tick_game_thread()
    if not self.installed or #self.bindings == 0 then
        return
    end
    local pc = self:get_player_controller()
    if not is_valid(pc) then
        if self._last_pc ~= nil then
            self._last_pc = nil
            for i = 1, #self.bindings do
                self.bindings[i].was_down = false
            end
        end
        return
    end
    if self._last_pc == nil or not same_uobj(self._last_pc, pc) then
        self._last_pc = pc
        for i = 1, #self.bindings do
            self.bindings[i].was_down = false
        end
    end

    for i = 1, #self.bindings do
        local b = self.bindings[i]
        if b.fkey == nil then
            b.fkey = { KeyName = make_fname(b.ue_key_name) }
        end
        local ok_d, is_down = safe_call(pc, "IsInputKeyDown", b.fkey)
        local ok_j, just_pressed = safe_call(pc, "WasInputKeyJustPressed", b.fkey)
        local down = (ok_d and is_down == true) or (ok_j and just_pressed == true)
        local rising = (ok_j and just_pressed == true) or (down and not b.was_down)
        b.was_down = down
        if rising and self:can_trigger(b.action_name, b.debounce_s) then
            local cb_ok, cb_err = pcall(b.callback)
            if not cb_ok then
                self:log("Hotkey '" .. b.action_name .. "' error: " .. tostring(cb_err))
            end
        end
    end
end

function hotkeys:install()
    if self.installed then
        return
    end
    self.installed = true

    local hk = self.cfg.hotkeys or {}

    -- 0. Opt-in AI Fast-Forward toggle (default F6; disabled by default during human play!)
    self:bind_safe("toggle_fast_forward", hk.toggle_fast_forward or hk.toggle_pure_battle or "F6", function()
        local enabled = self.ipc:toggle_fast_forward()
        self:log("AI Fast-Forward = " .. tostring(enabled))
        if self.ui then
            self.ui:refresh_status_pill()
            self:toast(enabled and "加速演出：开启" or "加速演出：关闭")
        end
    end)

    -- 1. Global AI takeover pause/resume (default F8)
    self:bind_safe("toggle_all_pause", hk.toggle_all_pause or "F8", function()
        local is_paused = self.ipc:toggle_global_pause()
        self:log("Global AI takeover pause = " .. tostring(is_paused))
        if self.ui then
            self.ui:refresh_status_pill()
            self:toast(is_paused and "AI 接管已暂停，由你亲自操作" or "AI 接管已恢复")
        end
    end)

    -- 2. Player seat pause/resume (default F9)
    self:bind_safe("toggle_player_pause", hk.toggle_player_pause or "F9", function()
        local is_paused = self.ipc:toggle_seat_pause("player")
        self:log("Player seat AI takeover pause = " .. tostring(is_paused))
        if self.ui then
            self.ui:refresh_status_pill()
            self:toast(is_paused and "由 AI 替我出手：关闭" or "由 AI 替我出手：开启")
        end
    end)

    -- 3. Goddess seat pause/resume (default F10)
    self:bind_safe("toggle_goddess_pause", hk.toggle_goddess_pause or "F10", function()
        local is_paused = self.ipc:toggle_seat_pause("goddess")
        self:log("Goddess seat AI takeover pause = " .. tostring(is_paused))
        if self.ui then
            self.ui:refresh_status_pill()
            self:toast(is_paused and "女神：游戏原生" or "女神 AI 已恢复")
        end
    end)

    -- 4. Open the chat line (default T; ignored while the chat box is already open so 't' can be typed!)
    self:bind_safe("toggle_chat_input", hk.toggle_chat_input or "T", function()
        if not self.ui then
            return
        end
        if self.ui:is_chat_open() then
            -- Do NOT close on 'T' while typing inside the EditableTextBox!
            return
        end
        self.ui:open_chat_input()
    end)

    -- 5. Cycle the chat target (default F7)
    self:bind_safe("cycle_chat_target", hk.cycle_chat_target or "F7", function()
        if not self.ui then
            return
        end
        local new_target = self.ui:cycle_chat_target()
        local names = self.ui.CHAT_TARGET_CN or {}
        self:toast("对话对象：" .. (names[new_target] or tostring(new_target)))
    end)

    -- 6. "AI 对局设置" page toggle (default F5; legacy key name toggle_corner_pin is still honoured;
    --    set hk.toggle_ai_settings_page = false to disable)
    local page_key = hk.toggle_ai_settings_page
    if page_key == nil and type(hk.toggle_corner_pin) == "string" then
        page_key = hk.toggle_corner_pin
    end
    if page_key ~= false then
        self:bind_safe("toggle_ai_settings_page", page_key or "F5", function()
            if self.ui and type(self.ui.toggle_ai_settings_page) == "function" then
                self.ui:toggle_ai_settings_page()
            end
        end)
    end

    -- 7. Esc closes the chat bar or top-most settings page (no-op while none is open; the game still sees Esc)
    if hk.close_settings_page ~= false then
        self:bind_safe("close_settings_page", hk.close_settings_page or "ESCAPE", function()
            if self.ui and type(self.ui.handle_escape) == "function" then
                self.ui:handle_escape()
            end
        end)
    end

    -- 8. Enter submits the chat box when open (IME-safe 60ms delta check in ui_immersion); when the chat line
    --    is closed, Enter handles the active directive overlay.
    if hk.submit_chat_input ~= false then
        self:bind_safe("submit_chat_input", hk.submit_chat_input or "RETURN", function()
            if not self.ui then
                return
            end
            if self.ui:is_chat_open() then
                if type(self.ui.handle_chat_enter_key) == "function" then
                    self.ui:handle_chat_enter_key()
                end
            elseif type(self.ui.handle_directive_enter) == "function" then
                self.ui:handle_directive_enter()
            end
        end, 0.08)
    end

    -- 9. v2.0 directive hotkeys (config.directives.hotkeys; false disables, default H / B).
    --    The UI validates which actions are available.
    local dir_hk = (self.cfg.directives and self.cfg.directives.hotkeys) or {}
    if dir_hk.hypnosis ~= false then
        self:bind_safe("directive_play_hypnosis", dir_hk.hypnosis or "H", function()
            if self.ui and type(self.ui.hotkey_play_hypnosis) == "function" then
                self.ui:hotkey_play_hypnosis()
            end
        end)
    end
    if dir_hk.deal ~= false then
        self:bind_safe("directive_open_deal", dir_hk.deal or "B", function()
            if self.ui and type(self.ui.open_deal_bar) == "function" then
                self.ui:open_deal_bar()
            end
        end)
    end

    -- 10. Debug (config.directives.hypnosis.debug_grant_hotkey, off by default): hand the Player one
    --     催眠 card, so the choice panel can be exercised live without waiting for a drop.
    local hyp_cfg = self.cfg.directives and self.cfg.directives.hypnosis
    local grant_key = hyp_cfg and hyp_cfg.debug_grant_hotkey
    if type(grant_key) == "string" and grant_key ~= "" then
        self:bind_safe("debug_grant_hypnosis", grant_key, function()
            if not (self.executor and type(self.executor.debug_grant_hypnosis) == "function") then
                return
            end
            local ok, reason = self.executor:debug_grant_hypnosis()
            self:log("Debug hypnosis grant: " .. tostring(ok) .. " " .. tostring(reason or ""))
            if ok then
                self:toast("调试：获得 1 张催眠卡", "info")
            else
                self:toast("调试：发卡失败 · " .. tostring(reason), "warn")
            end
        end)
    end
end

return hotkeys
