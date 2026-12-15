-- TipsyGoddessMCP RE-UE4SS Lua 5.4 Bridge Entrypoint
-- Game: PUKEY GODDESS SHOT TRICK (UE 5.8 / /Script/Bacchus)
-- Protocol: docs/protocol.md v1.0 (pure Lua, zero C++, zero directory listing)
--
-- Threading Model:
--   LoopInGameThreadWithDelay drives the tick. Older builds use LoopAsync + ExecuteInGameThread.
--   ALL UObject reads, UFunction invocations, and UMG mutations happen strictly inside
--   ExecuteInGameThread (or game-thread hook callbacks) wrapped in pcall + :IsValid().

-- Ensure sibling Scripts/*.lua modules are always resolvable via require()
local script_dir
do
    local src = debug.getinfo(1, "S").source
    if type(src) == "string" and src:sub(1, 1) == "@" then
        local dir = src:sub(2):gsub("\\", "/"):match("^(.*)/[^/]+$")
        if dir and dir ~= "" then
            script_dir = dir
            local entry = dir .. "/?.lua"
            if not package.path:find(entry, 1, true) then
                package.path = entry .. ";" .. package.path
            end
        end
    end
end

local config          = require("config")
local ipc_mod         = require("ipc")
local server_launcher = require("server_launcher")
local state_reader    = require("state_reader")
local ui_immersion    = require("ui_immersion")
local action_executor = require("action_executor")
local pure_battle_ui  = require("pure_battle_ui")
local hotkeys_mod     = require("hotkeys")

local function log(msg)
    local prefix = (config.logging and config.logging.prefix) or "[TipsyGoddessMCP]"
    print(string.format("%s %s\n", prefix, tostring(msg)))
end

-- Instantiate modular bridge components
local reader = state_reader.new(config)
local executor = nil
local ui = nil

local ipc_client = ipc_mod.new(config, {
    on_seat_lease_changed = function(seat, is_active, reason)
        if executor then
            executor:on_seat_lease_changed(seat, is_active, reason)
        end
    end,
})

local launcher = server_launcher.new(config, ipc_client)
ui = ui_immersion.new(config, ipc_client, launcher)
executor = action_executor.new(config, ipc_client, reader, ui)
local pb_ui = pure_battle_ui.new(config, ipc_client, executor)
local hotkeys = hotkeys_mod.new(config, ipc_client, ui, executor)

-- Throttled GameThread scheduling clocks so idle human play has ZERO micro-stutters!
local last_control_poll_clock = -10.0
local last_snapshot_clock = -10.0
local last_cmd_drain_clock = -10.0
local stage_error_clocks = {}

local function run_stage_isolated(stage_name, fn, now, on_error)
    local ok, res = pcall(fn)
    if ok then
        return true, res
    end
    local err_str = tostring(res)
    local throttle_key = stage_name .. ":" .. err_str
    local last_t = stage_error_clocks[throttle_key] or -100.0
    if (now - last_t) >= 2.0 then
        stage_error_clocks[throttle_key] = now
        log(string.format("Isolated stage '%s' error: %s", tostring(stage_name), err_str))
    end
    if executor and type(executor.record_timeline) == "function" then
        pcall(executor.record_timeline, executor, "tick_stage_error", {
            callback_result = stage_name .. ":" .. err_str,
        })
    end
    if type(on_error) == "function" then
        pcall(on_error, err_str)
    end
    return false, res
end

-- UE exposes JustPressed for one frame. A 20 ms timer misses short taps at 60+ FPS.
-- Sample input every engine frame but leave the bridge and ordinary UI updates on their own clock.
local interval_ms = config.ipc.poll_interval_ms
local last_bridge_tick = -10.0
local last_mouse_down = false

-- The game's input lock suppresses PlayerController events, including the
-- keys needed to dismiss our own panels. Only EngineTick reads the relay.
local relay_keys = { "LeftMouseButton", "Escape", "Enter", "Left", "Right", "F5", "F6", "F7", "F8", "F9", "F10" }
local last_input = {}
local sampled_input = false
local function sample_modal_keys(now)
    local edges = ui.modal_keys
    local locked = ui:accepts_modal_input(now)
    for _, name in ipairs(relay_keys) do
        local stamp = ModRef:GetSharedVariable("TipsyGoddessInput." .. name)
        edges[name] = sampled_input and locked and stamp ~= nil and stamp ~= last_input[name]
            and now >= stamp and now - stamp <= 0.25
        last_input[name] = stamp
    end
    sampled_input = true
end

-- Presentation/UI/media errors are isolated per stage so control polling, command handling, and
-- truthful state snapshots continue uninterrupted.
local function run_game_thread_tick(frame_tick)
    local now = os.clock()
    local is_live_loop = (type(LoopInGameThreadWithDelay) == "function")
    local any_seat_active = ipc_client:has_any_active_seat()

    if frame_tick and ModRef then
        sample_modal_keys(now)
    end

    -- Dispatch hotkeys before UI, on the game thread only.
    run_stage_isolated("hotkeys_tick", function()
        hotkeys:tick_game_thread()
    end, now)

    local bridge_due = not frame_tick or now - last_bridge_tick >= interval_ms / 1000
    if frame_tick then
        local down, pressed = ui:get_lmb_state()
        local mouse_changed = pressed or down ~= last_mouse_down
        last_mouse_down = down
        if not bridge_due and not mouse_changed and not ui.page_open then return end
    end

    -- 1. Lightweight UI tick (cached UButton clicks, Title Menu injection, chat IME focus, banners)
    run_stage_isolated("ui_tick", function()
        ui:tick_game_thread()
    end, now, function(err_str)
        if ui and type(ui.recover_failed_presentation) == "function" then
            pcall(ui.recover_failed_presentation, ui, "ui_tick_error:" .. tostring(err_str))
        end
    end)
    run_stage_isolated("pb_ui_tick", function()
        pb_ui:tick_game_thread()
    end, now)

    if not bridge_due then return end
    last_bridge_tick = now

    -- 2. Drain single-threaded game-thread deferred timers (O(1) when empty)
    run_stage_isolated("executor_tick_deferred", function()
        executor:tick_deferred()
    end, now)

    -- 3. Throttled control.json poll (0.35s when idle / no AI claimed; 0.10s when an AI seat is claimed)
    local ctrl_interval = any_seat_active
        and ((config.ipc and config.ipc.active_control_poll_s) or 0.10)
        or ((config.ipc and config.ipc.idle_control_poll_s) or 0.35)
    if (not is_live_loop) or (now - last_control_poll_clock) >= ctrl_interval or ipc_client.dirty then
        last_control_poll_clock = now
        run_stage_isolated("ipc_poll_control", function()
            ipc_client:poll_control()
            ipc_client:enforce_lease_timeouts()
        end, now)
        any_seat_active = ipc_client:has_any_active_seat()
    end

    -- 4. Pure Battle / Fast-Forward sweeper (runs ONLY when enabled; fast-forward actions strictly gated by fast_forward==true)
    if ipc_client:is_pure_battle_mode() or ipc_client:is_fast_forward() then
        run_stage_isolated("pure_battle_tick", function()
            executor:tick_pure_battle_mode()
        end, now)
    end

    -- 4b. Hand-overflow discard watcher: player_discard decision for an MCP Player (any mode), priority
    --     auto-discard under fast_forward. Human input stays with the game.
    if ipc_client:is_pure_battle_mode() or ipc_client:is_fast_forward()
        or ipc_client:is_seat_mcp_active("player") or executor.phase == "player_discard" then
        run_stage_isolated("hand_overflow_tick", function()
            executor:tick_hand_overflow()
        end, now)
    end

    -- 5. Drain incoming MCP commands (20ms when active seat claimed; 200ms when idle for standalone say_dialogue/etc.)
    local processed = 0
    if (not is_live_loop) or any_seat_active or (now - last_cmd_drain_clock) >= 0.20 then
        last_cmd_drain_clock = now
        local ok_d, count = run_stage_isolated("ipc_drain_commands", function()
            return ipc_client:drain_commands(function(seat, cmd)
                local acks_before = #(ipc_client.pending_acks or {})
                local ok_c, err_c = pcall(function()
                    executor:handle_command(seat, cmd)
                end)
                if not ok_c then
                    log(string.format("Isolated command error (seat=%s, action=%s): %s",
                        tostring(seat), tostring(cmd and cmd.action), tostring(err_c)))
                    if #(ipc_client.pending_acks or {}) == acks_before then
                        local cmd_id = (cmd and cmd.cmd_id)
                            or string.format("cmd_%s_%d", tostring(seat), tonumber(cmd and cmd.seq) or 0)
                        ipc_client:push_ack(cmd_id, seat, tonumber(cmd and cmd.seq) or 0,
                            "error", "EXECUTION_FAILED", "Command execution error: " .. tostring(err_c))
                    end
                end
            end)
        end, now)
        if ok_d and type(count) == "number" then
            processed = count
        end
    end

    -- 6. State snapshot & JSON emission:
    --    - When NO MCP seat is claimed: 100% passive zero-stutter mode! Skip read_snapshot() & json.encode()
    --      except on explicit dirty (UI settings/chat/ACK), initial boot (state_seq==0), or 2.0s keepalive.
    --    - When an MCP seat IS claimed: read on dirty, processed>0, or 100ms (10Hz) active interval.
    local snap_interval = any_seat_active
        and ((config.ipc and config.ipc.active_snapshot_interval_s) or 0.10)
        or ((config.ipc and config.ipc.idle_keepalive_s) or 2.0)
    local need_snapshot = (not is_live_loop)
        or ipc_client.dirty
        or ipc_client:has_pending_outbound()
        or processed > 0
        or ipc_client.state_seq == 0
        or (now - last_snapshot_clock) >= snap_interval

    if need_snapshot then
        last_snapshot_clock = now
        run_stage_isolated("state_snapshot_emit", function()
            local runtime_ctx = executor:get_runtime_context()
            runtime_ctx.pure_battle_mode = ipc_client:is_pure_battle_mode()
            runtime_ctx.fast_forward = ipc_client:is_fast_forward()
            local snapshot_body, fingerprint, handles = reader:read_snapshot(runtime_ctx, ipc_client.omniscient)
            executor:update_latest_state(snapshot_body, handles)
            if ipc_client:should_emit(fingerprint) then
                ipc_client:emit_state(snapshot_body, fingerprint)
            end
        end, now)
    end
end

-- Guard against overlapping ExecuteInGameThread ticks, with a 1.0s safety watchdog
-- so if UE level travel drops a queued callback, the polling loop self-heals immediately!
local tick_in_flight = false
local tick_in_flight_since = 0

local function start_bridge()
    local build_file = script_dir and io.open(script_dir .. "/../build.txt", "r")
    local build = "unversioned"
    if build_file then
        build = build_file:read("*l") or build
        build_file:close()
    end
    log("Lua build=" .. build)
    log(string.format(
        "Initializing TipsyGoddessMCP Lua Bridge v%s (bridge_session=%s, ipc_dir=%s)",
        tostring(config.protocol_version),
        tostring(ipc_client.bridge_session_id),
        tostring(config.ipc.dir)
    ))

    -- Auto-start MCP server silently in background (zero console window) unless already running
    if type(ExecuteInGameThread) == "function" then
        ExecuteInGameThread(function()
            -- Poll control.json once first so if an external server is already alive, we skip launching
            pcall(function() ipc_client:poll_control() end)
            local ok_s, err_s = pcall(function() launcher:ensure_auto_started() end)
            if not ok_s then
                log("MCP server auto-start warning: " .. tostring(err_s))
            end
            local ok_h, err_h = pcall(function() executor:install_hooks() end)
            if not ok_h then
                log("Hook installation warning: " .. tostring(err_h))
            end
            local ok_k, err_k = pcall(function() hotkeys:install() end)
            if not ok_k then
                log("Hotkey installation warning: " .. tostring(err_k))
            end
            if type(RegisterConsoleCommandHandler) == "function" then
                pcall(function()
                    RegisterConsoleCommandHandler("tgmcp", function(_full_cmd, params, _ar)
                        local sub = params and params[1] and tostring(params[1]):lower() or ""
                        local arg = params and params[2] and tostring(params[2]):lower() or ""
                        if sub == "click" and arg ~= "" then
                            ExecuteInGameThread(function()
                                pcall(function() ui:on_bar_button_clicked(arg) end)
                            end)
                            return true
                        end
                        return false
                    end)
                end)
            end
            local ok_t, err_t = pcall(run_game_thread_tick)
            if not ok_t then
                log("Initial tick error: " .. tostring(err_t))
            end
        end)
    else
        -- Offline/standalone Lua mode (unit tests without UE4SS runtime)
        pcall(function() executor:install_hooks() end)
        pcall(function() hotkeys:install() end)
    end

    local function run_tick_safe(frame_tick)
        local ok, err = pcall(run_game_thread_tick, frame_tick)
        if not ok then
            log("Tick error: " .. tostring(err))
        end
        tick_in_flight = false
    end

    if EngineTickAvailable and type(LoopInGameThreadAfterFrames) == "function" then
        LoopInGameThreadAfterFrames(1, function()
            run_tick_safe(true)
            return false
        end)
        log(string.format("Started per-frame GameThread input with %dms bridge interval.", interval_ms))
    elseif type(LoopInGameThreadWithDelay) == "function" then
        LoopInGameThreadWithDelay(interval_ms, function()
            run_tick_safe()
            return false -- keep looping on UE GameThread
        end)
        log(string.format("Started %dms GameThread IPC polling loop (LoopInGameThreadWithDelay).", interval_ms))
    elseif type(LoopAsync) == "function" then
        LoopAsync(interval_ms, function()
            local now = os.clock()
            if tick_in_flight and (now - tick_in_flight_since) < 1.0 then
                return false
            end
            tick_in_flight = true
            tick_in_flight_since = now
            ExecuteInGameThread(run_tick_safe)
            return false -- keep looping
        end)
        log(string.format("Started %dms IPC polling loop (LoopAsync fallback).", interval_ms))
    end
end

-- Auto-start when loaded by RE-UE4SS (skip auto-start if imported by offline test harness via _G.TIPSY_MCP_NO_AUTOSTART)
if not _G.TIPSY_MCP_NO_AUTOSTART then
    start_bridge()
end

return {
    config = config,
    ipc = ipc_client,
    reader = reader,
    ui = ui,
    pb_ui = pb_ui,
    executor = executor,
    hotkeys = hotkeys,
    run_tick = run_game_thread_tick,
    start = start_bridge,
}
