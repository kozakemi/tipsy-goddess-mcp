-- Pure Lua 5.4 UTF-8 JSON Encoder & Decoder
-- Zero C dependencies, preserves UTF-8 CJK/Japanese/Emoji strings verbatim,
-- distinguishes empty arrays ([]) from empty objects ({}), supports json.null,
-- integers vs floats, and UTF-16 surrogate pair decoding (\uD800-\uDFFF).

local json = {}

local ARRAY_MT = { __json_type = "array" }
local OBJECT_MT = { __json_type = "object" }
local NULL_MT = {
    __json_type = "null",
    __tostring = function() return "null" end,
}

json.null = setmetatable({}, NULL_MT)

--- Tag a table to always serialize as a JSON array (even when empty).
function json.array(tbl)
    local t = tbl or {}
    return setmetatable(t, ARRAY_MT)
end

--- Return a fresh empty JSON array table ([]).
function json.empty_array()
    return setmetatable({}, ARRAY_MT)
end

--- Tag a table to always serialize as a JSON object (even when empty).
function json.object(tbl)
    local t = tbl or {}
    return setmetatable(t, OBJECT_MT)
end

--- Return a fresh empty JSON object table ({}).
function json.empty_object()
    return setmetatable({}, OBJECT_MT)
end

function json.is_null(v)
    return v == nil or v == json.null
end

-- ============================================================================
-- Encoder
-- ============================================================================

local ESCAPE_MAP = {
    ['"']  = '\\"',
    ['\\'] = '\\\\',
    ['\b'] = '\\b',
    ['\f'] = '\\f',
    ['\n'] = '\\n',
    ['\r'] = '\\r',
    ['\t'] = '\\t',
}

local function escape_char(c)
    local mapped = ESCAPE_MAP[c]
    if mapped then
        return mapped
    end
    return string.format("\\u%04x", string.byte(c))
end

local function encode_string(str)
    -- Only escape quotes, backslashes, and ASCII control chars (0x00-0x1F).
    -- Multi-byte UTF-8 sequences (>= 0x80) pass through untouched.
    return '"' .. str:gsub('[%z\1-\31\\"]', escape_char) .. '"'
end

local function classify_table(tbl)
    local mt = getmetatable(tbl)
    if mt == ARRAY_MT then
        return "array"
    elseif mt == OBJECT_MT then
        return "object"
    elseif mt == NULL_MT then
        return "null"
    end

    local max_idx = 0
    local count = 0
    for k, _ in pairs(tbl) do
        if type(k) ~= "number" or k < 1 or k ~= math.floor(k) then
            return "object"
        end
        if k > max_idx then
            max_idx = k
        end
        count = count + 1
    end

    if count == 0 then
        -- Untagged empty table defaults to JSON object; use json.array({}) for [].
        return "object"
    end
    if max_idx == count then
        return "array"
    end
    return "object"
end

local encode_value

local function encode_array(tbl, seen, depth)
    if depth > 64 then
        error("json.encode: maximum nesting depth exceeded")
    end
    if seen[tbl] then
        error("json.encode: circular reference detected")
    end
    seen[tbl] = true

    local n = #tbl
    local parts = {}
    for i = 1, n do
        parts[i] = encode_value(tbl[i], seen, depth + 1)
    end

    seen[tbl] = nil
    return "[" .. table.concat(parts, ",") .. "]"
end

local function encode_object(tbl, seen, depth)
    if depth > 64 then
        error("json.encode: maximum nesting depth exceeded")
    end
    if seen[tbl] then
        error("json.encode: circular reference detected")
    end
    seen[tbl] = true

    local keys = {}
    for k, _ in pairs(tbl) do
        local kt = type(k)
        if kt == "string" or kt == "number" then
            keys[#keys + 1] = k
        end
    end
    table.sort(keys, function(a, b)
        return tostring(a) < tostring(b)
    end)

    local parts = {}
    for i = 1, #keys do
        local k = keys[i]
        local v = tbl[k]
        if v ~= nil then
            parts[#parts + 1] = encode_string(tostring(k)) .. ":" .. encode_value(v, seen, depth + 1)
        end
    end

    seen[tbl] = nil
    return "{" .. table.concat(parts, ",") .. "}"
end

encode_value = function(val, seen, depth)
    local vt = type(val)
    if val == nil or val == json.null then
        return "null"
    elseif vt == "boolean" then
        return val and "true" or "false"
    elseif vt == "number" then
        -- Guard NaN and +/-Inf (invalid in RFC 8259 JSON)
        if val ~= val or val == math.huge or val == -math.huge then
            return "null"
        end
        if math.type and math.type(val) == "integer" then
            return string.format("%d", val)
        end
        -- Avoid "-0"
        if val == 0 then
            return "0"
        end
        return string.format("%.14g", val)
    elseif vt == "string" then
        return encode_string(val)
    elseif vt == "table" then
        local kind = classify_table(val)
        if kind == "null" then
            return "null"
        elseif kind == "array" then
            return encode_array(val, seen, depth)
        else
            return encode_object(val, seen, depth)
        end
    else
        return encode_string(tostring(val))
    end
end

--- Encode any Lua value to a UTF-8 JSON string.
function json.encode(val)
    return encode_value(val, {}, 0)
end

-- ============================================================================
-- Decoder
-- ============================================================================

local function codepoint_to_utf8(cp)
    if utf8 and utf8.char then
        return utf8.char(cp)
    end
    if cp <= 0x7F then
        return string.char(cp)
    elseif cp <= 0x7FF then
        return string.char(
            0xC0 + math.floor(cp / 0x40),
            0x80 + (cp % 0x40)
        )
    elseif cp <= 0xFFFF then
        return string.char(
            0xE0 + math.floor(cp / 0x1000),
            0x80 + (math.floor(cp / 0x40) % 0x40),
            0x80 + (cp % 0x40)
        )
    elseif cp <= 0x10FFFF then
        return string.char(
            0xF0 + math.floor(cp / 0x40000),
            0x80 + (math.floor(cp / 0x1000) % 0x40),
            0x80 + (math.floor(cp / 0x40) % 0x40),
            0x80 + (cp % 0x40)
        )
    end
    error("json.decode: invalid Unicode codepoint " .. tostring(cp))
end

local UNESCAPE_MAP = {
    ['"']  = '"',
    ['\\'] = '\\',
    ['/']  = '/',
    ['b']  = '\b',
    ['f']  = '\f',
    ['n']  = '\n',
    ['r']  = '\r',
    ['t']  = '\t',
}

local function skip_ws(str, pos)
    local _, next_pos = str:find("^[ \t\r\n]*", pos)
    return (next_pos or (pos - 1)) + 1
end

local parse_value

local function parse_string(str, pos)
    -- pos points to opening '"'
    local i = pos + 1
    local len = #str
    local chunks = {}
    local chunk_start = i

    while i <= len do
        local b = str:byte(i)
        if b == 34 then -- '"'
            if i > chunk_start then
                chunks[#chunks + 1] = str:sub(chunk_start, i - 1)
            end
            return table.concat(chunks), i + 1
        elseif b == 92 then -- '\'
            if i > chunk_start then
                chunks[#chunks + 1] = str:sub(chunk_start, i - 1)
            end
            i = i + 1
            if i > len then
                error("json.decode: unterminated escape sequence at byte " .. tostring(i))
            end
            local esc = str:sub(i, i)
            local mapped = UNESCAPE_MAP[esc]
            if mapped then
                chunks[#chunks + 1] = mapped
                i = i + 1
            elseif esc == "u" then
                local hex = str:sub(i + 1, i + 4)
                if #hex ~= 4 or not hex:match("^[0-9a-fA-F]+$") then
                    error("json.decode: invalid \\u escape at byte " .. tostring(i))
                end
                local cp = tonumber(hex, 16)
                i = i + 5
                -- Handle UTF-16 surrogate pair
                if cp >= 0xD800 and cp <= 0xDBFF then
                    if str:sub(i, i + 1) ~= "\\u" then
                        error("json.decode: missing low surrogate at byte " .. tostring(i))
                    end
                    local low_hex = str:sub(i + 2, i + 5)
                    if #low_hex ~= 4 or not low_hex:match("^[0-9a-fA-F]+$") then
                        error("json.decode: invalid low surrogate at byte " .. tostring(i))
                    end
                    local low = tonumber(low_hex, 16)
                    if low < 0xDC00 or low > 0xDFFF then
                        error("json.decode: out-of-range low surrogate at byte " .. tostring(i))
                    end
                    cp = 0x10000 + ((cp - 0xD800) * 0x400) + (low - 0xDC00)
                    i = i + 6
                elseif cp >= 0xDC00 and cp <= 0xDFFF then
                    error("json.decode: unexpected lone low surrogate at byte " .. tostring(i))
                end
                chunks[#chunks + 1] = codepoint_to_utf8(cp)
            else
                error("json.decode: invalid escape '\\" .. esc .. "' at byte " .. tostring(i))
            end
            chunk_start = i
        elseif b < 0x20 then
            error("json.decode: unescaped control character in string at byte " .. tostring(i))
        else
            i = i + 1
        end
    end

    error("json.decode: unterminated string starting at byte " .. tostring(pos))
end

local function parse_number(str, pos)
    local s, e = str:find("^-?%d+%.?%d*[eE]?[+-]?%d*", pos)
    if not s then
        error("json.decode: invalid number at byte " .. tostring(pos))
    end
    local num_str = str:sub(s, e)
    -- Strict RFC 8259 check: reject leading zero like 01, trailing dot, etc.
    if not num_str:match("^-?0$")
       and not num_str:match("^-?0%.%d+$")
       and not num_str:match("^-?0[eE][+-]?%d+$")
       and not num_str:match("^-?0%.%d+[eE][+-]?%d+$")
       and not num_str:match("^-?[1-9]%d*$")
       and not num_str:match("^-?[1-9]%d*%.%d+$")
       and not num_str:match("^-?[1-9]%d*[eE][+-]?%d+$")
       and not num_str:match("^-?[1-9]%d*%.%d+[eE][+-]?%d+$") then
        error("json.decode: malformed number '" .. num_str .. "' at byte " .. tostring(pos))
    end
    local val = tonumber(num_str)
    if not val then
        error("json.decode: tonumber failed for '" .. num_str .. "' at byte " .. tostring(pos))
    end
    return val, e + 1
end

local function parse_array(str, pos, opts, depth)
    if depth > 64 then
        error("json.decode: maximum nesting depth exceeded")
    end
    local arr = json.empty_array()
    local i = skip_ws(str, pos + 1)
    if str:byte(i) == 93 then -- ']'
        return arr, i + 1
    end

    local idx = 1
    while true do
        local val
        val, i = parse_value(str, i, opts, depth + 1)
        arr[idx] = val
        idx = idx + 1

        i = skip_ws(str, i)
        local b = str:byte(i)
        if b == 93 then -- ']'
            return arr, i + 1
        elseif b == 44 then -- ','
            i = skip_ws(str, i + 1)
        else
            error("json.decode: expected ',' or ']' in array at byte " .. tostring(i))
        end
    end
end

local function parse_object(str, pos, opts, depth)
    if depth > 64 then
        error("json.decode: maximum nesting depth exceeded")
    end
    local obj = json.empty_object()
    local i = skip_ws(str, pos + 1)
    if str:byte(i) == 125 then -- '}'
        return obj, i + 1
    end

    while true do
        if str:byte(i) ~= 34 then -- '"'
            error("json.decode: expected string key in object at byte " .. tostring(i))
        end
        local key
        key, i = parse_string(str, i)
        i = skip_ws(str, i)
        if str:byte(i) ~= 58 then -- ':'
            error("json.decode: expected ':' after key at byte " .. tostring(i))
        end
        i = skip_ws(str, i + 1)
        local val
        val, i = parse_value(str, i, opts, depth + 1)
        obj[key] = val

        i = skip_ws(str, i)
        local b = str:byte(i)
        if b == 125 then -- '}'
            return obj, i + 1
        elseif b == 44 then -- ','
            i = skip_ws(str, i + 1)
        else
            error("json.decode: expected ',' or '}' in object at byte " .. tostring(i))
        end
    end
end

parse_value = function(str, pos, opts, depth)
    local b = str:byte(pos)
    if not b then
        error("json.decode: unexpected end of input at byte " .. tostring(pos))
    end
    if b == 34 then -- '"'
        return parse_string(str, pos)
    elseif b == 123 then -- '{'
        return parse_object(str, pos, opts, depth)
    elseif b == 91 then -- '['
        return parse_array(str, pos, opts, depth)
    elseif b == 116 then -- 't'
        if str:sub(pos, pos + 3) == "true" then
            return true, pos + 4
        end
        error("json.decode: invalid token at byte " .. tostring(pos))
    elseif b == 102 then -- 'f'
        if str:sub(pos, pos + 4) == "false" then
            return false, pos + 5
        end
        error("json.decode: invalid token at byte " .. tostring(pos))
    elseif b == 110 then -- 'n'
        if str:sub(pos, pos + 3) == "null" then
            if opts and opts.preserve_null then
                return json.null, pos + 4
            end
            return nil, pos + 4
        end
        error("json.decode: invalid token at byte " .. tostring(pos))
    elseif b == 45 or (b >= 48 and b <= 57) then
        return parse_number(str, pos)
    else
        error("json.decode: unexpected byte '" .. string.char(b) .. "' at byte " .. tostring(pos))
    end
end

--- Decode a UTF-8 JSON string into Lua values.
--- opts.preserve_null (default false): if true, decodes JSON null to json.null instead of nil.
function json.decode(str, opts)
    if type(str) ~= "string" then
        error("json.decode: expected string, got " .. type(str))
    end
    local pos = 1
    -- Strip optional UTF-8 BOM
    if str:sub(1, 3) == "\239\187\191" then
        pos = 4
    end
    pos = skip_ws(str, pos)
    local val, next_pos = parse_value(str, pos, opts, 0)
    next_pos = skip_ws(str, next_pos)
    if next_pos <= #str then
        error("json.decode: trailing characters at byte " .. tostring(next_pos))
    end
    return val
end

return json
