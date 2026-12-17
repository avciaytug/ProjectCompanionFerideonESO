-- Feride Yoldas: ortak yardimcilar.
-- Bu dosya yuklenirken (EVENT_ADD_ON_LOADED oncesi) yalnizca tanim yapar; oyun API'si cagirmaz.

local rawget = rawget or function(t, k) return t[k] end

FerideYoldas = rawget(_G, "FerideYoldas") or {}
local FY = FerideYoldas

FY.name = "FerideYoldas"
FY.version = "1.3.0"
FY.protocol = 1

local unpack = unpack or table.unpack
local byte = string.byte

-- Var olmayabilecek bir global'i hatasiz oku (API yoksa nil).
function FY.G(name)
    return rawget(_G, name)
end

local function pack(...)
    return { n = select("#", ...), ... }
end

-- Fonksiyonu korumali cagir. Hata olursa nil doner ve son hatayi saklar;
-- boylece tek bir API degisikligi eklentinin tamamini durdurmaz.
function FY.Call(fn, ...)
    if type(fn) ~= "function" then return nil end
    local r = pack(pcall(fn, ...))
    if not r[1] then
        FY.lastError = tostring(r[2])
        FY.errorCount = (FY.errorCount or 0) + 1
        return nil
    end
    return unpack(r, 2, r.n)
end

-- Global bir API fonksiyonunu adiyla cagir (yoksa nil).
function FY.Api(name, ...)
    return FY.Call(rawget(_G, name), ...)
end

function FY.Str(v)
    if v == nil then return "" end
    if type(v) == "string" then return v end
    return tostring(v)
end

-- ESO dilbilgisi isaretlerini temizler: "Lyris Titanborn^F" -> "Lyris Titanborn".
function FY.Clean(s)
    s = FY.Str(s)
    if s == "" then return s end
    local fmt = rawget(_G, "zo_strformat")
    if type(fmt) == "function" then
        local ok, out = pcall(fmt, "<<1>>", s)
        if ok and type(out) == "string" and out ~= "" then s = out end
    end
    s = s:gsub("%^[A-Za-z]+$", "")
    return s
end

function FY.NowMs()
    return FY.Api("GetGameTimeMilliseconds") or 0
end

function FY.Stamp()
    return FY.Api("GetTimeStamp") or 0
end

-- Metni UTF-8 karakterini bolmeden en fazla n bayta kisaltir.
function FY.Cut(s, n)
    s = FY.Str(s)
    if #s <= n then return s end
    local i = n
    while i > 0 do
        local b = byte(s, i + 1)
        if not b or b < 128 or b >= 192 then break end
        i = i - 1
    end
    return s:sub(1, i)
end

-- Metin anahtari: masaustu uygulamasindaki feride_yoldas/hashing.py ile birebir ayni.
function FY.Hash(s)
    s = FY.Str(s)
    local h1, h2 = 5381, 7
    for i = 1, #s do
        local b = byte(s, i)
        h1 = (h1 * 33 + b) % 2147483629
        h2 = (h2 * 131 + b) % 2147483587
    end
    return string.format("%d-%d", h1, h2)
end

-- Yetenek ve esya metinleri icin ceviri kalibi: ESO renk/ikon/baglanti kodlari temizlenir, sayilar
-- {1}, {2}... olur. Aciklamalardaki sayilar karakterin gucune gore degisir; ceviri kalip uzerinden bir
-- kez yapilir, sayilar oyunda yerine konur. feride_yoldas/hashing.py:template ile birebir ayni.
-- Donus: kalip, sayilar (metin olarak).
function FY.Template(s)
    s = FY.Str(s)
    s = s:gsub("|c%x%x%x%x%x%x", "")
    s = s:gsub("|r", "")
    s = s:gsub("|t[^|]*|t", "")
    s = s:gsub("|H[^|]*|h(.-)|h", "%1")
    s = s:gsub("\r\n", "\n")
    s = s:gsub("^[ \t\r\n]+", "")
    s = s:gsub("[ \t\r\n]+$", "")
    local out, vals, pos = {}, {}, 1
    while true do
        local a, b = s:find("%d+", pos)
        if not a then break end
        -- ondalik ve binlik: "1.5", "2,300"
        while true do
            local c = s:sub(b + 1, b + 1)
            if c ~= "." and c ~= "," then break end
            local _, e = s:find("^%d+", b + 2)
            if not e then break end
            b = e
        end
        out[#out + 1] = s:sub(pos, a - 1)
        vals[#vals + 1] = s:sub(a, b)
        out[#out + 1] = "{" .. #vals .. "}"
        pos = b + 1
    end
    out[#out + 1] = s:sub(pos)
    return table.concat(out), vals
end

-- Turkce kalibin {n} yerlerine guncel sayilari koyar. color ("ffffff" gibi) verilirse sayilar o renkte.
function FY.Fill(tr, vals, color)
    vals = vals or {}
    return (FY.Str(tr):gsub("{(%d+)}", function(n)
        local v = vals[tonumber(n)]
        if v == nil then return "" end
        if color then return "|c" .. color .. FY.Str(v) .. "|r" end
        return FY.Str(v)
    end))
end

-- "sade" harf kipi: oyun fontunda gorunmeyebilecek ğ ş ı İ harflerini yakinlariyla degistirir.
local SADE = {
    ["\196\159"] = "g", ["\196\158"] = "G", -- ğ Ğ
    ["\197\159"] = "s", ["\197\158"] = "S", -- ş Ş
    ["\196\177"] = "i", ["\196\176"] = "I", -- ı İ
}

function FY.Sade(s)
    s = FY.Str(s)
    return (s:gsub("[\196\197][\128-\191]", function(c) return SADE[c] end))
end

-- Oyunda gosterilecek metin: ayara gore sade harfe cevirir.
function FY.Display(s)
    if FY.settings and FY.settings.harf == "sade" then
        return FY.Sade(s)
    end
    return FY.Str(s)
end

-- Sohbet penceresine yaz.
function FY.Print(msg)
    local text = "|c9fd0ffFeride:|r " .. FY.Display(msg)
    local router = rawget(_G, "CHAT_ROUTER")
    if type(router) == "table" and type(router.AddSystemMessage) == "function" then
        if pcall(router.AddSystemMessage, router, text) then return end
    end
    local dfn = rawget(_G, "d")
    if type(dfn) == "function" then pcall(dfn, text) end
end

-- Sinirli liste: sona ekler, fazlasini bastan atar.
function FY.Push(list, item, max)
    list[#list + 1] = item
    while #list > max do table.remove(list, 1) end
end

-- Gecikmeli cagri (zo_callLater yoksa tek seferlik guncelleme ile).
local laterId = 0
function FY.Later(ms, fn)
    local later = rawget(_G, "zo_callLater")
    if type(later) == "function" then
        return later(fn, ms)
    end
    local em = rawget(_G, "EVENT_MANAGER")
    if not em then return end
    laterId = laterId + 1
    local name = "FerideYoldasLater" .. laterId
    em:RegisterForUpdate(name, ms, function()
        em:UnregisterForUpdate(name)
        fn()
    end)
end

-- Ayni isi kisa surede bir kez yapmak icin (ornek: ust uste gelen gorev olaylari).
local pending = {}
function FY.Debounce(key, ms, fn)
    if pending[key] then return end
    pending[key] = true
    FY.Later(ms, function()
        pending[key] = nil
        local ok, err = pcall(fn)
        if not ok then
            FY.lastError = tostring(err)
            FY.errorCount = (FY.errorCount or 0) + 1
        end
    end)
end
