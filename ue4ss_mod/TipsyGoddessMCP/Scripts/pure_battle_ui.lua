-- TipsyGoddessMCP Pure Battle Config Logic & Unified Page Controller (UE 5.8 / UMG)
-- Pure Battle settings live as the 「纯对战模式」 tab inside ui_immersion's unified modal page
-- (opened from the single Title menu button 「模式与纯对战」, Esc game menu, or F5).
-- This module owns the draft state, presets, blessing toggles, apply/start actions, and backward-compatible
-- public API (toggle_panel, is_panel_open, open_panel, close_panel, describe_draft, ._instance).
-- Works both live (delegating UI rendering/input to ui_immersion) and headless in offline tests.
-- Font note: only CJK/ASCII and the proven ● ○ · glyphs are used.

local state_reader = require("state_reader")

local is_valid = state_reader.is_valid
local safe_call = state_reader.safe_call

local pure_battle_ui = {}
pure_battle_ui.__index = pure_battle_ui

local HP_PRESETS = { 48, 78, 108, 138, 168 }

local TEMP_SOUL_DEFS = {
    { id = "SOULS_COMMON_BLESSED01",   label = "受祝福 · 起手牌+1" },
    { id = "SOULS_COMMON_DRUNKARD01",  label = "醉鬼 · 酒量+6" },
    { id = "SOULS_COMMON_MISER01",     label = "守财奴 · 硬币翻倍" },
    { id = "SOULS_COMMON_REJECTION01", label = "拒绝 · 免刷新+1" },
    { id = "SOULS_COMMON_PRIDE05",     label = "傲慢 V · 苦艾" },
    { id = "SOULS_COMMON_SLOTH05",     label = "怠惰 V · 蜂蜜" },
    { id = "SOULS_COMMON_LUST05",      label = "色欲 V · 杏仁" },
    { id = "SOULS_COMMON_WRATH05",     label = "愤怒 V · 伏特加" },
    { id = "SOULS_COMMON_GREED05",     label = "贪婪 V · 君度" },
    { id = "SOULS_COMMON_ENVY05",      label = "嫉妒 V · 阿夸" },
    { id = "SOULS_COMMON_GLUTTONY05",  label = "暴食 V · 波本" },
}

local PAGE_TITLE = "纯对战模式"
local DEFAULT_DESC = "调整纯对战的难度、酒量与祝福（不改动剧情存档）"
local MODES = { title_start = true, in_match = true }
local PRIMARY = {
    title_start = { id = "start", label = "开始纯对战" },
    in_match = { id = "apply", label = "应用并重开对局" },
}

local function get_ui()
    local ok, mod = pcall(require, "ui_immersion")
    if ok and type(mod) == "table" then
        return mod._instance, mod
    end
    return nil, nil
end

local function copy_draft(src)
    local t = type(src) == "table" and src or {}
    local temp = {}
    if type(t.temp_souls) == "table" then
        for i = 1, math.min(3, #t.temp_souls) do
            temp[i] = t.temp_souls[i]
        end
    end
    return {
        difficulty = (t.difficulty == "hard") and "hard" or "normal",
        goddess_hp_mode = (t.goddess_hp_mode == "endless") and "endless" or "fixed",
        goddess_fixed_hp = tonumber(t.goddess_fixed_hp) or 108,
        endless_start_hp = tonumber(t.endless_start_hp) or 108,
        endless_start_round = tonumber(t.endless_start_round) or 0,
        virtue_souls_count = tonumber(t.virtue_souls_count) or 0,
        gold_silver_souls_count = tonumber(t.gold_silver_souls_count) or 0,
        temp_souls = temp,
        starting_coins = tonumber(t.starting_coins) or 300,
        reset_hand_on_rematch = (t.reset_hand_on_rematch ~= false),
    }
end

function pure_battle_ui.new(cfg, ipc_client, executor)
    local self = setmetatable({}, pure_battle_ui)
    self.cfg = cfg
    self.ipc = ipc_client
    self.executor = executor

    self.panel_open = false
    self.mode = "in_match"
    self.return_to = nil
    self.draft = copy_draft(ipc_client and ipc_client.get_pure_battle_config and ipc_client:get_pure_battle_config() or (cfg and cfg.pure_battle))

    -- UMG handles (owned by this module, ZOrder 998)
    self.shell = nil -- { host, canvas, backdrop, frame, ... } from ui_immersion._modal.build_shell
    self.buttons = {} -- { id, btn, txt, was_pressed, last_click }
    self.rows = {}
    self.temp_header_txt = nil
    self.primary_entry = nil

    self._cached_pc = nil
    self._lmb_key = nil
    self._esc_key = nil
    self._last_ensure_clock = -10.0
    self._modal_held = false
    self._keep_input = false

    pure_battle_ui._instance = self
    return self
end

function pure_battle_ui:log(msg)
    local prefix = (self.cfg and self.cfg.logging and self.cfg.logging.prefix) or "[TipsyGoddessMCP]"
    print(string.format("%s [PureBattleUI] %s\n", prefix, tostring(msg)))
end

function pure_battle_ui:is_panel_open()
    local ui = get_ui()
    if ui ~= nil then
        return ui.page_open == true and ui.page_tab == "pure_battle"
    end
    return self.panel_open == true
end

--- Public: open the Pure Battle tab of the unified modal page. mode ∈ { "title_start", "in_match" }.
function pure_battle_ui:open_panel(mode, opts)
    opts = opts or {}
    if not MODES[mode] then
        mode = (self.ipc and self.ipc:is_pure_battle_mode()) and "in_match" or "title_start"
    end
    self.mode = mode
    self.return_to = opts.return_to
    self:sync_draft_from_ipc()

    local ui = get_ui()
    if ui ~= nil and type(ui.open_ai_settings_page) == "function" then
        local ok_o = ui:open_ai_settings_page({
            tab = "pure_battle",
            pb_mode = mode,
            keep_input_mode = opts.keep_input_mode,
        })
        if ok_o then
            self.panel_open = true
            self.shell = ui.page
            self.primary_entry = ui.page and ui.page.primary_entry or nil
            self:log("Opened Pure Battle tab in unified page (mode=" .. tostring(mode) .. ")")
            return true
        end
        return false
    end

    -- Headless fallback (unit tests without ui_immersion)
    self.panel_open = true
    self:log("Opened Pure Battle panel headless (mode=" .. tostring(mode) .. ")")
    return true
end

--- Public: close the Pure Battle tab/page.
--- opts.no_return = true closes the whole modal page; otherwise if opened with return_to = "ai_settings",
--- switches back to the AI settings tab cleanly without dropping modal input.
function pure_battle_ui:close_panel(opts)
    opts = opts or {}
    if not self:is_panel_open() then
        self.panel_open = false
        self.return_to = nil
        return false
    end
    local ui = get_ui()
    local switch_back = (self.return_to == "ai_settings") and (not opts.no_return) and ui ~= nil and ui.page_open == true
    self.panel_open = false
    self.return_to = nil
    if switch_back and type(ui.set_settings_tab) == "function" then
        ui:set_settings_tab("ai")
        self:log("Returned from Pure Battle tab to AI settings tab")
        return true
    end
    if ui ~= nil and ui.page_open == true and type(ui.close_ai_settings_page) == "function" then
        ui:close_ai_settings_page()
    end
    self:log("Closed Pure Battle page")
    return true
end

--- Public (legacy): open/close.
function pure_battle_ui:toggle_panel()
    if self:is_panel_open() then
        self:close_panel()
    else
        self:open_panel(nil)
    end
    return self:is_panel_open()
end

function pure_battle_ui:sync_draft_from_ipc()
    if self.ipc and self.ipc.get_pure_battle_config then
        self.draft = copy_draft(self.ipc:get_pure_battle_config())
    end
end

function pure_battle_ui:has_temp_soul(soul_id)
    for _, sid in ipairs(self.draft.temp_souls) do
        if sid == soul_id then
            return true
        end
    end
    return false
end

function pure_battle_ui:toggle_temp_soul(soul_id)
    for i, sid in ipairs(self.draft.temp_souls) do
        if sid == soul_id then
            table.remove(self.draft.temp_souls, i)
            return true
        end
    end
    if #self.draft.temp_souls >= 3 then
        return false -- enforce max 3 (vanilla SoulDropCount = 3)
    end
    self.draft.temp_souls[#self.draft.temp_souls + 1] = soul_id
    return true
end

function pure_battle_ui:cycle_hp_preset()
    local presets = (self.cfg and self.cfg.pure_battle and self.cfg.pure_battle.goddess_hp_presets) or HP_PRESETS
    local is_endless = (self.draft.goddess_hp_mode == "endless")
    local cur = is_endless and self.draft.endless_start_hp or self.draft.goddess_fixed_hp
    local next_hp = presets[1] or 108
    for i, val in ipairs(presets) do
        if val == cur then
            next_hp = presets[(i % #presets) + 1]
            break
        elseif val > cur then
            next_hp = val
            break
        end
    end
    if is_endless then
        self.draft.endless_start_hp = next_hp
        self.draft.endless_start_round = 0
    else
        self.draft.goddess_fixed_hp = next_hp
    end
end

--- Push the draft to the IPC client (the config the next match / rematch uses).
function pure_battle_ui:push_draft()
    if self.ipc and self.ipc.set_ui_settings then
        self.ipc:set_ui_settings({ pure_battle = copy_draft(self.draft) })
    end
end

function pure_battle_ui:on_button_clicked(btn_id)
    if btn_id == "toggle" then
        self:toggle_panel()
    elseif btn_id == "close" or btn_id == "back" then
        self:close_panel()
    elseif btn_id == "difficulty" then
        self.draft.difficulty = (self.draft.difficulty == "hard") and "normal" or "hard"
    elseif btn_id == "hp_mode" then
        self.draft.goddess_hp_mode = (self.draft.goddess_hp_mode == "endless") and "fixed" or "endless"
    elseif btn_id == "hp_value" then
        self:cycle_hp_preset()
    elseif btn_id == "virtue" then
        self.draft.virtue_souls_count = (self.draft.virtue_souls_count + 1) % 8
    elseif btn_id == "gold_silver" then
        self.draft.gold_silver_souls_count = (self.draft.gold_silver_souls_count + 1) % 3
    elseif btn_id == "clear_temp" then
        self.draft.temp_souls = {}
    elseif btn_id == "save" then
        -- Save draft without altering current Story match
        self:push_draft()
        local ui = get_ui()
        if ui and type(ui.show_system_toast) == "function" then
            ui:show_system_toast("纯对战配置已保存（下次进入纯对战生效）", "info")
        end
        self:close_panel({ no_return = true })
        self:log("Saved Pure Battle config draft from UI.")
    elseif btn_id == "apply" then
        -- Batch D save protection: ONLY apply & rematch while actually in Pure Battle mode;
        -- outside Pure Battle (Story mode), save draft only so Story progress can never be overwritten.
        self:push_draft()
        local in_pure = self.ipc and type(self.ipc.is_pure_battle_mode) == "function" and self.ipc:is_pure_battle_mode() == true
        if in_pure then
            if self.executor and self.executor.apply_pure_battle_config_now then
                local ok_a, err_a = pcall(function() return self.executor:apply_pure_battle_config_now() end)
                if not ok_a then
                    self:log("apply_pure_battle_config_now error: " .. tostring(err_a))
                end
            end
            self:close_panel({ no_return = true })
            self:log("Applied Pure Battle config from UI.")
        else
            local ui = get_ui()
            if ui and type(ui.show_system_toast) == "function" then
                ui:show_system_toast("纯对战配置已保存（下次进入纯对战生效）", "info")
            end
            self:close_panel({ no_return = true })
            self:log("Saved Pure Battle config draft (blocked rematch outside Pure Battle mode).")
        end
    elseif btn_id == "start" then
        -- Title: apply config first, then launch Pure Battle (input restored before the level travel)
        self:push_draft()
        self:close_panel({ no_return = true })
        local ui = get_ui()
        if ui and type(ui.launch_pure_battle_from_title) == "function" then
            local ok_l, launched = pcall(function() return ui:launch_pure_battle_from_title() end)
            if not ok_l then
                self:log("launch_pure_battle_from_title error: " .. tostring(launched))
            end
        else
            self:log("Cannot launch Pure Battle: ui_immersion instance unavailable")
        end
    elseif type(btn_id) == "string" and btn_id:sub(1, 5) == "temp:" then
        self:toggle_temp_soul(btn_id:sub(6))
    end
    self:refresh_labels()
end

function pure_battle_ui:refresh_labels()
    local ui = get_ui()
    if ui ~= nil then
        local valid_page = ui.page ~= nil and is_valid(ui.page.host)
        self.shell = valid_page and ui.page or nil
        self.primary_entry = valid_page and ui.page.primary_entry or nil
        if ui.page_open and valid_page and type(ui.refresh_ai_settings_page) == "function" then
            ui:refresh_ai_settings_page()
        end
    else
        self.shell = nil
        self.primary_entry = nil
    end
end

--- The primary bottom button id for the current mode ("start" | "apply").
function pure_battle_ui:primary_action_id()
    local ui = get_ui()
    if ui ~= nil and type(ui.resolve_primary_button) == "function" then
        local act = ui:resolve_primary_button()
        if act ~= nil then
            return act
        end
    end
    return (PRIMARY[self.mode] or PRIMARY.in_match).id
end

--- Unified page polling & Esc handling are driven by ui_immersion:tick_ai_settings_page.
function pure_battle_ui:tick_game_thread()
    local ui = get_ui()
    if ui ~= nil then
        local valid_page = ui.page ~= nil and is_valid(ui.page.host)
        self.panel_open = (ui.page_open == true and ui.page_tab == "pure_battle" and valid_page)
        self.shell = valid_page and ui.page or nil
        self.primary_entry = valid_page and ui.page.primary_entry or nil
    else
        self.shell = nil
        self.primary_entry = nil
    end
end

--- Pure: the user-visible value strings for the current draft (exposed for offline tests).
function pure_battle_ui:describe_draft()
    local d = self.draft
    local is_hard = (d.difficulty == "hard")
    local mult = is_hard and 1.5 or 1.0
    local is_endless = (d.goddess_hp_mode == "endless")
    local base_hp = is_endless and d.endless_start_hp or d.goddess_fixed_hp
    local eff_hp = math.floor((base_hp * mult) + 0.5)
    local drunkard_bonus = self:has_temp_soul("SOULS_COMMON_DRUNKARD01") and 6 or 0
    local base = self.cfg.pure_battle.level20
    local player_hp = math.min(99, base.alcohol_max + d.virtue_souls_count * 5 + drunkard_bonus)
    local hand_lim = base.hand_limit + d.gold_silver_souls_count
    return {
        difficulty = is_hard and "加浓 · 1.5 倍" or "普通 · 1.0 倍",
        hp_mode = is_endless and "无尽" or "固定",
        hp_label = is_endless and "起始酒量" or "女神酒量",
        hp_value = string.format("%d · 实际 %d", base_hp, eff_hp),
        virtue = string.format("%d / 7 · 我方 %d", d.virtue_souls_count, player_hp),
        gold_silver = string.format("%d / 2 · 上限 %d 张", d.gold_silver_souls_count, hand_lim),
        temp_header = string.format("临时祝福  %d / 3", #d.temp_souls),
        is_hard = is_hard,
        is_endless = is_endless,
    }
end

pure_battle_ui.TEMP_SOUL_DEFS = TEMP_SOUL_DEFS
pure_battle_ui.HP_PRESETS = HP_PRESETS

return pure_battle_ui
