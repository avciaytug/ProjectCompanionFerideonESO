-- Feride Yoldas: kucuk JSON kodlayici (yalnizca kodlama; okuma gerekmiyor).
local FY = FerideYoldas
local Json = {}
FY.Json = Json

local floor = math.floor
local huge = math.huge

local ESC = {
    ['"'] = '\\"', ['\\'] = '\\\\', ['\b'] = '\\b', ['\f'] = '\\f',
    ['\n'] = '\\n', ['\r'] = '\\r', ['\t'] = '\\t',
}

local function escChar(c)
    return ESC[c] or string.format("\\u%04x", string.byte(c))
end

local NUL = string.char(0)

-- Not: '%c' kullanilmaz; yerel ayara (locale) gore 0x80-0x9F baytlarini da "kontrol" sayip
-- UTF-8 harfleri (ornek: Ğ = C4 9E) bozabiliyor. Yalnizca 1-31, 127, tirnak ve ters bolu kacislanir.
local function encStr(s)
    if s:find(NUL, 1, true) then
        local parts = {}
        for i = 1, #s do
            local b = string.byte(s, i)
            if b ~= 0 then parts[#parts + 1] = string.char(b) end
        end
        s = table.concat(parts)
    end
    return '"' .. s:gsub('[\1-\31\127"\\]', escChar) .. '"'
end

local function encNum(n)
    if n ~= n or n == huge or n == -huge then return "null" end
    if n == floor(n) and n > -1e15 and n < 1e15 then
        return string.format("%.0f", n)
    end
    return string.format("%.6g", n)
end

local function isArray(t)
    local n = 0
    for k in pairs(t) do
        if type(k) ~= "number" or k < 1 or k ~= floor(k) then return false end
        n = n + 1
    end
    for i = 1, n do
        if t[i] == nil then return false end
    end
    return true
end

local encode
encode = function(v, depth, out)
    local tv = type(v)
    if tv == "string" then
        out[#out + 1] = encStr(v)
    elseif tv == "number" then
        out[#out + 1] = encNum(v)
    elseif tv == "boolean" then
        out[#out + 1] = v and "true" or "false"
    elseif tv == "table" then
        if depth > 12 then
            out[#out + 1] = "null"
            return
        end
        if isArray(v) then
            out[#out + 1] = "["
            for i = 1, #v do
                if i > 1 then out[#out + 1] = "," end
                encode(v[i], depth + 1, out)
            end
            out[#out + 1] = "]"
        else
            out[#out + 1] = "{"
            local first = true
            for k, val in pairs(v) do
                local tk, tval = type(k), type(val)
                if (tk == "string" or tk == "number") and tval ~= "function" and tval ~= "userdata" then
                    if not first then out[#out + 1] = "," end
                    first = false
                    out[#out + 1] = encStr(tostring(k))
                    out[#out + 1] = ":"
                    encode(val, depth + 1, out)
                end
            end
            out[#out + 1] = "}"
        end
    else
        out[#out + 1] = "null"
    end
end

function Json.Encode(v)
    local out = {}
    encode(v, 0, out)
    return table.concat(out)
end
