-- Feride Yoldas: piksel koprusu.
-- Ekranin sol ust kosesine COLS x ROWS renkli hucre cizer; masaustu uygulamasi bu bolgeyi
-- ekrandan okuyup cozer. Oyun bellegine dokunulmaz, oyuna girdi gonderilmez.

local FY = FerideYoldas
local Codec = FY.Codec
local Bridge = {}
FY.Bridge = Bridge

local floor = math.floor
local LEVEL = { [0] = 0, 1 / 3, 2 / 3, 1 }

Bridge.cells = {}
Bridge.queueHigh = {}
Bridge.queueLow = {}
Bridge.seq = 0
Bridge.msgId = 0
Bridge.sentFrames = 0
Bridge.sentMessages = 0
Bridge.active = false
Bridge.lastSent = 0

local codes = {}

local function Settings()
    return FY.settings or {}
end

-- Kip 1 (varsayilan): kanal basina siyah/beyaz; HDR ve parlaklik egrilerine dayanikli.
-- Kip 2: kanal basina 4 seviye, iki kat hizli ama HDR acikken ara griler kirpiliyor.
local function Mode()
    return (Settings().mod == 2) and 2 or 1
end

-- Bosta gizle: gonderilecek veri yokken serit gorunmez (10 sn'de bir kisa yoklama).
local function AutoHide()
    return Settings().gizle ~= false
end

function Bridge.SetVisible(visible)
    if not Bridge.tlw then return end
    if Bridge.visible ~= visible then
        Bridge.tlw:SetHidden(not visible)
        Bridge.visible = visible
    end
end

function Bridge.CellPixels()
    local px = tonumber(Settings().hucre) or 3
    if px < 2 then px = 2 elseif px > 10 then px = 10 end
    return floor(px)
end

function Bridge.HoldMs()
    local ms = tonumber(Settings().bekleme) or 250
    if ms < 50 then ms = 50 elseif ms > 2000 then ms = 2000 end
    return floor(ms)
end

-- Seridi olusturur (bir kez) ve yerlesimi gunceller.
function Bridge.Build()
    if not Bridge.tlw then
        local wm = FY.G("WINDOW_MANAGER")
        if not wm then return false end
        local tlw = wm:CreateTopLevelWindow("FerideYoldasStrip")
        tlw:SetDrawLayer(DL_OVERLAY)
        tlw:SetDrawTier(DT_HIGH)
        tlw:SetMouseEnabled(false)
        tlw:SetClampedToScreen(false)
        tlw:SetHidden(true)
        for k = 0, Codec.CELLS - 1 do
            local tex = wm:CreateControl("FerideYoldasStripC" .. k, tlw, CT_TEXTURE)
            tex:SetColor(0, 0, 0, 1)
            Bridge.cells[k] = tex
        end
        Bridge.tlw = tlw
    end
    Bridge.Layout()
    return true
end

-- Hucre boyutunu fiziksel piksele gore ayarlar: UI birimi = piksel / GetUIGlobalScale().
function Bridge.Layout()
    local tlw = Bridge.tlw
    if not tlw then return end
    local scale = FY.Api("GetUIGlobalScale") or 1
    if type(scale) ~= "number" or scale <= 0 then scale = 1 end
    local unit = Bridge.CellPixels() / scale
    tlw:ClearAnchors()
    tlw:SetAnchor(TOPLEFT, GuiRoot, TOPLEFT, 0, 0)
    tlw:SetDimensions(Codec.COLS * unit, Codec.ROWS * unit)
    for k = 0, Codec.CELLS - 1 do
        local tex = Bridge.cells[k]
        local col = k % Codec.COLS
        local row = floor(k / Codec.COLS)
        tex:ClearAnchors()
        tex:SetAnchor(TOPLEFT, tlw, TOPLEFT, col * unit, row * unit)
        tex:SetDimensions(unit, unit)
    end
    Bridge.scale = scale
    Bridge.unit = unit
end

-- Bir cerceveyi seride boyar.
function Bridge.Paint(frameBytes, mode)
    local cells = Bridge.cells
    for k = 0, Codec.SYNC_CELLS - 1 do
        local lv = Codec.SyncLevels(k, mode)
        cells[k]:SetColor(LEVEL[lv[1]], LEVEL[lv[2]], LEVEL[lv[3]], 1)
    end
    local n = Codec.BytesToCells(frameBytes, mode, codes)
    local base = Codec.SYNC_CELLS - 1
    for k = Codec.SYNC_CELLS, Codec.CELLS - 1 do
        local i = k - base
        local code = (i <= n) and codes[i] or 0
        local r, g, b = Codec.CodeLevels(code, mode)
        cells[k]:SetColor(LEVEL[r], LEVEL[g], LEVEL[b], 1)
    end
end

local function RemoveKey(queue, key)
    for i = #queue, 1, -1 do
        if queue[i].key == key then table.remove(queue, i) end
    end
end

function Bridge.Pending()
    return #Bridge.queueHigh + #Bridge.queueLow
end

-- Mesaji JSON'a cevirir, parcalara boler ve kuyruga ekler.
-- prio: "high" ya da "low". key: ayni anahtarli bekleyen eski parcalari ayiklar.
function Bridge.Send(msg, prio, key)
    if not Bridge.active then return false end
    local json = FY.Json.Encode(msg)
    local mode = Mode()
    local cap = Codec.Capacity(mode)
    local count = math.ceil(#json / cap)
    if count < 1 then count = 1 end
    if count > 255 then return false end
    if key then
        RemoveKey(Bridge.queueHigh, key)
        RemoveKey(Bridge.queueLow, key)
    end
    Bridge.msgId = (Bridge.msgId + 1) % 65536
    local queue = (prio == "high") and Bridge.queueHigh or Bridge.queueLow
    for idx = 0, count - 1 do
        queue[#queue + 1] = {
            id = Bridge.msgId,
            idx = idx,
            count = count,
            data = json:sub(idx * cap + 1, (idx + 1) * cap),
            key = key,
            mode = mode,
        }
    end
    Bridge.sentMessages = Bridge.sentMessages + 1
    return true
end

function Bridge.Drop(key)
    RemoveKey(Bridge.queueHigh, key)
    RemoveKey(Bridge.queueLow, key)
end

local function NextFrame()
    return table.remove(Bridge.queueHigh, 1) or table.remove(Bridge.queueLow, 1)
end

-- Her "bekleme" suresinde bir cerceve gosterir.
function Bridge.Tick()
    local frame = NextFrame()
    if not frame and FY.OnBridgeFree then
        -- kuyruk bos: bekleyen dusuk oncelikli is (yetenek/esya kaliplari) varsa simdi gonderilir
        FY.Call(FY.OnBridgeFree)
        frame = NextFrame()
    end
    local now = FY.NowMs()
    if not frame then
        local hide = AutoHide()
        if hide and now - Bridge.lastSent >= 2 * Bridge.HoldMs() then
            Bridge.SetVisible(false)
        end
        if now - Bridge.lastSent < (hide and 10000 or 3000) then return end
        if FY.OnBridgeIdle then FY.Call(FY.OnBridgeIdle) end
        frame = NextFrame()
        if not frame then
            Bridge.Send({ t = "hb", n = FY.stateVersion or 0 }, "low")
            frame = NextFrame()
            if not frame then return end
        end
    end
    Bridge.seq = (Bridge.seq + 1) % 256
    local bytes = Codec.BuildFrameBytes(Bridge.seq, frame.mode, frame.id, frame.idx, frame.count, frame.data)
    Bridge.Paint(bytes, frame.mode)
    Bridge.SetVisible(true)
    Bridge.lastSent = now
    Bridge.sentFrames = Bridge.sentFrames + 1
end

function Bridge.Start()
    if not Bridge.Build() then return false end
    Bridge.active = true
    Bridge.visible = nil
    Bridge.SetVisible(not AutoHide())
    local em = FY.G("EVENT_MANAGER")
    em:UnregisterForUpdate("FerideYoldasBridge")
    em:RegisterForUpdate("FerideYoldasBridge", Bridge.HoldMs(), function()
        local ok, err = pcall(Bridge.Tick)
        if not ok then
            FY.lastError = tostring(err)
            FY.errorCount = (FY.errorCount or 0) + 1
        end
    end)
    return true
end

function Bridge.Stop()
    Bridge.active = false
    Bridge.queueHigh = {}
    Bridge.queueLow = {}
    Bridge.SetVisible(false)
    local em = FY.G("EVENT_MANAGER")
    if em then em:UnregisterForUpdate("FerideYoldasBridge") end
end

function Bridge.Restart()
    if Bridge.active then
        Bridge.Stop()
        Bridge.Start()
    end
end
