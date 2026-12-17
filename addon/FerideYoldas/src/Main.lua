-- Feride Yoldas: olaylar, SavedVariables anlik goruntusu ve sohbet komutlari.

local FY = FerideYoldas
local Collect, Bridge, Panel = FY.Collect, FY.Bridge, FY.Panel

-- Tooltips.lua yuklenmediyse (or. eklenti oyun acikken guncellendi ve yalnizca /reloadui yapildi: ESO dosya
-- listesini oyun acilisinda okur) eklentinin geri kalani calissin diye etkisiz yedek.
local Tooltips = FY.Tooltips or {
    pendingCount = 0,
    Init = function() end,
    SendChunk = function() return false end,
    QueueScan = function() end,
    StopScan = function() end,
    CheckLink = function() end,
    OutboxLeft = function() return 0 end,
}

FY.defaults = {
    kopru = true,      -- piksel koprusu acik mi
    hucre = 3,         -- hucre boyu (fiziksel piksel)
    bekleme = 250,     -- cerceve basina bekleme (ms)
    mod = 1,           -- 1: dayanikli (siyah/beyaz, HDR'de de calisir), 2: hizli (4 seviye)
    gizle = true,      -- gonderilecek veri yokken seridi gizle
    harf = "tam",      -- "tam" ya da "sade" (ğ ş ı -> g s i)
    kitap = true,      -- okunan kitaplari aktar
    npc = true,        -- NPC sohbet satirlarini aktar
    panelAcik = false,
    panelSekme = "gorev",
    bilgiKutusu = true, -- esya ve yetenek bilgi kutularinda Turkce
    sohbetIpucu = "",   -- "/fsor" hatirlatmasinin gosterildigi surum (her surumde bir kez)
}

FY.stateVersion = 0
FY.state = {}

-- Tekrar yayini: masaustu bunu "yeni konusma acildi" saymasin diye r=true ile isaretlenir.
-- (Dosyanin basinda tanimli: asagidaki her fonksiyon bunu yerel olarak gorur.)
local function Repeat(d)
    local c = {}
    for k, v in pairs(d) do c[k] = v end
    c.r = true
    return c
end

local function Touch()
    FY.stateVersion = FY.stateVersion + 1
end

-- Karakterin SavedVariables anlik goruntusu (oyun /reloadui ya da cikista diske yazar).
local function CharData()
    local sv = FY.sv
    if not sv then return {} end
    sv.karakterler = sv.karakterler or {}
    local id = FY.charId or "karakter"
    local c = sv.karakterler[id]
    if type(c) ~= "table" then
        c = {}
        sv.karakterler[id] = c
    end
    c.konusmalar = c.konusmalar or {}
    c.kitaplar = c.kitaplar or {}
    c.npc = c.npc or {}
    c.olaylar = c.olaylar or {}
    c.sorular = c.sorular or {}
    return c
end
FY.CharData = CharData

local function Stamp(c)
    c.zaman = FY.Stamp()
    c.eklenti = FY.version
    FY.sv.sonKarakter = FY.charId
end

---------------------------------------------------------------- durum toplama

function FY.SendPlayer()
    local p = Collect.Player()
    FY.state.player = p
    local c = CharData()
    c.ad = p.name
    c.oyuncu = p
    Stamp(c)
    Bridge.Send(p, "low", "player")
end

function FY.SendZone(force)
    local z = Collect.Zone()
    local last = FY.state.zone
    local changed = not last or last.zone ~= z.zone or last.sub ~= z.sub or last.map ~= z.map
    FY.state.zone = z
    local c = CharData()
    c.bolge = z
    Stamp(c)
    if changed or force then
        Bridge.Send(z, "high", "zone")
        Touch()
    end
    return changed
end

FY.lastQuestJson = {}

function FY.RefreshQuests()
    local all = Collect.AllQuests()
    local list = Collect.QuestList(all)
    local c = CharData()
    c.gorevler = all
    c.odak = list.focus
    Stamp(c)
    local seen = {}
    for _, q in ipairs(all) do
        seen[q.i] = true
        local js = FY.Json.Encode(q)
        if FY.lastQuestJson[q.i] ~= js then
            FY.lastQuestJson[q.i] = js
            Bridge.Send(q, q.focus and "high" or "low", "q" .. q.i)
        end
    end
    for i in pairs(FY.lastQuestJson) do
        if not seen[i] then FY.lastQuestJson[i] = nil end
    end
    local ljs = FY.Json.Encode(list)
    if ljs ~= FY.lastListJson then
        FY.lastListJson = ljs
        Bridge.Send(list, "high", "quests")
    end
    Touch()
    Panel.Refresh()
end

function FY.QueueQuestRefresh()
    FY.Debounce("quests", 400, FY.RefreshQuests)
end

-- Tam esitleme: yukleme ekranindan sonra ve istenince.
function FY.FullSync()
    FY.lastQuestJson = {}
    FY.lastListJson = nil
    Bridge.Send(Collect.Hello(), "low", "hello")
    FY.SendPlayer()
    FY.SendZone(true)
    FY.RefreshQuests()
    Panel.SendGeometry()
end

local lastCarousel, lastFull = -1e9, -1e9

-- Kopru bosta kalinca: uygulama sonradan acilsa bile durumu yakalasin diye yeniden yayin.
function FY.OnBridgeIdle()
    local now = FY.NowMs()
    if now - lastCarousel >= 60000 then
        lastCarousel = now
        Bridge.Send(Collect.Hello(), "low", "hello")
        Bridge.Send(FY.state.player or Collect.Player(), "low", "player")
        Bridge.Send(FY.state.zone or Collect.Zone(), "low", "zone")
        Bridge.Send(Collect.QuestList(), "low", "quests")
        local fi = Collect.FocusedIndex()
        local q = fi and Collect.Quest(fi) or nil
        if q then Bridge.Send(q, "low", "q" .. fi) end
        local d = FY.lastDialog
        if d and FY.Stamp() - (d.zaman or 0) < 600 then
            Bridge.Send(Repeat(d), "low", "dlg_r")
        end
        Panel.SendGeometry()
    end
    if now - lastFull >= 300000 then
        lastFull = now
        for _, quest in ipairs(Collect.AllQuests()) do
            Bridge.Send(quest, "low", "q" .. quest.i)
        end
    end
end

-- Kopru kuyrugu bosken: Turkcesi olmayan yetenek/esya kaliplarindan bir parca.
function FY.OnBridgeFree()
    Tooltips.SendChunk()
end

---------------------------------------------------------------- konusma, olay, kitap

local dialogCounter = 0

function FY.OnDialog(d)
    if not d or (d.text == "" and #d.opts == 0) then return end
    dialogCounter = dialogCounter + 1
    d.n = dialogCounter
    FY.lastDialog = d
    FY.Push(CharData().konusmalar, d, 40)
    Bridge.Drop("dlg_r")
    Bridge.Send(d, "high", "dlg" .. dialogCounter)
    FY.Later(2500, function()
        if FY.lastDialog == d then Bridge.Send(Repeat(d), "low", "dlg_r") end
    end)
    Touch()
    Panel.Refresh()
end

function FY.LogEvent(e)
    e.t = "event"
    e.zaman = FY.Stamp()
    FY.Push(CharData().olaylar, e, 80)
    Bridge.Send(e, "high")
    Touch()
end

local recentNpc = {}

local function NpcChannel(ch)
    if ch == nil then return nil end
    if ch == FY.G("CHAT_CHANNEL_MONSTER_SAY") then return "say" end
    if ch == FY.G("CHAT_CHANNEL_MONSTER_YELL") then return "yell" end
    if ch == FY.G("CHAT_CHANNEL_MONSTER_WHISPER") then return "whisper" end
    if ch == FY.G("CHAT_CHANNEL_MONSTER_EMOTE") then return "emote" end
    return nil
end

function FY.OnNpcLine(kind, from, text)
    if not FY.settings.npc then return end
    text = FY.Str(text)
    if text == "" then return end
    local now = FY.NowMs()
    local key = kind .. "|" .. text
    if recentNpc[key] and now - recentNpc[key] < 30000 then return end
    recentNpc[key] = now
    local line = { t = "npc", ch = kind, from = FY.Clean(from), text = FY.Cut(text, 2000), zaman = FY.Stamp() }
    FY.Push(CharData().npc, line, 40)
    Bridge.Send(line, "low")
end

function FY.OnBook(title, body, bookId)
    if not FY.settings.kitap then return end
    local book = { t = "book", title = FY.Str(title), body = FY.Cut(body, 12000), id = bookId or 0, zaman = FY.Stamp() }
    Bridge.Send(book, "low", "book")
    local saved = { t = "book", title = book.title, body = FY.Cut(book.body, 6000), id = book.id, zaman = book.zaman }
    FY.Push(CharData().kitaplar, saved, 10)
    Touch()
end

local askCounter = 0

function FY.Ask(text, quiet)
    text = FY.Cut(text, 600)
    askCounter = askCounter + 1
    local q = { t = "ask", text = text, n = askCounter, zaman = FY.Stamp() }
    FY.Push(CharData().sorular, q, 20)
    local ok = Bridge.Send(q, "high", "ask" .. askCounter)
    if ok and not quiet then
        FY.Print("Feride'ye iletildi: " .. text)
    elseif not ok then
        FY.Print("Köprü kapalı; soru kaydedildi (/feride kopru ac ile aç).")
    end
    return ok
end

FY.CHAT_HINT = "Görevde takılırsan sohbete /fsor ve sorunu yaz (örnek: /fsor bu görevde nereye gitmeliyim?). " ..
    "Yanıt Feride panelinin Sohbet sekmesinde görünür."

function FY.SaveNow()
    FY.Print("Veriler kaydediliyor; arayüz yeniden yüklenecek...")
    FY.Later(300, function() FY.Api("ReloadUI", "ingame") end)
end

---------------------------------------------------------------- olay kayitlari

local function On(eventName, fn)
    local id = FY.G(eventName)
    local em = FY.G("EVENT_MANAGER")
    if id == nil or not em then return false end
    em:RegisterForEvent(FY.name, id, function(...)
        local ok, err = pcall(fn, ...)
        if not ok then
            FY.lastError = eventName .. ": " .. tostring(err)
            FY.errorCount = (FY.errorCount or 0) + 1
        end
    end)
    return true
end

local function RegisterEvents()
    On("EVENT_PLAYER_ACTIVATED", function()
        FY.FullSync()
        if FY.settings.panelAcik then Panel.Show(FY.settings.panelSekme) end
        if FY.settings.sohbetIpucu ~= FY.version then -- her surumde bir kez: oyun icinden soru sorma yolu
            FY.settings.sohbetIpucu = FY.version
            FY.Later(12000, function() FY.Print(FY.CHAT_HINT) end)
        end
        -- oturumda bir kez: karakterin yetenek ve esyalarinin Turkcesi olmayanlari (yukleme bitince)
        if not Tooltips.scanned and not Tooltips.scan then Tooltips.QueueScan(8000) end
    end)

    -- yeni esya, yeni yetenek hatti
    On("EVENT_INVENTORY_SINGLE_SLOT_UPDATE", function(_, bagId, slotIndex, isNewItem)
        if isNewItem and FY.settings.bilgiKutusu ~= false then
            Tooltips.CheckLink(FY.Api("GetItemLink", bagId, slotIndex, FY.G("LINK_STYLE_DEFAULT")))
        end
    end)
    On("EVENT_SKILL_LINE_ADDED", function()
        if Tooltips.scanned then Tooltips.QueueScan(5000) end
    end)

    -- gorev gunlugu
    On("EVENT_QUEST_ADDED", function(_, journalIndex, questName)
        FY.LogEvent({ e = "quest_added", i = journalIndex, name = FY.Str(questName) })
        FY.QueueQuestRefresh()
    end)
    On("EVENT_QUEST_ADVANCED", function(_, journalIndex, questName, isPushed, isComplete, mainStepChanged)
        FY.LogEvent({ e = "quest_advanced", i = journalIndex, name = FY.Str(questName), main = mainStepChanged == true })
        FY.QueueQuestRefresh()
    end)
    On("EVENT_QUEST_REMOVED", function(_, isCompleted, journalIndex, questName)
        FY.LogEvent({ e = "quest_removed", i = journalIndex, name = FY.Str(questName), completed = isCompleted == true })
        FY.QueueQuestRefresh()
    end)
    On("EVENT_QUEST_COMPLETE", function(_, questName, level)
        FY.LogEvent({ e = "quest_completed", name = FY.Str(questName), level = level or 0 })
        FY.QueueQuestRefresh()
    end)
    On("EVENT_QUEST_CONDITION_COUNTER_CHANGED", FY.QueueQuestRefresh)
    On("EVENT_QUEST_CONDITION_OVERRIDE_TEXT_CHANGED", FY.QueueQuestRefresh)
    On("EVENT_QUEST_LIST_UPDATED", FY.QueueQuestRefresh)
    On("EVENT_TRACKING_UPDATE", FY.QueueQuestRefresh)
    local tracker = FY.G("FOCUSED_QUEST_TRACKER")
    if type(tracker) == "table" and type(tracker.RegisterCallback) == "function" then
        FY.Call(tracker.RegisterCallback, tracker, "QuestTrackerAssistStateChanged", function()
            FY.QueueQuestRefresh()
        end)
    end

    -- NPC konusmalari
    On("EVENT_CHATTER_BEGIN", function(_, optionCount)
        FY.OnDialog(Collect.Chatter("greeting", FY.Api("GetChatterGreeting"), optionCount))
    end)
    On("EVENT_CONVERSATION_UPDATED", function(_, bodyText, choiceCount)
        FY.OnDialog(Collect.Chatter("conversation", bodyText, choiceCount))
    end)
    On("EVENT_QUEST_OFFERED", function()
        FY.OnDialog(Collect.QuestOffer())
    end)
    On("EVENT_QUEST_COMPLETE_DIALOG", function(_, journalIndex)
        FY.OnDialog(Collect.QuestEnding(journalIndex))
    end)
    On("EVENT_CHATTER_END", function()
        Bridge.Send({ t = "dialog_end", zaman = FY.Stamp() }, "high")
    end)

    -- bolge, seviye
    On("EVENT_ZONE_CHANGED", function()
        FY.Debounce("zone", 500, function()
            if FY.SendZone(false) then
                local z = FY.state.zone
                FY.LogEvent({ e = "zone", zone = z.zone, sub = z.sub })
            end
        end)
    end)
    On("EVENT_LEVEL_UPDATE", function(_, unitTag)
        if unitTag == "player" then FY.SendPlayer() end
    end)

    -- kitaplar, NPC sohbet satirlari, altyazilar
    On("EVENT_SHOW_BOOK", function(_, title, body, medium, showTitle, bookId)
        FY.OnBook(title, body, bookId)
    end)
    On("EVENT_CHAT_MESSAGE_CHANNEL", function(_, channelType, fromName, text)
        local kind = NpcChannel(channelType)
        if kind then FY.OnNpcLine(kind, fromName, text) end
    end)
    On("EVENT_SHOW_SUBTITLE", function(_, messageType, speaker, message)
        FY.OnNpcLine("subtitle", speaker, message)
    end)

    -- ekran/arayuz olcegi degisince seridi yeniden yerlestir
    local function Relayout()
        if Bridge.tlw then Bridge.Layout() end
    end
    On("EVENT_SCREEN_RESIZED", Relayout)
    On("EVENT_ALL_GUI_SCREENS_RESIZED", Relayout)
end

---------------------------------------------------------------- sohbet komutlari

-- Not: %s/%a gibi siniflar yerel ayara bagli olup UTF-8 baytlarini yanlis siniflandirabilir;
-- bu yuzden acik ASCII kumeleri kullanilir.
local function Trim(s)
    return (FY.Str(s):gsub("^[ \t\r\n]+", ""):gsub("[ \t\r\n]+$", ""))
end

-- Sohbet satirindan (/fsor, /feride <soru>) sorulan soru: yanit panelin Sohbet sekmesinde gorunsun diye
-- panel o sekmede acilir (masaustu uygulamasi yaniti panelin ustune yazar).
function FY.AskFromChat(text)
    text = Trim(text)
    if text == "" then return false end
    local ok = FY.Ask(text)
    if ok and Panel then
        FY.Call(Panel.AddChat, "sen", text)
        FY.Call(Panel.Show, "sohbet")
    end
    return ok
end

local HELP = {
    "/feride  — Türkçe paneli aç/kapat",
    "/fsor <soru>  ya da  /feride <soru>  — Feride'ye görev hakkında soru sor (yanıt panelin Sohbet sekmesinde)",
    "/feride kaydet  — verileri diske yaz (/reloadui)",
    "/feride kopru ac|kapat  — veri şeridini aç/kapat",
    "/feride kopru gizli|surekli  — şerit boşta gizlensin mi (varsayılan: gizli)",
    "/feride test  — köprü testi gönder",
    "/feride durum  — köprü durumu",
    "/feride harf tam|sade  — ğ ş ı görünmüyorsa: sade",
    "/feride hiz <ms>  — çerçeve süresi (50-2000, varsayılan 250)",
    "/feride hucre <px>  — hücre boyu (2-10, varsayılan 3)",
    "/feride kip 1|2  — 1: dayanıklı (varsayılan, HDR'de çalışır), 2: hızlı",
    "/feride kutu ac|kapat  — eşya ve yetenek bilgi kutularında Türkçe (varsayılan: açık)",
}

local function Status()
    local s = FY.settings
    local v = FY.G("FerideYoldas_Veri")
    local nTr = 0
    if type(v) == "table" and type(v.ceviri) == "table" then
        for _ in pairs(v.ceviri) do nTr = nTr + 1 end
    end
    FY.Print(string.format("Köprü: %s | kip %d | hücre %d px | %d ms | %s | UI ölçeği %.3f",
        Bridge.active and "açık" or "kapalı", s.mod == 2 and 2 or 1, Bridge.CellPixels(), Bridge.HoldMs(),
        s.gizle ~= false and "boşta gizli" or "sürekli", FY.Api("GetUIGlobalScale") or 1))
    FY.Print(string.format("Gönderilen: %d çerçeve, %d mesaj | kuyruk %d | çeviri %d (%s)",
        Bridge.sentFrames, Bridge.sentMessages, Bridge.Pending(), nTr,
        type(v) == "table" and FY.Str(v.olusturma) or "-"))
    local nKalip = 0
    if type(v) == "table" and type(v.kalip) == "table" then
        for _ in pairs(v.kalip) do nKalip = nKalip + 1 end
    end
    FY.Print(string.format("Yetenek/eşya Türkçesi: %d hazır | %d bekliyor | gönderilecek %d | bilgi kutusu %s",
        nKalip, Tooltips.pendingCount, Tooltips.OutboxLeft(), s.bilgiKutusu ~= false and "açık" or "kapalı"))
    if FY.errorCount and FY.errorCount > 0 then
        FY.Print(string.format("Yakalanan hata: %d (son: %s)", FY.errorCount, FY.Str(FY.lastError)))
    end
end

local testCounter = 0

local function SendTest()
    testCounter = testCounter + 1
    local ok = Bridge.Send({
        t = "test",
        n = testCounter,
        text = "Feride köprü testi: ğüşıöç İĞÜŞÖÇ",
        dolgu = string.rep("0123456789", 180),
    }, "high", "test")
    if ok then
        FY.Print("Köprü testi gönderildi (#" .. testCounter .. "). Masaüstü penceresinde görünmeli.")
    else
        FY.Print("Köprü kapalı: /feride kopru ac")
    end
end

function FY.SlashCommand(args)
    args = Trim(args)
    local cmd, rest = args:match("^([^ \t\r\n]+)[ \t\r\n]*(.-)$")
    cmd = cmd and cmd:lower() or ""
    local s = FY.settings
    if cmd == "" then
        Panel.Toggle()
    elseif cmd == "yardim" or cmd == "yardım" or cmd == "help" or cmd == "?" then
        for _, line in ipairs(HELP) do FY.Print(line) end
    elseif cmd == "kaydet" or cmd == "save" then
        FY.SaveNow()
    elseif cmd == "kopru" or cmd == "köprü" then
        local opt = rest:lower()
        if opt == "kapat" or opt == "off" then
            s.kopru = false
            Bridge.Stop()
            FY.Print("Veri şeridi kapatıldı.")
        elseif opt == "gizli" then
            s.gizle = true
            FY.Print("Şerit yalnızca veri gönderirken görünecek.")
        elseif opt == "surekli" or opt == "sürekli" then
            s.gizle = false
            Bridge.SetVisible(Bridge.active)
            FY.Print("Şerit sürekli görünecek.")
        else
            s.kopru = true
            Bridge.Start()
            FY.FullSync()
            FY.Print("Veri şeridi açık (sol üst köşe).")
        end
    elseif cmd == "test" then
        SendTest()
    elseif cmd == "durum" or cmd == "status" then
        Status()
    elseif cmd == "harf" then
        local opt = rest:lower()
        s.harf = (opt == "sade") and "sade" or "tam"
        Panel.Render()
        FY.Print("Harf kipi: " .. s.harf)
    elseif cmd == "hiz" or cmd == "hız" then
        local ms = tonumber(rest)
        if ms then
            s.bekleme = ms
            Bridge.Restart()
            FY.FullSync()
        end
        FY.Print("Çerçeve süresi: " .. Bridge.HoldMs() .. " ms")
    elseif cmd == "hucre" or cmd == "hücre" then
        local px = tonumber(rest)
        if px then
            s.hucre = px
            if Bridge.tlw then Bridge.Layout() end
        end
        FY.Print("Hücre boyu: " .. Bridge.CellPixels() .. " px")
    elseif cmd == "kip" then
        local m = tonumber(rest)
        if m == 1 or m == 2 then s.mod = m end
        FY.Print("Kip: " .. ((s.mod == 2) and "2 (hızlı)" or "1 (dayanıklı)"))
    elseif cmd == "kutu" then
        local opt = rest:lower()
        if opt == "kapat" or opt == "off" then
            s.bilgiKutusu = false
            Tooltips.StopScan()
            FY.Print("Bilgi kutularındaki Türkçe kapatıldı.")
        else
            s.bilgiKutusu = true
            Tooltips.QueueScan(500)
            FY.Print("Eşya ve yetenek bilgi kutularında Türkçe açık. Yeni çeviriler /reloadui sonrası görünür.")
        end
    elseif cmd == "esitle" or cmd == "eşitle" or cmd == "sync" then
        FY.FullSync()
        FY.Print("Tüm durum yeniden gönderiliyor.")
    else
        FY.AskFromChat(args)
    end
end

---------------------------------------------------------------- baslangic

local function OnAddOnLoaded(_, addonName)
    if addonName ~= FY.name then return end
    local em = FY.G("EVENT_MANAGER")
    em:UnregisterForEvent(FY.name, EVENT_ADD_ON_LOADED)

    local sv = FY.G("FerideYoldasSV")
    if type(sv) ~= "table" then
        sv = {}
        FerideYoldasSV = sv
    end
    if type(sv.ayarlar) ~= "table" then sv.ayarlar = {} end
    -- surum 1 -> 2: HDR'de calismayan kip 2 ve 4 px varsayilanlari yerine kip 1 ve 3 px
    if (tonumber(sv.surum) or 1) < 2 then
        if sv.ayarlar.mod == 2 then sv.ayarlar.mod = 1 end
        if sv.ayarlar.hucre == 4 then sv.ayarlar.hucre = 3 end
    end
    sv.surum = 2
    for k, v in pairs(FY.defaults) do
        if sv.ayarlar[k] == nil then sv.ayarlar[k] = v end
    end
    FY.sv = sv
    FY.settings = sv.ayarlar
    FY.charId = FY.Str(FY.Api("GetCurrentCharacterId"))
    if FY.charId == "" then FY.charId = "karakter" end
    CharData()

    FY.Call(Tooltips.Init) -- bilgi kutusu kancalari; hata olsa da eklentinin geri kalani calisir
    RegisterEvents()

    local slash = FY.G("SLASH_COMMANDS")
    if type(slash) == "table" then
        slash["/feride"] = function(args)
            local ok, err = pcall(FY.SlashCommand, args)
            if not ok then FY.Print("Komut hatası: " .. tostring(err)) end
        end
        slash["/fsor"] = function(args)
            local ok, err = pcall(FY.AskFromChat, args)
            if not ok then FY.Print("Komut hatası: " .. tostring(err)) end
        end
    end

    if FY.settings.kopru then Bridge.Start() end
end

-- Tus atamasi metinleri ve Bindings.xml'in cagirdigi global'ler.
local createString = FY.G("ZO_CreateStringId")
if type(createString) == "function" then
    createString("SI_BINDING_NAME_FERIDE_YOLDAS_PANEL", "Feride paneli (ac/kapat)")
    createString("SI_BINDING_NAME_FERIDE_YOLDAS_KAYDET", "Feride: verileri kaydet (/reloadui)")
end

function FerideYoldas_TogglePanel()
    FY.Call(Panel.Toggle)
end

function FerideYoldas_Kaydet()
    FY.Call(FY.SaveNow)
end

EVENT_MANAGER:RegisterForEvent(FY.name, EVENT_ADD_ON_LOADED, OnAddOnLoaded)
