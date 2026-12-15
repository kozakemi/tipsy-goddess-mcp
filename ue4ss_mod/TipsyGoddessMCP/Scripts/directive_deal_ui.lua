-- Bar-deal input and derived bill state. The immersion layer owns UMG widgets and
-- shared chat focus, while the executor validates and settles each intent.
local is_valid = require("state_reader").is_valid

return function(deps)
    local deal = {}
    local num, tbl, nn = deps.num, deps.tbl, deps.nn
    local trim, utf8_len, utf8_truncate_units = deps.trim, deps.utf8_len, deps.truncate
    local clamp, DIR_TEXT_MAX = deps.clamp, deps.text_max

    --- Deal copy must never mention 催眠 (even if an executor/directives message does).
    function deal.sanitize(s)
        local out = tostring(s or ""):gsub("催眠", "")
        return out
    end

    local DIR_DEAL_KIND_CN = { dialogue = "买她一句台词", dare = "逼她推一杯", no_peek = "这回合，不许偷看。" }

    local function bill_phase(view)
        return view.phase == "player_turn" or view.phase == "player_choose_drinks"
    end

    local function input_blocked(self)
        return self:is_hand_check_open() or self:is_any_page_open() or self:is_any_modal_open()
            or self:is_game_menu_open() or self:is_directive_movie_active()
            or self._dir_panel.open or self._dir_point ~= nil or self._dir_roll ~= nil
            or self.ipc:is_seat_mcp_active("player")
    end

    local function compose_is_current(self, view)
        local phase = self._deal.kind == "no_peek" and "player_choose_drinks" or "player_turn"
        return view and view.enabled and view.phase == phase and not view.native_discard_active
            and view.table_gen == self._deal.compose_table_gen and tbl(view.pending_deal) == nil
            and not self.ipc:is_seat_mcp_active("player")
    end

    function deal:dir_min_price()
        local deal = self:dir_cfg().deal
        return math.max(1, math.floor(num(type(deal) == "table" and deal.min_price or nil) or 10))
    end

    --- Clock of the directives instance (deal deadlines are in that clock); falls back to os.time().
    function deal:directives_clock()
        local ex = self.executor
        local d = (type(ex) == "table") and ex.directives or nil
        if type(d) == "table" and type(d.clock) == "function" then
            local ok, v = pcall(d.clock)
            if ok and tonumber(v) then
                return tonumber(v)
            end
        end
        return os.time()
    end

    --- Deal entry (B / 交易 button): { visible, enabled, kind, remaining, max_per_match, label }
    function deal:compute_deal_entry_state(view)
        if type(view) ~= "table" or view.enabled == false or view.goddess_is_mcp == false or view.mode == "native" then
            return { visible = false }
        end
        local deal_cfg = self:dir_cfg().deal
        if not deal_cfg or not deal_cfg.enabled then
            return { visible = false }
        end
        if view.deal_enabled == false or view.native_discard_active
            or (self.ipc and self.ipc:is_seat_mcp_active("player"))
            or tbl(view.pending_deal) ~= nil then
            return { visible = false }
        end
        local dare = tbl(view.dare)
        if dare ~= nil and dare.status == "awaiting_push" then
            return { visible = false }
        end
        local is_no_peek = (view.can_buy_no_peek == true) and (view.phase == "player_choose_drinks")
        local is_turn_deal = (view.phase == "player_turn")
        if not (is_no_peek or is_turn_deal) then
            return { visible = false }
        end
        local max_per_deal = math.max(1, math.floor(num(deal_cfg.max_offers_per_deal) or 1))
        local max_per_match = math.max(1, math.floor(num(deal_cfg.max_accepted_per_match) or 2))
        local offers_this_deal = math.max(0, math.floor(num(view.deals_this_deal) or 0))
        local accepted_this_match = math.max(0, math.floor(num(view.deals_accepted_this_match) or 0))
        if offers_this_deal >= max_per_deal or accepted_this_match >= max_per_match then
            return { visible = false }
        end
        local coins = num(view.player_coins)
        if coins == nil then
            coins = self:read_player_coins_optional()
        end
        if coins ~= nil and coins < self:dir_min_price() then
            return { visible = false }
        end
        local remaining = math.max(0, max_per_match - accepted_this_match)
        local key = self:dir_hotkey_name("deal")
        local title = is_no_peek and "买闭眼" or "吧台交易"
        local label = title .. string.format(" · 余%d", remaining) .. (key and (" · " .. key) or "")
        return {
            visible = true,
            enabled = true,
            kind = is_no_peek and "no_peek" or "table",
            remaining = remaining,
            max_per_match = max_per_match,
            label = label,
        }
    end

    function deal:deal_compose_text()
        return string.format("出价   %d  枚硬币", self._deal.price or self:dir_default_price())
    end

    function deal:dir_default_price()
        local p = num(self:ui_cfg("deal_default_price", 50)) or 50
        return math.max(self:dir_min_price(), math.floor(p))
    end

    -- The same bill follows the offer through the counter and the final receipt.
    function deal:compute_deal_strip(view)
        if not view or not view.enabled then return { visible = false } end
        local pd = tbl(view.pending_deal)
        local dare = view.dare
        local spectator = self.ipc:is_seat_mcp_active("player")
        if pd then
            local counter = pd.state == "awaiting_player"
            local price = string.format("%d 币", pd.price)
            if counter then price = price .. "   →   " .. tostring(pd.counter_price) .. " 币" end
            local line = nn(pd.text) or DIR_DEAL_KIND_CN[pd.kind]
            local remaining_s = math.max(0, pd.deadline_at - self:directives_clock())
            local seconds = math.ceil(remaining_s)
            return {
                visible = true, stage = counter and "counter" or "waiting", deal_id = pd.deal_id,
                table_gen = view.table_gen, remaining_s = remaining_s,
                title = counter and "梵的还价" or "吧台酒账", text = utf8_truncate_units(line, 28, "…"),
                price = price, clock = string.format("%d 秒", seconds),
                controls = counter and seconds > 0 and not spectator and bill_phase(view) and not view.native_discard_active,
                status = counter and "等你点头" or "等她开口",
            }
        end
        if dare and dare.status == "awaiting_push" then
            return { visible = true, stage = "awaiting_push", title = "赌约成立",
                text = "钱我收了。让我挑一杯……", price = "", status = "等待推杯" }
        end
        if self._deal.stage == "compose" then
            return { visible = true, stage = "compose", title = "吧台酒账",
                text = self:deal_compose_text(), status = DIR_DEAL_KIND_CN[self._deal.kind] }
        end
        local receipt = self._deal.receipt
        if receipt and os.clock() < receipt.until_time and receipt.deal_index == view.deal_index
            and receipt.table_gen == view.table_gen then return receipt end
        return { visible = false }
    end

    --- Hotkey B / 交易 button: opens the compose line (台词 or 推杯 · 价格 · 文本).
    function deal:open_deal_bar()
        if self.chat_open or input_blocked(self) then return false end
        local view = self:get_directives_view(true)
        if not view or not view.enabled or view.native_discard_active then return false end
        if tbl(view.pending_deal) ~= nil then
            self:show_system_toast("上一笔还没谈完", "info")
            return false
        end
        if not self:compute_deal_entry_state(view).visible then
            local coins = num(view.player_coins)
            if coins == nil then
                coins = self:read_player_coins_optional()
            end
            local minp = self:dir_min_price()
            local msg = (coins ~= nil and coins < minp) and string.format("硬币不足（至少需要 %d 币）", minp)
                or view.phase == "player_choose_drinks" and not view.can_buy_no_peek and "本桌无需买她闭眼，出牌时可谈其他交易"
                or (view.phase ~= "player_turn" and not view.can_buy_no_peek) and "轮到你出牌时，才能和梵交易"
                or view.deal_enabled == false and "这局没有开启交易"
                or (view.deals_this_deal or 0) > 0 and "这桌已经开过价了"
                or "这局的交易次数已用完"
            self:show_system_toast(msg, "info")
            return false
        end
        self._deal.receipt = nil
        self._deal.stage = "compose"
        self._deal.compose_table_gen = view.table_gen
        if view.can_buy_no_peek then
            self._deal.kind = "no_peek"
        elseif not view.can_buy_dare or self._deal.kind ~= "dare" then
            self._deal.kind = "dialogue"
        end
        self._deal.price = self._deal.price or self:dir_default_price()
        self._dir_chat_submitted = false
        if not self:open_chat_input({ mode = "deal" }) then
            self._deal.stage, self._deal.compose_table_gen = nil, nil
            return false
        end
        -- Consume any concurrent mouse edge so B key and mouse click each trigger strictly once.
        self._dir_pc_prev = true
        self._dir_last_fire = os.clock()
        self:mask_deal_hand(true)
        self:greet_deal(view.deal_index)
        return true
    end

    function deal:greet_deal(deal_index)
        if self._deal.greeted_index == deal_index then return end
        self._deal.greeted_index = deal_index
        self:show_dialogue("goddess", "地狱里也是有钱能使鬼推磨呢。", nil, nil, "BATTLE_F-TRICK_TAX_010")
    end

    function deal:is_deal_composing()
        return self._deal.stage == "compose"
    end

    function deal:toggle_deal_kind()
        return self:set_deal_kind(self._deal.kind == "dare" and "dialogue" or "dare")
    end

    function deal:set_deal_kind(kind)
        local view = self:get_directives_view(false)
        if view and view.can_buy_no_peek then return "no_peek" end
        if kind == "dialogue" or (kind == "dare" and view and view.can_buy_dare) then
            self._deal.kind = kind
            self:refresh_chat_chrome()
            if self._dl ~= nil and self:is_deal_composing() and view ~= nil then
                self._dir_strip = self:compute_deal_strip(view)
                self:render_deal_bill(view, os.clock())
            end
        end
        return self._deal.kind
    end

    function deal:set_deal_price(price)
        local p = math.floor(tonumber(price) or 0)
        self._deal.price = clamp(p, self:dir_min_price(), 99999)
        if self._dl ~= nil and self:is_deal_composing() then
            local view = self:get_directives_view(false)
            if view ~= nil then
                self._dir_strip = self:compute_deal_strip(view)
                self:render_deal_bill(view, os.clock())
            end
        end
        return self._deal.price
    end

    function deal:adjust_deal_price(delta)
        return self:set_deal_price((self._deal.price or self:dir_default_price()) + (tonumber(delta) or 0))
    end

    --- "120 叫我主人" -> 120, "叫我主人"; no leading number -> nil, text.
    function deal:parse_deal_input(msg)
        local s = trim(msg)
        local digits, rest = s:match("^(%d+)(.*)$")
        if digits == nil then
            return nil, s
        end
        rest = trim(rest)
        if rest:sub(1, #"币") == "币" then
            rest = trim(rest:sub(#"币" + 1))
        end
        for _, sep in ipairs({ "，", "：", ",", ":" }) do
            if rest:sub(1, #sep) == sep then
                rest = trim(rest:sub(#sep + 1))
            end
        end
        return tonumber(digits), rest
    end

    function deal:submit_deal_compose(msg)
        if not self.chat_open or self.chat_mode ~= "deal" or not self:is_deal_composing() then return false end
        if not compose_is_current(self, self:get_directives_view(true)) or input_blocked(self) then
            self:close_chat_input()
            return false
        end
        local price, text = self:parse_deal_input(msg or "")
        local minp = self:dir_min_price()
        if price ~= nil then
            if price < minp then
                self:show_system_toast(string.format("出价至少 %d 币", minp), "warn")
                return false
            end
            self._deal.price = price
        end
        price = self._deal.price or self:dir_default_price()
        if price < minp then
            self:show_system_toast(string.format("出价至少 %d 币", minp), "warn")
            return false
        end
        local kind = self._deal.kind
        if kind == "dialogue" and text == "" then
            self:show_system_toast("写下你想听她说的话", "warn")
            return false
        end
        -- 台词与附带的挑衅文本共用 40 字上限（dialogue 是契约硬性要求；dare 文本一并校验避免整单被 P3 拒掉）
        if text ~= "" and utf8_len(text) > DIR_TEXT_MAX then
            self:show_system_toast(string.format("最多 %d 字", DIR_TEXT_MAX), "warn")
            return false
        end
        local res = self:call_executor("human_offer_deal", kind, price, (text ~= "") and text or nil)
        if res.ok == true then
            self._deal.stage = "waiting"
            self._dir_chat_submitted = true
            local target = self.chat_target
            self:close_chat_input()
            if text ~= "" and self:ui_cfg("echo_human_chat", true) ~= false then
                self:show_player_line(text, { source = "human", target = target })
            end
            self:log(string.format("Deal offered: kind=%s price=%d", kind, price))
            return true
        end
        if res.error_code ~= "UI_NOT_READY" then
            self:show_system_toast(deal.sanitize(res.message or "她现在不接这单"), "warn")
        else
            self:show_system_toast("吧台交易还没准备好", "info")
        end
        return false
    end

    function deal.counter_is_shown(self)
        local dl = self._dl
        if not self._deal.shown_counter or not dl or not is_valid(dl.host) or not is_valid(dl.canvas) then
            return false
        end
        local yes, no = dl.e.deal_yes, dl.e.deal_no
        return yes and no and yes.vis == 0 and no.vis == 0 and is_valid(yes.hit or yes.w) and is_valid(no.hit or no.w)
    end

    --- Answer the displayed counter after verifying that it still owns this table.
    function deal:respond_deal_counter(accept)
        if self.chat_open or self:is_chat_input_closing() or not deal.counter_is_shown(self)
            or input_blocked(self) then return false end
        local displayed = self._deal.shown_counter
        local current = self:compute_deal_strip(self:get_directives_view(true))
        if not current.controls or current.deal_id ~= displayed.deal_id or current.table_gen ~= displayed.table_gen then
            return false
        end
        self._dir_last_fire = os.clock()
        local res = self:call_executor("human_respond_deal_counter", accept == true, current.deal_id)
        if res.ok == true or res.deal_cancelled == true then self:defer_deal_counter_unlock() end
        if res.ok == true then
            self._deal.shown_counter = nil
            self:log("Deal counter answered: " .. tostring(accept == true))
            return true
        end
        if res.error_code ~= "UI_NOT_READY" then
            self:show_system_toast(deal.sanitize(res.message or "这笔交易已经结束了"), "warn")
        end
        return false
    end

    function deal.refresh(self, view)
        if self:is_deal_composing() and not compose_is_current(self, view) then
            self:close_chat_input()
        end
        self._dir_deal_entry = self:compute_deal_entry_state(view)
        self._dir_strip = self:compute_deal_strip(view)
        if view.phase == "match_over" then self._deal.greeted_index = nil end
        if self._dir_strip.stage == "waiting" and self.ipc:is_seat_mcp_active("player") then
            self:greet_deal(view.deal_index)
        end
        if self._deal.stage == "waiting" and not self._dir_strip.visible then
            self._deal.stage = nil
        end
    end

    function deal.click(self, id)
        if id == "deal_btn" then
            return self:open_deal_bar()
        elseif id == "deal_yes" or id == "deal_no" then
            -- Clicks collected before a new counter was painted belong to the previous view.
            if self._deal.counter_changed then return false end
            return self:respond_deal_counter(id == "deal_yes")
        elseif id == "deal_minus50" then
            self:adjust_deal_price(-50)
            return true
        elseif id == "deal_minus" then
            self:adjust_deal_price(-10)
            return true
        elseif id == "deal_plus" then
            self:adjust_deal_price(10)
            return true
        elseif id == "deal_plus50" then
            self:adjust_deal_price(50)
            return true
        elseif id == "deal_kind_dialogue" then
            self:set_deal_kind("dialogue")
            return true
        elseif id == "deal_kind_dare" then
            local view = self:get_directives_view(false)
            if view and view.can_buy_dare then
                self:set_deal_kind("dare")
            else
                local msg = (view and view.mode == "hell") and "当前无法逼推杯（本阶段次数已用完或杯面未定）"
                    or "当前模式仅支持买台词"
                self:show_system_toast(deal.sanitize(msg), "info")
            end
            return true
        elseif id == "deal_kind" then
            self:toggle_deal_kind()
            return true
        elseif id == "deal_cancel" then
            self:close_chat_input()
            return true
        end
    end

    return deal
end
