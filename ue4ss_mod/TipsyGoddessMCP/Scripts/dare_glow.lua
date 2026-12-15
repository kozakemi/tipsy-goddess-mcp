local state_reader = require("state_reader")

local is_valid = state_reader.is_valid
local safe_call = state_reader.safe_call
local safe_prop = state_reader.safe_prop

local dare_glow = {}
dare_glow.__index = dare_glow
dare_glow.glass_getters = { left = "GetGlassLeft", center = "GetGlassCenter", right = "GetGlassRight" }

local CRIMSON = { R = 1, G = 0.015, B = 0.09, A = 1 }

function dare_glow.new(get_main_sub, trace)
    return setmetatable({ get_main_sub = get_main_sub, trace = trace }, dare_glow)
end

local function identity(obj)
    local ok, address = safe_call(obj, "GetAddress")
    return (ok and address) or obj
end

local function find_effect(handler, position)
    local getter = dare_glow.glass_getters[position]
    if getter == nil then return nil end
    local ok, glass = safe_call(handler, getter)
    if not ok then return nil end
    local effect = safe_prop(glass, "PaperFlipbook_OpenToPlayer", nil)
    if not is_valid(effect) then return nil end
    return { glass = glass, effect = effect, glass_id = identity(glass), effect_id = identity(effect) }
end

local function owns_effect(mark, target)
    return target and rawequal(mark.glass_id, target.glass_id) and rawequal(mark.effect_id, target.effect_id)
end

local function restore(mark, target, trace)
    if not owns_effect(mark, target) then return end
    local stop = mark.started and safe_prop(target.glass, "bIsOpenedToPlayer", nil) == false
    if not mark.tinted and not stop then return end
    local op = trace("glow_restore", "begin")
    local color_ok = not mark.tinted or safe_call(target.effect, "SetSpriteColor", mark.color)
    local stop_ok = not stop or safe_call(target.glass, "Deactive Effect")
    trace("glow_restore", "end", op, color_ok and stop_ok and "ok" or "error")
end

function dare_glow:sync(table_gen, position)
    local mark = self.mark
    if mark and mark.table_gen ~= table_gen then
        self.mark, mark = nil, nil
    end
    if not mark and not position then return end

    local handler = safe_prop(self.get_main_sub(), "GlassPlacementHandler", nil)
    local target = position and find_effect(handler, position) or nil
    if mark then
        if mark.position == position and (target == nil or owns_effect(mark, target)) then return end
        self.mark = nil
        local previous = target
        if mark.position ~= position then previous = find_effect(handler, mark.position) end
        restore(mark, previous, self.trace)
    end
    if target == nil then return end

    local opened = safe_prop(target.glass, "bIsOpenedToPlayer", nil)
    if opened == nil then return end
    local ok, color = pcall(function()
        local old = target.effect.SpriteColor
        return { R = old.R, G = old.G, B = old.B, A = old.A }
    end)
    if not ok then return end

    mark = { table_gen = table_gen, position = position, glass_id = target.glass_id,
        effect_id = target.effect_id, color = color }
    self.mark = mark
    -- This flipbook is a visual cue. OpenToPlayer would also reveal the drink.
    local op = self.trace("glow_apply", "begin")
    mark.started = opened == false and safe_call(target.glass, "Active Effect", false, nil)
    mark.tinted = safe_call(target.effect, "SetSpriteColor", CRIMSON)
    local success = (opened or mark.started) and mark.tinted
    self.trace("glow_apply", "end", op, success and "ok" or "error")
end

return dare_glow
