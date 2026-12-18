-- Feride Yoldas: yetenek ve esya bilgi kutularina Turkce satirlar.
--
-- Turkceler FerideYoldas_Veri.lua'daki "kalip" tablosundan gelir (oyun bu dosyayi acilista ve /reloadui
-- sirasinda okur). Aciklamalardaki sayilar karakterin gucune gore degistigi icin ceviri sayilarin {1}, {2}...
-- yapildigi kalip uzerinden yapilir; sayilar burada yerine konur (FY.Template / FY.Fill).
-- Turkcesi olmayan metinler masaustu uygulamasina iki yoldan iletilir:
--   * kopru: bilgi kutusu acilinca hemen (oncelikli), karakterin yetenek ve esyalari ise kopru bosken azar azar;
--   * SavedVariables: FerideYoldasSV.cevrilecek (oyun /reloadui ya da cikista diske yazar).
-- Oyunun kendi bilgi kutusu kodu degistirilmez: ZO_PostHook ile (oyunun kendi kanca araci) sonuna satir
-- eklenir. SecurePostHook kullanilmaz: bilgi kutulari userdata oldugundan "table expected" hatasi verir.

local FY = FerideYoldas
local Collect, Bridge = FY.Collect, FY.Bridge
local T = {}
FY.Tooltips = T

T.MAX_PENDING = 15000  -- SavedVariables'ta bekleyen kalip siniri (tum setler ve CP dahil)
-- Taramanin buldugu eksikler yalnizca SavedVariables ile iletilir (oyun /reloadui ya da cikista yazar): kopru
-- seridi bos kalir, uygulama da oyun one acikken toplu ceviri yapmaz (oyun takilmasin). true: kopruden de gonder.
T.SCAN_OVER_BRIDGE = false
T.CHUNK_BYTES = 1100   -- toplu gonderimde mesaj basina en fazla kalip metni (yaklasik 3 cerceve)
T.TICK_MS = 40         -- tarama adimlari arasi bekleme
T.TICK_WORK = 12       -- adim basina islenen yetenek/esya

local GOLD = { 0.93, 0.80, 0.50 }
local LIGHT = { 0.88, 0.88, 0.88 }
local DIM = { 0.62, 0.62, 0.70 }
local STAT = { 0.80, 0.76, 0.62 }

T.asked = {}       -- bu oturumda iletilen kalip anahtarlari
T.outbox = {}      -- kopru bosken gonderilecek: { k = tur, t = kalip }
T.outHead = 1
T.seenLinks = {}   -- bu oturumda bakilan esya baglantilari
T.seenLinkCount = 0
T.seenAbilities = {}
T.pendingCount = 0

local function Enabled()
    return not FY.settings or FY.settings.bilgiKutusu ~= false
end

local function Veri()
    local v = FY.G("FerideYoldas_Veri")
    return type(v) == "table" and v or nil
end

-- Kalibin Turkcesi (yoksa nil) ve anahtari.
function T.Lookup(tpl)
    local h = FY.Hash(tpl)
    local v = Veri()
    local k = v and v.kalip
    local tr = type(k) == "table" and k[h] or nil
    if type(tr) ~= "string" or tr == "" then tr = nil end
    return tr, h
end

local function Pending()
    local sv = FY.sv
    if not sv then return nil end
    if type(sv.cevrilecek) ~= "table" then sv.cevrilecek = {} end
    return sv.cevrilecek
end

-- Acilista: Turkcesi gelmis olanlari bekleyenlerden siler, kalanlari sayar.
function T.Prune()
    local p = Pending()
    if not p then return end
    local v = Veri()
    local k = v and type(v.kalip) == "table" and v.kalip or {}
    local n = 0
    for h, e in pairs(p) do
        if type(e) ~= "table" or type(e.t) ~= "string" or k[h] then
            p[h] = nil
        else
            n = n + 1
        end
    end
    T.pendingCount = n
end

-- Turkcesi olmayan kalibi kaydeder ve iletim kuyruguna koyar. hover: kopruden hemen gonderilecekler listesi
-- (bilgi kutusu acikken; toplu kuyrukta bekleyen kalip da one alinir).
local function Request(kind, tpl, h, hover)
    local st = T.asked[h]
    if st == "acil" or (st and not hover) then return end
    T.asked[h] = hover and "acil" or "kuyruk"
    local p = Pending()
    if not st and p and not p[h] and T.pendingCount < T.MAX_PENDING then
        p[h] = { k = kind, t = tpl }
        T.pendingCount = T.pendingCount + 1
    end
    if hover then
        hover[#hover + 1] = { k = kind, t = tpl }
    elseif T.SCAN_OVER_BRIDGE then
        T.outbox[#T.outbox + 1] = { k = kind, t = tpl }
    end
end

-- Bir girdi listesini Turkceler; eksikleri ister. Donus: { { role, text } ... }, eksik sayisi.
-- Ozellik satirlarinda (parts) cevirisi henuz gelmemis kisa ad Ingilizcesiyle yazilir.
function T.Translate(kind, entries, hover)
    local out, missing = {}, 0
    for _, e in ipairs(entries) do
        if e.parts then
            local pieces = {}
            for _, p in ipairs(e.parts) do
                if p.tpl then
                    local tr, h = T.Lookup(p.tpl)
                    if not tr then
                        missing = missing + 1
                        Request(kind, p.tpl, h, hover)
                    end
                    pieces[#pieces + 1] = (p.label or "") .. FY.Fill(tr or p.tpl, p.vals, "ffffff")
                elseif p.text then
                    pieces[#pieces + 1] = p.text
                end
            end
            if #pieces > 0 then out[#out + 1] = { role = e.role, text = table.concat(pieces, "  ·  ") } end
        else
            local tr, h = T.Lookup(e.tpl)
            if tr then
                out[#out + 1] = { role = e.role, text = FY.Fill(tr, e.vals, "ffffff") }
            else
                missing = missing + 1
                Request(kind, e.tpl, h, hover)
            end
        end
    end
    return out, missing
end

local function SendHover(hover)
    if #hover == 0 or not Bridge.active then return end
    local msg = { t = "tr", h = true }
    for _, e in ipairs(hover) do
        msg[e.k] = msg[e.k] or {}
        table.insert(msg[e.k], e.t)
    end
    Bridge.Send(msg, "high")
end

---------------------------------------------------------------- bilgi kutusuna yazma

local function Line(tooltip, text, font, color)
    text = FY.Display(text)
    tooltip:AddLine(text, font, color[1], color[2], color[3], CENTER, MODIFY_TEXT_TYPE_NONE, TEXT_ALIGN_CENTER, true)
end

local NOTE_WAIT = "(Türkçesi hazırlanıyor...)"
local NOTE_SOME = "(Bazı bölümlerin Türkçesi hazırlanıyor...)"

-- Bilgi kutusunun sonuna Turkce bolumu ekler.
function T.Append(tooltip, kind, entries)
    if not Enabled() or type(tooltip) ~= "userdata" and type(tooltip) ~= "table" then return end
    if #entries == 0 then return end
    local hover = {}
    local lines, missing = T.Translate(kind, entries, hover)
    SendHover(hover)
    local divider = FY.G("ZO_Tooltip_AddDivider")
    if type(divider) == "function" then FY.Call(divider, tooltip) end
    for _, l in ipairs(lines) do
        if l.role == "ad" or l.role == "set" or l.role == "efsun_ad" or l.role == "ozellik_ad" then
            Line(tooltip, l.text, "ZoFontGameBold", GOLD)
        elseif l.role == "bilgi" or l.role == "cp_bonus" then
            Line(tooltip, l.text, "ZoFontGame", STAT)
        elseif l.role == "hikaye" then
            Line(tooltip, l.text, "ZoFontGameSmall", DIM)
        elseif l.role == "yeni" then
            Line(tooltip, "- " .. l.text, "ZoFontGame", LIGHT)
        else
            Line(tooltip, l.text, "ZoFontGame", LIGHT)
        end
    end
    if missing > 0 then
        Line(tooltip, #lines == 0 and NOTE_WAIT or NOTE_SOME, "ZoFontGameSmall", DIM)
    end
end

-- bag/slot biliniyorsa (canta, giyilen) durum satirinda takas suresi de yazilir
local function ItemLink(tooltip, link, bag, slot)
    link = FY.Str(link)
    if link == "" then return end
    T.Append(tooltip, "esya", Collect.ItemEntries(link, { status = true, bag = bag, slot = slot }))
end

local function Ability(tooltip, abilityId, rank)
    T.Append(tooltip, "yetenek", Collect.AbilityEntries(abilityId, rank))
end

local function SkillLine(tooltip, skillLineId)
    T.Append(tooltip, "yetenek", Collect.SkillLineEntries(skillLineId))
end

local function Champion(tooltip, championSkillId, pendingPoints)
    T.Append(tooltip, "yetenek", Collect.ChampionEntries(championSkillId, pendingPoints))
end

local function Hook(tooltip, method, fn)
    local hook = FY.G("ZO_PostHook")
    if (type(tooltip) ~= "userdata" and type(tooltip) ~= "table") or type(hook) ~= "function" then return false end
    local ok, existing = pcall(function() return tooltip[method] end)
    if not ok or type(existing) ~= "function" then return false end
    -- kanca hatasi oyunun bilgi kutusunu asla bozmasin: her sey FY.Call icinde
    return (pcall(hook, tooltip, method, function(self, ...)
        FY.Call(fn, self, ...)
    end))
end

local function HookItems(tooltip)
    local Api = FY.Api
    local style = function() return FY.G("LINK_STYLE_DEFAULT") end
    Hook(tooltip, "SetLink", function(self, link) ItemLink(self, link) end)
    Hook(tooltip, "SetBagItem", function(self, bag, slot)
        ItemLink(self, Api("GetItemLink", bag, slot, style()), bag, slot)
    end)
    Hook(tooltip, "SetWornItem", function(self, equipSlot, bag)
        bag = bag or FY.G("BAG_WORN")
        ItemLink(self, Api("GetItemLink", bag, equipSlot, style()), bag, equipSlot)
    end)
    Hook(tooltip, "SetLootItem", function(self, lootId) ItemLink(self, Api("GetLootItemLink", lootId, style())) end)
    Hook(tooltip, "SetStoreItem", function(self, index) ItemLink(self, Api("GetStoreItemLink", index, style())) end)
    Hook(tooltip, "SetBuybackItem", function(self, index) ItemLink(self, Api("GetBuybackItemLink", index, style())) end)
    Hook(tooltip, "SetTradingHouseItem", function(self, index)
        ItemLink(self, Api("GetTradingHouseSearchResultItemLink", index, style()))
    end)
    Hook(tooltip, "SetTradingHouseListing", function(self, index)
        ItemLink(self, Api("GetTradingHouseListingItemLink", index, style()))
    end)
    Hook(tooltip, "SetAttachedMailItem", function(self, mailId, slot)
        ItemLink(self, Api("GetAttachedItemLink", mailId, slot, style()))
    end)
    Hook(tooltip, "SetQuestReward", function(self, index) ItemLink(self, Api("GetQuestRewardItemLink", index, style())) end)
    -- set koleksiyonu penceresi
    Hook(tooltip, "SetItemSetCollectionPieceLink", function(self, link) ItemLink(self, link) end)
end

local function MorphAbilityId(skillType, lineIndex, skillIndex, morphSlot, overrideAbilityId)
    if type(overrideAbilityId) == "number" and overrideAbilityId > 0 then return overrideAbilityId end
    local pid = FY.Api("GetProgressionSkillProgressionId", skillType, lineIndex, skillIndex)
    if not pid then return nil end
    return FY.Api("GetProgressionSkillMorphSlotAbilityId", pid, morphSlot)
end

local function HookSkills(tooltip)
    local Api = FY.Api
    -- SetActiveSkill(skillType, lineIndex, skillIndex, morphSlot, isPurchased, isAdvised, isBadMorph,
    --                numSkillPoints, showCost, showUpgrade, showAdvised, showBadMorph, overrideRank, overrideAbilityId)
    Hook(tooltip, "SetActiveSkill", function(self, st, ln, sk, morphSlot, ...)
        local overrideRank, overrideAbilityId = select(9, ...)
        Ability(self, MorphAbilityId(st, ln, sk, morphSlot, overrideAbilityId), overrideRank)
    end)
    Hook(tooltip, "SetPassiveSkill", function(self, st, ln, sk, rank)
        local id = Api("GetSpecificSkillAbilityInfo", st, ln, sk, 0, rank or 1)
        Ability(self, id)
    end)
    Hook(tooltip, "SetAbilityId", function(self, abilityId) Ability(self, abilityId) end)
    Hook(tooltip, "SetSkillLineById", function(self, skillLineId) SkillLine(self, skillLineId) end)
end

local function HookActionBar(tooltip)
    Hook(tooltip, "SetAction", function(self, slot, hotbar)
        if FY.Api("GetSlotType", slot, hotbar) ~= FY.G("ACTION_TYPE_ABILITY") then return end
        Ability(self, FY.Api("GetSlotBoundId", slot, hotbar))
    end)
    Hook(tooltip, "SetAbilityId", function(self, abilityId) Ability(self, abilityId) end)
end

---------------------------------------------------------------- karsilastirma kutulari (giyilen esya)
-- Cantadaki esyanin yaninda acilan ComparativeTooltip1/2'yi oyun kendisi doldurur (eklentinin Set* kancalari
-- calismaz). Doldururken hangi yuvadaki esyayi gosterdigini OnAddGameData ile bildirir:
-- (TOOLTIP_GAME_DATA_EQUIPPED_INFO, equipSlot, actorCategory) - esoui publicallingames/tooltip/tooltip.lua.
-- ItemTooltip:ShowComparativeTooltips() bitince (esoui inventoryslot.lua) gorunen kutulara Turkce eklenir.
T.compareSlot = {}

local function Comparatives()
    local out = {}
    for i = 1, 2 do
        local ct = FY.G("ComparativeTooltip" .. i)
        if ct ~= nil then out[#out + 1] = ct end
    end
    return out
end

local function OnCompareData(control, gameDataType, equipSlot, actorCategory)
    local equipped = FY.G("TOOLTIP_GAME_DATA_EQUIPPED_INFO")
    if equipped ~= nil and gameDataType == equipped and type(equipSlot) == "number" then
        T.compareSlot[control] = { slot = equipSlot, actor = actorCategory }
    end
end

function T.AppendComparatives()
    for _, ct in ipairs(Comparatives()) do
        local info = T.compareSlot[ct]
        T.compareSlot[ct] = nil
        local ok, hidden = pcall(function() return ct:IsHidden() end)
        if info and ok and hidden == false then
            local bag = info.actor ~= nil and FY.Api("GetWornBagForGameplayActorCategory", info.actor) or nil
            bag = bag or FY.G("BAG_WORN")
            ItemLink(ct, FY.Api("GetItemLink", bag, info.slot, FY.G("LINK_STYLE_DEFAULT")), bag, info.slot)
        end
    end
end

local function HookComparatives()
    local hook = FY.G("ZO_PostHookHandler")
    if type(hook) ~= "function" then return end
    for _, ct in ipairs(Comparatives()) do
        -- oyunun kendi isleyicisi once calisir; kanca hatasi kutuyu bozmasin
        pcall(hook, ct, "OnAddGameData", function(...) FY.Call(OnCompareData, ...) end)
    end
    Hook(FY.G("ItemTooltip"), "ShowComparativeTooltips", function() T.AppendComparatives() end)
end

function T.InstallHooks()
    if T.hooked then return end
    T.hooked = true
    HookItems(FY.G("ItemTooltip"))
    HookItems(FY.G("PopupTooltip"))
    HookComparatives()
    HookSkills(FY.G("SkillTooltip"))
    HookActionBar(FY.G("AbilityTooltip"))
    -- sampiyon puani yildizlari ve CP cubugu (oyun ChampionSkillTooltip:SetChampionSkill kullanir)
    Hook(FY.G("ChampionSkillTooltip"), "SetChampionSkill", function(self, id, pendingPoints)
        Champion(self, id, pendingPoints)
    end)
end

---------------------------------------------------------------- karakterin yetenek ve esyalarini tarama

-- Bir esyanin/yetenegin Turkcesi olmayan kaliplarini iletim kuyruguna ekler.
local function CheckEntries(kind, entries)
    local function check(tpl)
        local tr, h = T.Lookup(tpl)
        if not tr then Request(kind, tpl, h) end
    end
    for _, e in ipairs(entries) do
        if e.parts then
            for _, p in ipairs(e.parts) do
                if p.tpl then check(p.tpl) end
            end
        elseif e.tpl then
            check(e.tpl)
        end
    end
end

function T.CheckLink(link)
    link = FY.Str(link)
    if link == "" or T.seenLinks[link] then return end
    if T.seenLinkCount < 6000 then
        T.seenLinks[link] = true
        T.seenLinkCount = T.seenLinkCount + 1
    end
    CheckEntries("esya", Collect.ItemEntries(link))
end

local function BagWork(work, bagName)
    local bag = FY.G(bagName)
    if bag == nil then return end
    local style = FY.G("LINK_STYLE_DEFAULT")
    for slot = 0, (tonumber(FY.Api("GetBagSize", bag)) or 0) - 1 do
        work[#work + 1] = function()
            T.CheckLink(FY.Api("GetItemLink", bag, slot, style))
        end
    end
end

-- Tarama is listesi: giyilenler, satin alinmis yetenekler, sampiyon puanlari, canta, kalan yetenekler, banka,
-- sonra koleksiyondaki tum setler (adlari ve bonuslari onceden cevrilsin).
function T.BuildScan()
    local work = {}
    BagWork(work, "BAG_WORN")
    local ids, lines = Collect.SkillAbilityIds()
    work[#work + 1] = function()
        for _, lineId in ipairs(lines) do CheckEntries("yetenek", Collect.SkillLineEntries(lineId)) end
    end
    for pass = 1, 2 do
        for _, a in ipairs(ids) do
            if (pass == 1) == a.bought and not T.seenAbilities[a.id] then
                work[#work + 1] = function()
                    T.seenAbilities[a.id] = true
                    CheckEntries("yetenek", Collect.AbilityEntries(a.id))
                end
            end
        end
        if pass == 1 then
            for _, cp in ipairs(Collect.ChampionSkillIds()) do
                work[#work + 1] = function() CheckEntries("yetenek", Collect.ChampionEntries(cp, 0)) end
            end
            BagWork(work, "BAG_BACKPACK")
        end
    end
    BagWork(work, "BAG_BANK")
    BagWork(work, "BAG_SUBSCRIBER_BANK")
    work[#work + 1] = function()
        -- setler en sonda ve ayri adimlarda (her adimda bir set)
        local links = Collect.SetPieceLinks()
        local s = T.scan
        if not s then return end
        for i = #links, 1, -1 do
            local link = links[i]
            table.insert(s.work, s.pos, function() T.CheckLink(link) end)
        end
    end
    return work
end

local scanName = "FerideYoldasTarama"

function T.StopScan()
    T.scan = nil
    local em = FY.G("EVENT_MANAGER")
    if em then em:UnregisterForUpdate(scanName) end
end

function T.Step()
    local s = T.scan
    if not s then return T.StopScan() end
    for _ = 1, T.TICK_WORK do
        local fn = s.work[s.pos]
        if not fn then
            T.scanned = (T.scanned or 0) + 1
            return T.StopScan()
        end
        s.pos = s.pos + 1
        FY.Call(fn)
    end
end

-- Taramayi baslatir (oyunu takili birakmamak icin her adimda az is).
function T.StartScan()
    if not Enabled() then return false end
    local em = FY.G("EVENT_MANAGER")
    if not em then return false end
    local ok, work = pcall(T.BuildScan)
    if not ok then
        FY.lastError = "tarama: " .. tostring(work)
        FY.errorCount = (FY.errorCount or 0) + 1
        return false
    end
    T.scan = { work = work, pos = 1 }
    em:UnregisterForUpdate(scanName)
    em:RegisterForUpdate(scanName, T.TICK_MS, function() FY.Call(T.Step) end)
    return true
end

function T.QueueScan(delayMs)
    FY.Debounce("tarama", delayMs or 4000, T.StartScan)
end

-- Kopru bosken: bekleyen kaliplardan bir parca gonderir. Gonderdiyse true.
function T.SendChunk()
    if not Enabled() or not Bridge.active then return false end
    local box = T.outbox
    if T.outHead > #box then
        if #box > 0 then
            T.outbox, T.outHead = {}, 1
        end
        return false
    end
    local msg, size = { t = "tr" }, 0
    while T.outHead <= #box do
        local e = box[T.outHead]
        if size > 0 and size + #e.t > T.CHUNK_BYTES then break end
        msg[e.k] = msg[e.k] or {}
        table.insert(msg[e.k], e.t)
        size = size + #e.t + 4
        T.outHead = T.outHead + 1
    end
    return Bridge.Send(msg, "low")
end

function T.OutboxLeft()
    return #T.outbox - T.outHead + 1
end

function T.Init()
    T.Prune()
    T.InstallHooks()
end
