-- This mod has its own Lua state. No engine calls, timers, game hooks or file I/O.
-- Synchronous key callbacks and the receiving EngineTick share UE4SS's execution
-- mutex on the supported build. Do not switch to RegisterKeyBindAsync.
local function bind(code, name)
    local slot = "TipsyGoddessInput." .. name
    RegisterKeyBind(code, function()
        ModRef:SetSharedVariable(slot, os.clock())
    end)
end

bind(Key.LEFT_MOUSE_BUTTON, "LeftMouseButton")
bind(Key.ESCAPE, "Escape")
bind(Key.RETURN, "Enter")
bind(Key.LEFT_ARROW, "Left")
bind(Key.RIGHT_ARROW, "Right")
for i = 5, 10 do
    local name = "F" .. i
    bind(Key[name], name)
end
print("[TipsyGoddessInput] Modal input relay ready\n")
