-- TipsyGoddessMCP File-Based IPC Transport (docs/protocol.md v1.0)
-- 100% Pure Standard Lua 5.4: zero C++, zero lfs, zero io.popen/os.execute, zero directory listing.
-- Implements atomic temp-file + os.rename state emission, ordered per-seat command draining,
-- control.json heartbeat lease tracking, omniscient debug propagation, and human chat / ACK queues.

local json = require("json")

local ipc = {}
ipc.__index = ipc

local SEATS = { "player", "goddess" }

local VALID_COMMON_TEMP_SOULS = {
    SOULS_COMMON_BLESSED01 = true,
    SOULS_COMMON_DRUNKARD01 = true,
    SOULS_COMMON_MISER01 = true,
    SOULS_COMMON_REJECTION01 = true,
    SOULS_COMMON_PRIDE05 = true,
    SOULS_COMMON_SLOTH05 = true,
    SOULS_COMMON_LUST05 = true,
    SOULS_COMMON_WRATH05 = true,
    SOULS_COMMON_GREED05 = true,
    SOULS_COMMON_ENVY05 = true,
    SOULS_COMMON_GLUTTONY05 = true,
}

local function clamp_int(val, lo, hi, fallback)
    local n = tonumber(val)
    if n == nil then
        return fallback
    end
    n = math.floor(n)
    if n < lo then return lo end
    if n > hi then return hi end
    return n
end

local function sanitize_pure_battle_config(raw, base)
    local b = base or {}
    local r = (type(raw) == "table") and raw or {}

    local diff = r.difficulty
    if diff ~= "normal" and diff ~= "hard" then
        diff = (b.difficulty == "hard") and "hard" or "normal"
    end

    local hp_mode = r.goddess_hp_mode
    if hp_mode ~= "fixed" and hp_mode ~= "endless" then
        hp_mode = (b.goddess_hp_mode == "endless") and "endless" or "fixed"
    end

    local fixed_hp = clamp_int(
        r.goddess_fixed_hp ~= nil and r.goddess_fixed_hp or r.target_goddess_max_alcohol,
        6, 999,
        clamp_int(b.goddess_fixed_hp, 6, 999, 108)
    )
    local endless_hp = clamp_int(
        r.endless_start_hp,
        6, 999,
        clamp_int(b.endless_start_hp, 6, 999, 108)
    )
    local endless_round = clamp_int(
        r.endless_start_round,
        0, 99,
        clamp_int(b.endless_start_round, 0, 99, 0)
    )
    local virtue_cnt = clamp_int(
        r.virtue_souls_count,
        0, 7,
        clamp_int(b.virtue_souls_count, 0, 7, 0)
    )
    local gs_cnt = clamp_int(
        r.gold_silver_souls_count,
        0, 2,
        clamp_int(b.gold_silver_souls_count, 0, 2, 0)
    )
    local coins = clamp_int(
        r.starting_coins ~= nil and r.starting_coins or r.round_starting_coins,
        0, 999,
        clamp_int(b.starting_coins, 0, 999, 300)
    )
    local reset_hand
    if type(r.reset_hand_on_rematch) == "boolean" then
        reset_hand = r.reset_hand_on_rematch
    elseif type(b.reset_hand_on_rematch) == "boolean" then
        reset_hand = b.reset_hand_on_rematch
    else
        reset_hand = true
    end

    local src_temp = (type(r.temp_souls) == "table") and r.temp_souls or b.temp_souls
    local clean_temp = {}
    local seen = {}
    if type(src_temp) == "table" then
        for _, raw_id in ipairs(src_temp) do
            local sid = tostring(raw_id or "")
            if VALID_COMMON_TEMP_SOULS[sid] and not seen[sid] then
                seen[sid] = true
                clean_temp[#clean_temp + 1] = sid
                if #clean_temp >= 3 then
                    break
                end
            end
        end
    end

    return {
        difficulty = diff,
        goddess_hp_mode = hp_mode,
        goddess_fixed_hp = fixed_hp,
        endless_start_hp = endless_hp,
        endless_start_round = endless_round,
        virtue_souls_count = virtue_cnt,
        gold_silver_souls_count = gs_cnt,
        temp_souls = clean_temp,
        starting_coins = coins,
        reset_hand_on_rematch = reset_hand,
    }
end

local function pure_battle_config_equal(a, b)
    if type(a) ~= "table" or type(b) ~= "table" then
        return false
    end
    if a.difficulty ~= b.difficulty
        or a.goddess_hp_mode ~= b.goddess_hp_mode
        or a.goddess_fixed_hp ~= b.goddess_fixed_hp
        or a.endless_start_hp ~= b.endless_start_hp
        or a.endless_start_round ~= b.endless_start_round
        or a.virtue_souls_count ~= b.virtue_souls_count
        or a.gold_silver_souls_count ~= b.gold_silver_souls_count
        or a.starting_coins ~= b.starting_coins
        or a.reset_hand_on_rematch ~= b.reset_hand_on_rematch then
        return false
    end
    local ta = a.temp_souls or {}
    local tb = b.temp_souls or {}
    if #ta ~= #tb then
        return false
    end
    for i = 1, #ta do
        if ta[i] ~= tb[i] then
            return false
        end
    end
    return true
end

local function generate_bridge_session_id()
    -- Seed PRNG from time + clock entropy so restarts never collide
    local t = os.time()
    local c = math.floor((os.clock() * 100000) % 100000)
    math.randomseed(t + c)
    local rand16 = math.random(0, 65535)
    return string.format("%d_%04x", t, rand16)
end

local function read_json_file_if_exists(path)
    local f = io.open(path, "rb")
    if not f then
        return nil, "not_found"
    end
    local raw = f:read("*a")
    f:close()
    if not raw or raw == "" then
        return nil, "empty"
    end
    local ok, parsed = pcall(json.decode, raw)
    if not ok then
        return nil, "parse_error: " .. tostring(parsed)
    end
    return parsed, nil
end

local function write_atomic_json(dir, filename_stem, payload)
    local tmp_path = string.format("%s/%s.tmp", dir, filename_stem)
    local dst_path = string.format("%s/%s.json", dir, filename_stem)

    local encoded_ok, encoded = pcall(json.encode, payload)
    if not encoded_ok then
        return false, "json_encode_error: " .. tostring(encoded)
    end

    local f, open_err = io.open(tmp_path, "wb")
    if not f then
        return false, "open_tmp_failed: " .. tostring(open_err)
    end

    local write_ok, write_err = f:write(encoded)
    if write_ok then
        f:flush()
    end
    f:close()

    if not write_ok then
        pcall(os.remove, tmp_path)
        return false, "write_tmp_failed: " .. tostring(write_err)
    end

    local ren_ok, ren_err = os.rename(tmp_path, dst_path)
    if not ren_ok then
        pcall(os.remove, tmp_path)
        return false, "rename_failed: " .. tostring(ren_err)
    end

    return true, dst_path
end

function ipc.new(cfg, callbacks)
    local self = setmetatable({}, ipc)
    self.cfg = cfg
    self.ipc_dir = cfg.ipc.dir
    self.protocol_version = cfg.protocol_version or "1.0"
    self.callbacks = callbacks or {}

    self.bridge_session_id = generate_bridge_session_id()
    self.state_seq = 0
    self.server_session_id = nil
    self.next_cmd_seq = { player = 1, goddess = 1 }
    self.supported_protocol_versions = (cfg.supported_protocol_versions)
        or { ["1.0"] = true, ["1.1"] = true, ["1.2"] = true }

    -- Propagated from control.json -> debug.omniscient, pure_battle_mode, fast_forward, Hell Mode, public_history, voice
    self.omniscient = false
    self.control_pure_battle_mode = (cfg.pure_battle and cfg.pure_battle.enabled_by_default == true) or false
    self.pure_battle_override = nil -- nil = follow control.json; true/false = Title menu / UI override
    self.control_fast_forward = (cfg.pure_battle and cfg.pure_battle.fast_forward_default == true) or false
    self.fast_forward_override = nil -- nil = follow control.json; true/false = UI / F6 override (defaults FALSE!)
    self.pure_battle_config = sanitize_pure_battle_config(cfg.pure_battle, nil)
    self.goddess_can_peek = (cfg.goddess and cfg.goddess.can_peek_default == true) or false
    self.shuffle_window_hold_seconds = (cfg.goddess and tonumber(cfg.goddess.shuffle_window_hold_seconds_default)) or 0.0
    self.public_history = (cfg.info == nil or cfg.info.public_history_default ~= false)
    self.voice_enabled = (cfg.voice == nil or cfg.voice.enabled_by_default ~= false)

    -- Bidirectional in-game UI settings sync (docs/protocol.md §5.4 anti-bounce-back)
    self.ui_settings_seq = 0
    self.control_updated_at = 0
    self.last_control_updated_ms = 0
    self.last_control_fresh_clock = 0

    -- Seat lease state tracked from control.json + local monotonic os.clock()
    self.seat_leases = {
        player = {
            claimed = false,
            client_id = nil,
            heartbeat_at = 0,
            ttl_seconds = cfg.ipc.default_lease_ttl_s or 10.0,
            latest_cmd_seq = 0,
            last_heartbeat_clock = 0,
            effective_mcp = false,
        },
        goddess = {
            claimed = false,
            client_id = nil,
            heartbeat_at = 0,
            ttl_seconds = cfg.ipc.default_lease_ttl_s or 10.0,
            latest_cmd_seq = 0,
            last_heartbeat_clock = 0,
            effective_mcp = false,
        },
    }

    -- Takeover pause controls driven by in-game hotkeys / UI settings
    -- "由 AI 替我出手" defaults OFF (paused=true) on every fresh game launch unless explicitly enabled.
    self.paused = false
    self.hotkey_label = (cfg.hotkeys and cfg.hotkeys.toggle_all_pause) or "F8"
    local player_ai_default = (cfg.takeover and cfg.takeover.player_ai_default == true) or false
    local goddess_ai_default = (cfg.takeover == nil or cfg.takeover.goddess_ai_default ~= false)
    self.paused_seats = {
        player = not player_ai_default,
        goddess = not goddess_ai_default,
    }

    -- Monotonic delta queues flushed into the next emitted state snapshot
    self.event_counter = 0
    self.chat_counter = 0
    self.pending_events = {}
    self.pending_human_chats = {}
    self.pending_acks = {}

    -- Change-detection & keepalive bookkeeping
    self.dirty = true
    self.last_state_fingerprint = nil
    self.last_emit_clock = 0
    self.last_io_error = nil

    return self
end

function ipc:log(msg)
    local prefix = (self.cfg.logging and self.cfg.logging.prefix) or "[TipsyGoddessMCP]"
    print(string.format("%s [IPC] %s\n", prefix, tostring(msg)))
end

function ipc:is_seat_paused(seat)
    return self.paused or (self.paused_seats[seat] == true)
end

function ipc:is_seat_mcp_active(seat)
    local lease = self.seat_leases[seat]
    return lease ~= nil and lease.effective_mcp == true
end

function ipc:compute_seat_effective_mcp(seat, now_time, now_clock)
    local lease = self.seat_leases[seat]
    if not lease or not lease.claimed then
        return false
    end
    if self:is_seat_paused(seat) then
        return false
    end
    local ttl = tonumber(lease.ttl_seconds) or (self.cfg.ipc.default_lease_ttl_s or 10.0)
    if ttl <= 0 then
        return false
    end

    -- Check local monotonic liveness since we last saw a fresh heartbeat_at
    if lease.last_heartbeat_clock <= 0 then
        return false
    end
    if (now_clock - lease.last_heartbeat_clock) > ttl then
        return false
    end

    -- Also check wall-clock TTL with small grace window for os.time() 1s integer precision
    local grace = self.cfg.ipc.wall_clock_grace_s or 2.0
    if lease.heartbeat_at and lease.heartbeat_at > 0 then
        if (now_time - lease.heartbeat_at) > (ttl + grace) then
            return false
        end
    end

    return true
end

function ipc:reconcile_seat_leases(reason)
    local now_time = os.time()
    local now_clock = os.clock()
    local any_changed = false

    for _, seat in ipairs(SEATS) do
        local lease = self.seat_leases[seat]
        local was_active = lease.effective_mcp
        local is_active = self:compute_seat_effective_mcp(seat, now_time, now_clock)
        if was_active ~= is_active then
            lease.effective_mcp = is_active
            any_changed = true
            self.dirty = true
            self:log(string.format(
                "Seat '%s' MCP takeover transition: %s -> %s (%s)",
                seat,
                tostring(was_active),
                tostring(is_active),
                tostring(reason or "lease_update")
            ))
            if self.callbacks.on_seat_lease_changed then
                local ok, err = pcall(self.callbacks.on_seat_lease_changed, seat, is_active, reason or "lease_update")
                if not ok then
                    self:log("on_seat_lease_changed callback error: " .. tostring(err))
                end
            end
        end
    end

    return any_changed
end

--- Poll control.json (best-effort; silently tolerates transient Windows sharing locks).
function ipc:poll_control()
    local ctrl_path = self.ipc_dir .. "/control.json"
    local ctrl, err = read_json_file_if_exists(ctrl_path)
    if not ctrl then
        -- File missing or transient sharing violation: keep cached control state
        return false, err
    end

    if type(ctrl) ~= "table"
        or (ctrl.protocol_version ~= self.protocol_version
            and not (self.supported_protocol_versions and self.supported_protocol_versions[ctrl.protocol_version])) then
        return false, "version_mismatch"
    end

    local now_clock = os.clock()
    local now_time = os.time()

    -- Track control.json liveness (MCP server rewrites control.json every 2.0s)
    local new_updated_at = tonumber(ctrl.updated_at) or 0
    local alive_ttl = (self.cfg.server and self.cfg.server.alive_ttl_s) or 6.0
    if new_updated_at > 0 and (new_updated_at ~= self.control_updated_at or self.last_control_fresh_clock <= 0) then
        self.control_updated_at = new_updated_at
        self.last_control_updated_ms = new_updated_at
        if (now_time - new_updated_at) <= (alive_ttl + 2.0) then
            self.last_control_fresh_clock = now_clock
        end
    end

    -- Detect MCP server restart via server_session_id change
    if type(ctrl.server_session_id) == "string"
        and ctrl.server_session_id ~= ""
        and ctrl.server_session_id ~= self.server_session_id then
        self:log(string.format(
            "Detected MCP server session '%s' (prev=%s); resetting command sequences to 1",
            ctrl.server_session_id,
            tostring(self.server_session_id)
        ))
        self.server_session_id = ctrl.server_session_id
        self.next_cmd_seq = { player = 1, goddess = 1 }
        self.dirty = true
    end

    -- Propagate debug.omniscient
    local new_omniscient = (type(ctrl.debug) == "table" and ctrl.debug.omniscient == true) or false
    if new_omniscient ~= self.omniscient then
        self.omniscient = new_omniscient
        self.dirty = true
        self:log("debug.omniscient set to " .. tostring(self.omniscient))
    end

    -- Each game starts its counter at zero. A previous game's control.json may already
    -- have a higher ACK, but it cannot acknowledge clicks in this game.
    local settings_acked = ctrl.ui_settings_bridge_id == self.bridge_session_id
        and (tonumber(ctrl.ui_settings_ack_seq) or 0) >= self.ui_settings_seq
    if self.ui_settings_seq == 0 or settings_acked then
        if type(ctrl.pure_battle_mode) == "boolean" and ctrl.pure_battle_mode ~= self.control_pure_battle_mode then
            self.control_pure_battle_mode = ctrl.pure_battle_mode
            self.pure_battle_override = nil
            self.dirty = true
            self:log("pure_battle_mode synced from control.json -> " .. tostring(self.control_pure_battle_mode))
        end
        if type(ctrl.fast_forward) == "boolean" and ctrl.fast_forward ~= self.control_fast_forward then
            self.control_fast_forward = ctrl.fast_forward
            self.fast_forward_override = nil
            self.dirty = true
            self:log("fast_forward synced from control.json -> " .. tostring(self.control_fast_forward))
        end
        if type(ctrl.goddess_can_peek) == "boolean" and ctrl.goddess_can_peek ~= self.goddess_can_peek then
            self.goddess_can_peek = ctrl.goddess_can_peek
            self.dirty = true
            self:log("goddess_can_peek synced from control.json -> " .. tostring(self.goddess_can_peek))
        end
        if type(ctrl.pure_battle) == "table" then
            local incoming_pb = sanitize_pure_battle_config(ctrl.pure_battle, self.pure_battle_config)
            if not pure_battle_config_equal(incoming_pb, self.pure_battle_config) then
                self.pure_battle_config = incoming_pb
                self.dirty = true
                self:log(string.format(
                    "pure_battle config synced from control.json (diff=%s, mode=%s, fixed_hp=%d, virtue=%d, gs=%d, temp=%d)",
                    incoming_pb.difficulty,
                    incoming_pb.goddess_hp_mode,
                    incoming_pb.goddess_fixed_hp,
                    incoming_pb.virtue_souls_count,
                    incoming_pb.gold_silver_souls_count,
                    #incoming_pb.temp_souls
                ))
                if self.callbacks.on_pure_battle_config_changed then
                    pcall(self.callbacks.on_pure_battle_config_changed, incoming_pb)
                end
            end
        end
    end
    if type(ctrl.shuffle_window_hold_seconds) == "number" then
        local hold_val = math.max(0.0, ctrl.shuffle_window_hold_seconds)
        if math.abs(hold_val - self.shuffle_window_hold_seconds) > 0.001 then
            self.shuffle_window_hold_seconds = hold_val
            self.dirty = true
            self:log("shuffle_window_hold_seconds synced from control.json -> " .. tostring(self.shuffle_window_hold_seconds))
        end
    end
    if type(ctrl.public_history) == "boolean" and ctrl.public_history ~= self.public_history then
        self.public_history = ctrl.public_history
        self.dirty = true
        self:log("public_history synced from control.json -> " .. tostring(self.public_history))
    end
    if type(ctrl.voice_enabled) == "boolean" and ctrl.voice_enabled ~= self.voice_enabled then
        self.voice_enabled = ctrl.voice_enabled
        self.dirty = true
        self:log("voice_enabled synced from control.json -> " .. tostring(self.voice_enabled))
    end

    -- Update seat lease metadata
    if type(ctrl.seats) == "table" then
        for _, seat in ipairs(SEATS) do
            local incoming = ctrl.seats[seat]
            if type(incoming) == "table" then
                local lease = self.seat_leases[seat]
                local prev_hb = lease.heartbeat_at
                local new_hb = tonumber(incoming.heartbeat_at) or 0
                local new_ttl = tonumber(incoming.ttl_seconds) or (self.cfg.ipc.default_lease_ttl_s or 10.0)
                local grace = self.cfg.ipc.wall_clock_grace_s or 2.0

                lease.claimed = (incoming.claimed == true)
                lease.client_id = incoming.client_id
                lease.ttl_seconds = new_ttl
                lease.latest_cmd_seq = tonumber(incoming.latest_cmd_seq) or lease.latest_cmd_seq

                -- Refresh local monotonic timestamp only when heartbeat_at advances (or first fresh sight)
                if new_hb > 0 and new_hb ~= prev_hb then
                    lease.heartbeat_at = new_hb
                    if (now_time - new_hb) <= (new_ttl + grace) then
                        lease.last_heartbeat_clock = now_clock
                    else
                        -- Stale control.json left on disk from an earlier dead server run
                        lease.last_heartbeat_clock = 0
                    end
                elseif new_hb == 0 then
                    lease.heartbeat_at = 0
                    lease.last_heartbeat_clock = 0
                end
            end
        end
    end

    self:reconcile_seat_leases("control_poll")
    return true, nil
end

--- Enforce lease expiry watchdog if MCP server crashes or goes silent.
function ipc:enforce_lease_timeouts()
    return self:reconcile_seat_leases("lease_timeout")
end

--- Drain ordered cmd_<server_session>_<seat>_<seq:08d>.json files without directory listing.
function ipc:drain_commands(handler)
    if not self.server_session_id or self.server_session_id == "" then
        return 0
    end

    local max_per_tick = (self.cfg.ipc and self.cfg.ipc.max_commands_per_tick) or 16
    local processed = 0

    for _, seat in ipairs(SEATS) do
        local seat_count = 0
        while seat_count < max_per_tick do
            local seq = self.next_cmd_seq[seat]
            local cmd_path = string.format(
                "%s/cmd_%s_%s_%08d.json",
                self.ipc_dir,
                self.server_session_id,
                seat,
                seq
            )
            local cmd, err = read_json_file_if_exists(cmd_path)
            if not cmd then
                if err and err:sub(1, 11) == "parse_error" then
                    -- Corrupted command file; skip & ack error so queue never stalls
                    pcall(os.remove, cmd_path)
                    self.next_cmd_seq[seat] = seq + 1
                    self:push_ack(
                        string.format("cmd_%s_%s_%d", self.server_session_id, seat, seq),
                        seat,
                        seq,
                        "error",
                        "INVALID_JSON",
                        err
                    )
                end
                break
            end

            -- Best-effort cleanup and advance sequence BEFORE handling (at-most-once guarantee)
            pcall(os.remove, cmd_path)
            self.next_cmd_seq[seat] = seq + 1
            seat_count = seat_count + 1
            processed = processed + 1

            if handler then
                local ok, handle_err = pcall(handler, seat, cmd)
                if not ok then
                    self:log("Command handler threw error: " .. tostring(handle_err))
                    self:push_ack(
                        cmd.cmd_id or string.format("cmd_%s_%s_%d", self.server_session_id, seat, seq),
                        seat,
                        tonumber(cmd.seq) or seq,
                        "error",
                        "INTERNAL_ERROR",
                        tostring(handle_err)
                    )
                end
            end
        end
    end

    return processed
end

-- ============================================================================
-- Takeover Pause Controls (Hotkeys)
-- ============================================================================

function ipc:is_pure_battle_mode()
    if self.pure_battle_override ~= nil then
        return self.pure_battle_override == true
    end
    return self.control_pure_battle_mode == true
end

function ipc:is_fast_forward()
    if self.fast_forward_override ~= nil then
        return self.fast_forward_override == true
    end
    return self.control_fast_forward == true
end

function ipc:get_pure_battle_config()
    return sanitize_pure_battle_config(self.pure_battle_config, nil)
end

function ipc:has_any_active_seat()
    return self:is_seat_connected("player")
        or self:is_seat_connected("goddess")
        or self:is_seat_mcp_active("player")
        or self:is_seat_mcp_active("goddess")
end

function ipc:is_goddess_can_peek()
    return self.goddess_can_peek == true
end

function ipc:get_shuffle_window_hold_seconds()
    return tonumber(self.shuffle_window_hold_seconds) or 0.0
end

function ipc:is_public_history_enabled()
    return self.public_history ~= false
end

function ipc:is_voice_enabled()
    return self.voice_enabled ~= false
end

function ipc:is_server_alive()
    if self.last_control_fresh_clock <= 0 then
        return false
    end
    local ttl = (self.cfg.server and self.cfg.server.alive_ttl_s) or 6.0
    return (os.clock() - self.last_control_fresh_clock) <= ttl
end

function ipc:is_seat_connected(seat)
    local lease = self.seat_leases[seat]
    if not lease or not lease.claimed or lease.last_heartbeat_clock <= 0 then
        return false
    end
    local ttl = tonumber(lease.ttl_seconds) or (self.cfg.ipc.default_lease_ttl_s or 10.0)
    return (os.clock() - lease.last_heartbeat_clock) <= ttl
end

function ipc:set_ui_settings(opts)
    opts = opts or {}
    if type(opts.goddess_can_peek) == "boolean" then
        self.goddess_can_peek = opts.goddess_can_peek
    end
    if type(opts.pure_battle_mode) == "boolean" then
        self.control_pure_battle_mode = opts.pure_battle_mode
        self.pure_battle_override = opts.pure_battle_mode
    end
    if type(opts.fast_forward) == "boolean" then
        self.control_fast_forward = opts.fast_forward
        self.fast_forward_override = opts.fast_forward
    end
    if type(opts.pure_battle) == "table" then
        self.pure_battle_config = sanitize_pure_battle_config(opts.pure_battle, self.pure_battle_config)
    end
    self.ui_settings_seq = self.ui_settings_seq + 1
    self.dirty = true
    self:log(string.format(
        "UI settings updated (seq=%d, goddess_can_peek=%s, pure_battle_mode=%s, fast_forward=%s)",
        self.ui_settings_seq,
        tostring(self.goddess_can_peek),
        tostring(self:is_pure_battle_mode()),
        tostring(self:is_fast_forward())
    ))
    return self.ui_settings_seq
end

function ipc:get_goddess_mode()
    -- Global F8 temporarily suspends both seats without changing the selected mode.
    if self.paused_seats.goddess then
        return "off"
    end
    return self.goddess_can_peek and "hell" or "fair"
end

function ipc:set_goddess_mode(mode)
    local clear_pb = (mode == "off" and self:is_pure_battle_mode())
    if self:get_goddess_mode() == mode and not clear_pb then return mode end
    self.paused_seats.goddess = mode == "off"
    local opts = { goddess_can_peek = mode == "hell" }
    if mode == "off" then
        opts.pure_battle_mode = false
    end
    self:set_ui_settings(opts)
    self:reconcile_seat_leases("ui_cycle_goddess_mode_" .. mode)
    return mode
end

function ipc:cycle_goddess_mode()
    local next_mode = { off = "fair", fair = "hell", hell = "off" }
    return self:set_goddess_mode(next_mode[self:get_goddess_mode()])
end

function ipc:toggle_pure_battle_mode()
    local next_val = not self:is_pure_battle_mode()
    self:set_ui_settings({ pure_battle_mode = next_val })
    self:log("pure_battle_mode toggled -> " .. tostring(next_val))
    return next_val
end

function ipc:toggle_fast_forward()
    local next_val = not self:is_fast_forward()
    self:set_ui_settings({ fast_forward = next_val })
    self:log("fast_forward toggled -> " .. tostring(next_val))
    return next_val
end

function ipc:toggle_global_pause()
    self.paused = not self.paused
    self.dirty = true
    self:reconcile_seat_leases("hotkey_global_pause")
    return self.paused
end

function ipc:toggle_seat_pause(seat)
    if seat ~= "player" and seat ~= "goddess" then
        return false
    end
    self.paused_seats[seat] = not self.paused_seats[seat]
    self.dirty = true
    self:reconcile_seat_leases("hotkey_seat_pause_" .. seat)
    return self.paused_seats[seat]
end

function ipc:get_takeover_control()
    local paused_list = json.empty_array()
    for _, seat in ipairs(SEATS) do
        if self.paused_seats[seat] then
            paused_list[#paused_list + 1] = seat
        end
    end

    local player_state = self.seat_leases.player.effective_mcp and "mcp" or "human"
    local goddess_state = self.seat_leases.goddess.effective_mcp and "mcp" or "native_ai"

    return json.object({
        paused = self.paused,
        hotkey = self.hotkey_label,
        paused_seats = paused_list,
        seat_states = json.object({
            player = player_state,
            goddess = goddess_state,
        }),
    })
end

-- ============================================================================
-- Outbound Event / Human Chat / Command ACK Queues
-- ============================================================================

function ipc:push_event(event_type, actor, summary, data, visibility)
    self.event_counter = self.event_counter + 1
    local vis = visibility or "public"
    if vis ~= "public" and vis ~= "player" and vis ~= "goddess" then
        vis = "public"
    end
    self.pending_events[#self.pending_events + 1] = json.object({
        event_id = self.event_counter,
        type = tostring(event_type or "info"),
        actor = actor ~= nil and tostring(actor) or json.null,
        summary = tostring(summary or ""),
        data = type(data) == "table" and json.object(data) or json.empty_object(),
        visibility = vis,
        timestamp = os.time(),
    })
    self.dirty = true
    return self.event_counter
end

function ipc:push_human_chat(text, target_seat)
    if type(text) ~= "string" then
        return nil
    end
    local trimmed = text:gsub("^%s+", ""):gsub("%s+$", "")
    if trimmed == "" then
        return nil
    end
    local target = target_seat or "all"
    if target ~= "all" and target ~= "player" and target ~= "goddess" then
        target = "all"
    end
    self.chat_counter = self.chat_counter + 1
    self.pending_human_chats[#self.pending_human_chats + 1] = json.object({
        chat_id = self.chat_counter,
        sender = "human",
        text = trimmed,
        target_seat = target,
        timestamp = os.time(),
    })
    self.dirty = true
    return self.chat_counter
end

--- Protocol v1.2: optional `data` (table) carries a structured result, e.g. `{cast = {...}}` for
--- play_hypnosis or `{deal = {...}}` for deal commands (Python CommandAck.data; omitted when nil).
function ipc:push_ack(cmd_id, seat, seq, status, error_code, message, data)
    local ack_status = (status == "ok") and "ok" or "error"
    local ack = {
        cmd_id = tostring(cmd_id or ""),
        seat = seat,
        seq = tonumber(seq) or 0,
        status = ack_status,
        error_code = (error_code ~= nil and error_code ~= "") and tostring(error_code) or json.null,
        message = tostring(message or ""),
    }
    if type(data) == "table" then
        ack.data = json.object(data)
    end
    self.pending_acks[#self.pending_acks + 1] = json.object(ack)
    self.dirty = true
end

function ipc:mark_dirty()
    self.dirty = true
end

function ipc:has_pending_outbound()
    return #self.pending_events > 0
        or #self.pending_human_chats > 0
        or #self.pending_acks > 0
end

--- Determine whether a new state snapshot should be emitted on this tick.
function ipc:should_emit(state_fingerprint)
    local now_clock = os.clock()
    local keepalive = (self.cfg.ipc and self.cfg.ipc.keepalive_interval_s) or 1.0
    if self.dirty or self:has_pending_outbound() then
        return true
    end
    if state_fingerprint ~= nil and state_fingerprint ~= self.last_state_fingerprint then
        return true
    end
    if self.state_seq == 0 or (now_clock - self.last_emit_clock) >= keepalive then
        return true
    end
    return false
end

--- Atomically emit state_<bridge_session>_<seq:08d>.json and clean up old files.
function ipc:emit_state(snapshot_body, state_fingerprint)
    local next_seq = self.state_seq + 1
    local sent_at = os.time() + ((os.clock() % 1.0) * 0.999)

    local events_out = json.empty_array()
    for i = 1, #self.pending_events do
        events_out[i] = self.pending_events[i]
    end

    local chats_out = json.empty_array()
    for i = 1, #self.pending_human_chats do
        chats_out[i] = self.pending_human_chats[i]
    end

    local acks_out = json.empty_array()
    for i = 1, #self.pending_acks do
        acks_out[i] = self.pending_acks[i]
    end

    local ui_settings_out = json.null
    if self.ui_settings_seq > 0 then
        local pb = self.pure_battle_config or sanitize_pure_battle_config(nil, nil)
        local temp_arr = json.empty_array()
        for i = 1, #(pb.temp_souls or {}) do
            temp_arr[i] = pb.temp_souls[i]
        end
        ui_settings_out = json.object({
            seq = self.ui_settings_seq,
            goddess_can_peek = self.goddess_can_peek == true,
            pure_battle_mode = self:is_pure_battle_mode(),
            fast_forward = self:is_fast_forward(),
            pure_battle = json.object({
                difficulty = pb.difficulty,
                goddess_hp_mode = pb.goddess_hp_mode,
                goddess_fixed_hp = pb.goddess_fixed_hp,
                endless_start_hp = pb.endless_start_hp,
                endless_start_round = pb.endless_start_round,
                virtue_souls_count = pb.virtue_souls_count,
                gold_silver_souls_count = pb.gold_silver_souls_count,
                temp_souls = temp_arr,
                starting_coins = pb.starting_coins,
                reset_hand_on_rematch = pb.reset_hand_on_rematch == true,
            }),
        })
    end

    local payload = json.object({
        protocol_version = self.protocol_version,
        bridge_session_id = self.bridge_session_id,
        seq = next_seq,
        sent_at = sent_at,
        game = snapshot_body.game,
        goddess_optional_window = (snapshot_body.goddess_optional_window ~= nil)
            and snapshot_body.goddess_optional_window
            or json.null,
        ui_settings = ui_settings_out,
        takeover_control = self:get_takeover_control(),
        table = snapshot_body.table,
        player = snapshot_body.player,
        goddess = snapshot_body.goddess,
        legal_actions = snapshot_body.legal_actions,
        -- Protocol v1.2: directive system block (contract §3); omitted by bridges without it
        directives = (snapshot_body.directives ~= nil) and snapshot_body.directives or nil,
        events = events_out,
        human_chat_events = chats_out,
        command_acks = acks_out,
    })

    local stem = string.format("state_%s_%08d", self.bridge_session_id, next_seq)
    local ok, result = write_atomic_json(self.ipc_dir, stem, payload)
    if not ok then
        if self.last_io_error ~= result then
            self.last_io_error = result
            self:log("State emit failed (" .. self.ipc_dir .. "): " .. tostring(result))
        end
        return false, result
    end

    self.last_io_error = nil
    self.state_seq = next_seq
    self.last_emit_clock = os.clock()
    self.dirty = false
    if state_fingerprint ~= nil then
        self.last_state_fingerprint = state_fingerprint
    end

    -- Clear flushed outbound queues only after atomic write succeeded
    self.pending_events = {}
    self.pending_human_chats = {}
    self.pending_acks = {}

    -- Rolling cleanup per docs/protocol.md Section 3.1
    local retain = (self.cfg.ipc and self.cfg.ipc.retain_state_files) or 30
    if next_seq > retain then
        local old_path = string.format(
            "%s/state_%s_%08d.json",
            self.ipc_dir,
            self.bridge_session_id,
            next_seq - retain
        )
        pcall(os.remove, old_path)
    end

    return true, result
end

return ipc
