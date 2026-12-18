-- Feride Yoldas: oyun verisini toplar (gorev gunlugu, bolge, oyuncu, konusmalar).
-- Tum API cagrilari FY.Api/FY.Call ile korumali: bir API degisirse yalniz o alan bos kalir.

local FY = FerideYoldas
local Collect = {}
FY.Collect = Collect

local Api, Clean, Str = FY.Api, FY.Clean, FY.Str

function Collect.Player()
    local alliance = Api("GetUnitAlliance", "player")
    return {
        t = "player",
        name = Clean(Api("GetUnitName", "player")),
        level = Api("GetUnitLevel", "player") or 0,
        cp = Api("GetUnitChampionPoints", "player") or 0,
        class = Clean(Api("GetUnitClass", "player")),
        race = Clean(Api("GetUnitRace", "player")),
        alliance = alliance and Clean(Api("GetAllianceName", alliance)) or "",
    }
end

function Collect.Zone()
    local zoneIndex = Api("GetUnitZoneIndex", "player")
    local zoneId = zoneIndex and Api("GetZoneId", zoneIndex) or nil
    return {
        t = "zone",
        zone = Clean(Api("GetUnitZone", "player")),
        sub = Clean(Api("GetPlayerLocationName")),
        map = Clean(Api("GetMapName")),
        id = zoneId or 0,
    }
end

-- Gecerli gorev gunlugu indeksleri (indeksler arada bosluklu olabilir).
function Collect.QuestIndices()
    local list = {}
    local maxQ = FY.G("MAX_JOURNAL_QUESTS") or 25
    local isValid = FY.G("IsValidQuestIndex")
    if type(isValid) == "function" then
        for i = 1, maxQ do
            if FY.Call(isValid, i) then list[#list + 1] = i end
        end
    else
        local n = Api("GetNumJournalQuests") or 0
        for i = 1, n do list[#list + 1] = i end
    end
    return list
end

function Collect.IsFocused(i)
    local trackType = FY.G("TRACK_TYPE_QUEST")
    if trackType == nil then return false end
    return Api("GetTrackedIsAssisted", trackType, i) == true
end

-- Odaktaki (izlenen/yardimli) gorevin gunluk indeksi ya da nil.
function Collect.FocusedIndex()
    for _, i in ipairs(Collect.QuestIndices()) do
        if Collect.IsFocused(i) then return i end
    end
    local mgr = FY.G("QUEST_JOURNAL_MANAGER")
    if type(mgr) == "table" and type(mgr.GetFocusedQuestIndex) == "function" then
        local idx = FY.Call(mgr.GetFocusedQuestIndex, mgr)
        if type(idx) == "number" then return idx end
    end
    return nil
end

local function StepVisible(visibility)
    local hidden = FY.G("QUEST_STEP_VISIBILITY_HIDDEN")
    return hidden == nil or visibility ~= hidden
end

-- Tek bir gorevin tum bilgisi.
function Collect.Quest(i)
    local name, bg, stepText, stepType, trackerText, isComplete, tracked, level, pushed, questType =
        Api("GetJournalQuestInfo", i)
    if not name or name == "" then return nil end
    local q = {
        t = "quest",
        i = i,
        name = name,
        bg = Str(bg),
        step = Str(stepText),
        track = Str(trackerText),
        done = isComplete == true,
        level = level or 0,
        qtype = questType or 0,
        rep = Api("GetJournalQuestRepeatType", i) or 0,
        zone = Clean((Api("GetJournalQuestLocationInfo", i))),
        focus = Collect.IsFocused(i),
        steps = {},
    }
    local nSteps = Api("GetJournalQuestNumSteps", i) or 0
    for s = 1, nSteps do
        local sText, visibility, sType, override, nConds = Api("GetJournalQuestStepInfo", i, s)
        if StepVisible(visibility) then
            local st = { text = Str(sText), over = Str(override), vis = visibility or 0, c = {} }
            for c = 1, (nConds or 0) do
                local cText, cur, max, isFail, isDone, _, isVisible = Api("GetJournalQuestConditionInfo", i, s, c)
                if cText and cText ~= "" and isVisible ~= false then
                    st.c[#st.c + 1] = { t = cText, n = cur or 0, m = max or 0, ok = isDone == true, f = isFail == true }
                end
            end
            if st.text ~= "" or st.over ~= "" or #st.c > 0 then
                q.steps[#q.steps + 1] = st
            end
        end
    end
    return q
end

function Collect.AllQuests()
    local all = {}
    for _, i in ipairs(Collect.QuestIndices()) do
        local q = Collect.Quest(i)
        if q then all[#all + 1] = q end
    end
    return all
end

-- Gorev listesi ozeti (hangi gorevler var, hangisi odakta).
function Collect.QuestList(all)
    local list = {}
    local focus = 0
    for _, q in ipairs(all or Collect.AllQuests()) do
        list[#list + 1] = { i = q.i, name = q.name }
        if q.focus then focus = q.i end
    end
    return { t = "quests", list = list, focus = focus }
end

-- NPC konusmasi: secenekleri ile birlikte.
function Collect.Chatter(kind, bodyText, optionCount)
    local d = {
        t = "dialog",
        kind = kind,
        npc = Clean(Api("GetUnitName", "interact")),
        cap = Clean(Api("GetUnitCaption", "interact")),
        text = Str(bodyText),
        opts = {},
        zaman = FY.Stamp(),
    }
    for o = 1, (optionCount or 0) do
        local s, otype, _, important, chosen = Api("GetChatterOption", o)
        if s and s ~= "" then
            d.opts[#d.opts + 1] = { t = s, ty = otype or 0, imp = important == true, ch = chosen == true }
        end
    end
    return d
end

function Collect.QuestOffer()
    local dialog, response = Api("GetOfferedQuestInfo")
    local _, farewell = Api("GetChatterFarewell")
    local d = Collect.Chatter("offer", dialog, 0)
    if response and response ~= "" then d.opts[#d.opts + 1] = { t = response, ty = "kabul" } end
    if farewell and farewell ~= "" then d.opts[#d.opts + 1] = { t = farewell, ty = "veda" } end
    return d
end

function Collect.QuestEnding(journalIndex)
    local _, endDialog, confirm, decline = Api("GetJournalQuestEnding", journalIndex)
    local d = Collect.Chatter("complete", endDialog, 0)
    d.quest = Str(Api("GetJournalQuestName", journalIndex))
    if confirm and confirm ~= "" then d.opts[#d.opts + 1] = { t = confirm, ty = "tamamla" } end
    if decline and decline ~= "" then d.opts[#d.opts + 1] = { t = decline, ty = "veda" } end
    return d
end

---------------------------------------------------------------- yetenek ve esya metinleri
-- Her metin bir "girdi" olur: { role = "ad"|"aciklama"|..., tpl = ceviri kalibi, vals = sayilar }.
-- Turkcesi kalip uzerinden bulunur (FY.Template), sayilar oyunda yerine konur (FY.Fill).
-- Ozellik satirlari (tur, zirh, seviye, menzil, maliyet...) { role = "bilgi", parts = { ... } } olur: parcalar
-- ya hazir Turkce ({ text = }) ya da cevrilecek kisa adlardir ({ label =, tpl =, vals = }).

-- Oyunun sabit adlari -> Turkce. Sabitler oyunda sayidir; degerleri adlarindan bulunur (FY.G). Oyunun yeni
-- surumunde olmayan sabit atlanir; tabloda olmayan deger Ingilizce adiyla modele cevirtilir.
local TR_NAMES = {
    EQUIP_TYPE = {
        HEAD = "Baş", NECK = "Kolye", CHEST = "Göğüs", SHOULDERS = "Omuz", MAIN_HAND = "Ana el", OFF_HAND = "Yan el",
        WAIST = "Bel", LEGS = "Bacak", FEET = "Ayak", COSTUME = "Kostüm", RING = "Yüzük", HAND = "Eller",
        ONE_HAND = "Tek el", TWO_HAND = "İki el", POISON = "Zehir",
    },
    ARMORTYPE = { LIGHT = "Hafif zırh", MEDIUM = "Orta zırh", HEAVY = "Ağır zırh" },
    WEAPONTYPE = {
        AXE = "Balta", HAMMER = "Gürz", SWORD = "Kılıç", TWO_HANDED_SWORD = "Büyük kılıç",
        TWO_HANDED_AXE = "Savaş baltası", TWO_HANDED_HAMMER = "Savaş çekici", DAGGER = "Hançer", BOW = "Yay",
        FIRE_STAFF = "Ateş asası", FROST_STAFF = "Buz asası", LIGHTNING_STAFF = "Şimşek asası",
        HEALING_STAFF = "İyileştirme asası", SHIELD = "Kalkan", RUNE = "Rün",
    },
    ITEM_DISPLAY_QUALITY = {
        TRASH = "Çöp", NORMAL = "Sıradan", MAGIC = "İyi", ARCANE = "Üstün", ARTIFACT = "Destansı",
        LEGENDARY = "Efsanevi", MYTHIC_OVERRIDE = "Mitik",
    },
    ITEMTYPE = {
        ADDITIVE = "Katkı maddesi", ARMOR = "Zırh", ARMOR_BOOSTER = "Zırh geliştirme malzemesi",
        ARMOR_TRAIT = "Zırh özellik taşı", AVA_REPAIR = "Kale onarım kiti",
        BLACKSMITHING_BOOSTER = "Demircilik geliştirme malzemesi", BLACKSMITHING_MATERIAL = "Demircilik malzemesi",
        BLACKSMITHING_RAW_MATERIAL = "Ham demircilik malzemesi", CLOTHIER_BOOSTER = "Terzilik geliştirme malzemesi",
        CLOTHIER_MATERIAL = "Terzilik malzemesi", CLOTHIER_RAW_MATERIAL = "Ham terzilik malzemesi",
        COLLECTIBLE = "Koleksiyon eşyası", CONSUMABLE_ABILITY = "Kullanılınca yetenek veren eşya",
        CONTAINER = "Kutu", CONTAINER_CURRENCY = "Para kesesi", CONTAINER_STACKABLE = "Kutu", COSTUME = "Kostüm",
        CRAFTED_ABILITY = "Grimuar", CRAFTED_ABILITY_SCRIPT = "Yetenek yazısı", CROWN_ITEM = "Taç eşyası",
        CROWN_REPAIR = "Taç onarım kiti", DISGUISE = "Kılık", DRINK = "İçecek", DYE_STAMP = "Boya damgası",
        ENCHANTING_RUNE_ASPECT = "Nitelik rünü", ENCHANTING_RUNE_ESSENCE = "Öz rünü",
        ENCHANTING_RUNE_POTENCY = "Güç rünü", ENCHANTMENT_BOOSTER = "Efsun geliştirme malzemesi", FISH = "Balık",
        FLAVORING = "Tatlandırıcı", FOOD = "Yiyecek", FURNISHING = "Mobilya", FURNISHING_MATERIAL = "Mobilya malzemesi",
        GLYPH_ARMOR = "Zırh glifi", GLYPH_JEWELRY = "Takı glifi", GLYPH_WEAPON = "Silah glifi",
        GROUP_REPAIR = "Grup onarım kiti", INGREDIENT = "Yemek malzemesi",
        JEWELRYCRAFTING_BOOSTER = "Kuyumculuk geliştirme malzemesi", JEWELRYCRAFTING_MATERIAL = "Kuyumculuk malzemesi",
        JEWELRYCRAFTING_RAW_BOOSTER = "Ham kuyumculuk geliştirme malzemesi",
        JEWELRYCRAFTING_RAW_MATERIAL = "Ham kuyumculuk malzemesi", JEWELRY_RAW_TRAIT = "Ham takı özellik taşı",
        JEWELRY_TRAIT = "Takı özellik taşı", LOCKPICK = "Maymuncuk", LURE = "Yem", MASTER_WRIT = "Usta siparişi",
        MOUNT = "Binek", POISON = "Zehir", POISON_BASE = "Zehir tabanı", POTION = "İksir", POTION_BASE = "İksir tabanı",
        RACIAL_STYLE_MOTIF = "Stil kitabı", RAW_MATERIAL = "Ham malzeme", REAGENT = "Simya bitkisi",
        RECALL_STONE = "Dönüş taşı", RECIPE = "Tarif", SCRIBING_INK = "Yazı mürekkebi", SIEGE = "Kuşatma silahı",
        SOUL_GEM = "Ruh taşı", SPICE = "Baharat", STYLE_MATERIAL = "Stil malzemesi", TABARD = "Lonca tabardı",
        TOOL = "Alet", TRASH = "Çöp", TREASURE = "Hazine", TROPHY = "Ganimet", WEAPON = "Silah",
        WEAPON_BOOSTER = "Silah geliştirme malzemesi", WEAPON_TRAIT = "Silah özellik taşı",
        WOODWORKING_BOOSTER = "Ağaç işçiliği geliştirme malzemesi", WOODWORKING_MATERIAL = "Ağaç işçiliği malzemesi",
        WOODWORKING_RAW_MATERIAL = "Ham ağaç işçiliği malzemesi",
    },
    COMBAT_MECHANIC_FLAGS = {
        MAGICKA = "Magicka", STAMINA = "Stamina", HEALTH = "Can", ULTIMATE = "Ultimate", WEREWOLF = "Kurt adam gücü",
        DAEDRIC = "Daedrik güç", MOUNT_STAMINA = "Binek staminası",
    },
}

-- Ozellik (trait) adlari: ITEM_TRAIT_TYPE_<ARMOR|WEAPON|JEWELRY>_<AD>
local TRAIT_NAMES = {
    STURDY = "Sağlam", IMPENETRABLE = "Delinmez", REINFORCED = "Takviyeli", WELL_FITTED = "Tam oturan",
    TRAINING = "Eğitim", INFUSED = "Aşılanmış", PROSPEROUS = "Canlandırıcı", DIVINES = "İlahi",
    NIRNHONED = "Nirn bilenmiş", ORNATE = "Süslü", INTRICATE = "İnce işlemeli", POWERED = "Güçlü", CHARGED = "Yüklü",
    PRECISE = "İsabetli", DEFENDING = "Savunmacı", SHARPENED = "Bilenmiş", DECISIVE = "Kararlı", ARCANE = "Gizemli",
    HEALTHY = "Sağlıklı", ROBUST = "Gürbüz", TRIUNE = "Üçlü", PROTECTIVE = "Koruyucu", SWIFT = "Çevik",
    HARMONY = "Uyum", BLOODTHIRSTY = "Kana susamış", AGGRESSIVE = "Saldırgan", AUGMENTED = "Güçlendirilmiş",
    BOLSTERED = "Destekli", FOCUSED = "Odaklı", PROLIFIC = "Verimli", QUICKENED = "Hızlandırılmış",
    SHATTERING = "Parçalayıcı", SOOTHING = "Yatıştırıcı", VIGOROUS = "Dinç",
}

-- Yetenek hedefleri (GetAbilityTargetDescription); digerleri modele cevirtilir.
local TARGETS = {
    Self = "Kendin", Area = "Alan", Enemy = "Düşman", Enemies = "Düşmanlar", Cone = "Koni", Ground = "Zemin",
    Ally = "Müttefik", Allies = "Müttefikler", Group = "Grup", Pet = "Evcil yaratık", Line = "Çizgi",
}

local nameMaps = {}

local function NameMap(prefix)
    local m = nameMaps[prefix]
    if m then return m end
    m = {}
    if prefix == "ITEM_TRAIT_TYPE" then
        for _, cat in ipairs({ "ARMOR", "WEAPON", "JEWELRY" }) do
            for key, tr in pairs(TRAIT_NAMES) do
                local v = FY.G("ITEM_TRAIT_TYPE_" .. cat .. "_" .. key)
                if v ~= nil then m[v] = tr end
            end
        end
    else
        for key, tr in pairs(TR_NAMES[prefix] or {}) do
            local v = FY.G(prefix .. "_" .. key)
            if v ~= nil then m[v] = tr end
        end
    end
    nameMaps[prefix] = m
    return m
end

local SI_PREFIX = {
    EQUIP_TYPE = "SI_EQUIPTYPE", ARMORTYPE = "SI_ARMORTYPE", WEAPONTYPE = "SI_WEAPONTYPE", ITEMTYPE = "SI_ITEMTYPE",
    ITEM_DISPLAY_QUALITY = "SI_ITEMQUALITY", ITEM_TRAIT_TYPE = "SI_ITEMTRAITTYPE",
    COMBAT_MECHANIC_FLAGS = "SI_COMBATMECHANICFLAGS",
}

local function White(s)
    return "|cffffff" .. s .. "|r"
end

-- 2772 -> "2772", 1.5 -> "1,5"
local function Num(n)
    n = tonumber(n) or 0
    if n == math.floor(n) then return string.format("%d", n) end
    return (string.format("%.1f", n):gsub("%.", ","))
end

-- onda bir duyarlik: milisaniye -> saniye, santimetre -> metre
local function Sec(ms) return Num(math.floor((tonumber(ms) or 0) / 100 + 0.5) / 10) end
local function Meter(cm) return Num(math.floor((tonumber(cm) or 0) / 10 + 0.5) / 10) end

local function Seconds(ms) return White(Sec(ms)) .. " saniye" end
local function Meters(cm) return White(Meter(cm)) .. " metre" end

-- Sabitin Turkce adi parcasi; tabloda yoksa oyunun Ingilizce adi cevrilecek parca olur.
local function NamePart(parts, prefix, value, label)
    if value == nil or value == FY.G(prefix .. "_NONE") or value == FY.G(prefix .. "_INVALID") then return end
    local tr = NameMap(prefix)[value]
    if tr then
        parts[#parts + 1] = { text = (label or "") .. tr }
        return
    end
    local en = Clean(Api("GetString", SI_PREFIX[prefix], value))
    local tpl, vals = FY.Template(en)
    if tpl:find("%a") then parts[#parts + 1] = { label = label, tpl = tpl, vals = vals } end
end

local function Part(parts, text)
    parts[#parts + 1] = { text = text }
end

local function StatLine(list, parts)
    if #parts > 0 then list[#list + 1] = { role = "bilgi", parts = parts } end
end

local function Is(value, name)
    local c = FY.G(name)
    return value ~= nil and c ~= nil and value == c
end

-- Esya: tur satiri (Gogus · Agir zirh · Efsanevi) ve sayilar (Zirh 2772 · Seviye 50 · Sampiyon puani 160).
-- Tur satiri oyunun kendi bilgi kutusundaki gibi kurulur (esoui itemtooltips.lua).
local function ItemStats(list, link)
    local itemType = Api("GetItemLinkItemType", link)
    local equipType = Api("GetItemLinkEquipType", link)
    local weaponType = Api("GetItemLinkWeaponType", link)
    local hasWeaponType = weaponType ~= nil and not Is(weaponType, "WEAPONTYPE_NONE")
    local isWeapon = Is(itemType, "ITEMTYPE_WEAPON")
    local kind = {}
    if itemType ~= nil and not Is(itemType, "ITEMTYPE_NONE") and equipType ~= nil
            and not Is(equipType, "EQUIP_TYPE_INVALID") and (Is(itemType, "ITEMTYPE_ARMOR") or hasWeaponType) then
        if Is(itemType, "ITEMTYPE_ARMOR") and not hasWeaponType then
            NamePart(kind, "EQUIP_TYPE", equipType)
            NamePart(kind, "ARMORTYPE", Api("GetItemLinkArmorType", link))
        else
            NamePart(kind, "WEAPONTYPE", weaponType)
            NamePart(kind, "EQUIP_TYPE", equipType)
        end
    else
        NamePart(kind, "ITEMTYPE", itemType)
    end
    NamePart(kind, "ITEM_DISPLAY_QUALITY", Api("GetItemLinkDisplayQuality", link))
    -- stil (Celestial, Daggerfall Covenant...): adi modele cevirtilir
    local style = Api("GetItemLinkItemStyle", link)
    if type(style) == "number" and style > 0 and style ~= FY.G("ITEMSTYLE_NONE") then
        local tpl, vals = FY.Template(Clean(Api("GetItemStyleName", style)))
        if tpl:find("%a") then kind[#kind + 1] = { label = "Stil: ", tpl = tpl, vals = vals } end
    end
    StatLine(list, kind)
    local nums = {}
    local power = tonumber(Api("GetItemLinkWeaponPower", link)) or 0
    local armor = tonumber(Api("GetItemLinkArmorRating", link, false)) or 0
    local level = tonumber(Api("GetItemLinkRequiredLevel", link)) or 0
    local cp = tonumber(Api("GetItemLinkRequiredChampionPoints", link)) or 0
    if isWeapon and power > 0 then Part(nums, "Hasar " .. White(Num(power))) end
    if armor > 0 then Part(nums, "Zırh " .. White(Num(armor))) end
    if level > 0 then Part(nums, "Seviye " .. White(Num(level))) end
    if cp > 0 then Part(nums, "Şampiyon puanı " .. White(Num(cp))) end
    StatLine(list, nums)
end

local MECHANICS = { "MAGICKA", "STAMINA", "HEALTH", "ULTIMATE", "WEREWOLF", "DAEDRIC", "MOUNT_STAMINA" }

local function HasFlag(mask, flag)
    mask, flag = tonumber(mask), tonumber(flag)
    if not mask or not flag or flag <= 0 then return false end
    return math.floor(mask / flag) % 2 == 1
end

local function MechanicName(flag)
    local parts = {}
    NamePart(parts, "COMBAT_MECHANIC_FLAGS", flag)
    local p = parts[1]
    if p and p.text then return p.text end
    return p and FY.Fill(p.tpl, p.vals) or ""
end

-- Yetenek: kullanim suresi, hedef, menzil, alan, sure, bekleme, maliyet (oyunun kendi bilgi kutusundaki sirayla).
local function AbilityStats(list, id, rank)
    local who = "player"
    local parts = {}
    local channeled, castMs = Api("GetAbilityCastInfo", id, rank, who)
    if channeled ~= nil and castMs ~= nil then
        local label = channeled and "Kanallama süresi: " or "Kullanım süresi: "
        Part(parts, label .. ((tonumber(castMs) or 0) > 0 and Seconds(castMs) or "Anında"))
    end
    local target = Clean(Api("GetAbilityTargetDescription", id, rank, who))
    if target ~= "" then
        if TARGETS[target] then
            Part(parts, "Hedef: " .. TARGETS[target])
        else
            local tpl, vals = FY.Template(target)
            if tpl:find("%a") then parts[#parts + 1] = { label = "Hedef: ", tpl = tpl, vals = vals } end
        end
    end
    local minR, maxR = Api("GetAbilityRange", id, rank, who)
    minR, maxR = tonumber(minR) or 0, tonumber(maxR) or 0
    if maxR > 0 then
        Part(parts, "Menzil: " .. (minR > 0 and (White(Meter(minR)) .. "-") or "") .. Meters(maxR))
    end
    local radius = tonumber(Api("GetAbilityRadius", id, rank, who)) or 0
    if radius > 0 then
        local angle = tonumber(Api("GetAbilityAngleDistance", id)) or 0
        if angle > 0 then
            Part(parts, "Alan: " .. White(Meter(radius)) .. " x " .. Meters(angle * 2))
        else
            Part(parts, "Yarıçap: " .. Meters(radius))
        end
    end
    local toggled = Api("IsAbilityDurationToggled", id, who)
    if toggled then
        Part(parts, "Süre: Açılıp kapatılır")
    elseif toggled == false then
        local d = tonumber(Api("GetAbilityDuration", id, rank, who)) or 0
        if d > 0 then Part(parts, "Süre: " .. Seconds(d)) end
    end
    local cd = tonumber(Api("GetAbilityCooldown", id, who)) or 0
    if cd > 0 then Part(parts, "Bekleme süresi: " .. Seconds(cd)) end
    local costId = Api("GetCurrentChainedAbility", id, who)
    if type(costId) ~= "number" or costId <= 0 then costId = id end
    local base, flags, perTick = Api("GetAbilityBaseCostInfo", costId, rank, who)
    if (tonumber(base) or 0) > 0 and flags ~= nil then
        local freq = perTick and tonumber(Api("GetAbilityFrequencyMS", costId, who)) or 0
        for _, key in ipairs(MECHANICS) do
            local flag = FY.G("COMBAT_MECHANIC_FLAGS_" .. key)
            if HasFlag(flags, flag) then
                local cost
                if perTick then
                    cost = Api("GetAbilityCostPerTick", costId, flag, rank)
                else
                    cost = Api("GetAbilityCost", costId, flag, rank, who)
                end
                cost = tonumber(cost) or 0
                if cost > 0 then
                    local text = "Maliyet: " .. White(Num(cost)) .. " " .. MechanicName(flag)
                    if perTick and freq > 0 then text = text .. " / " .. Seconds(freq) end
                    Part(parts, text)
                end
            end
        end
    end
    for i = 1, #parts, 3 do -- satir basina en fazla uc bilgi
        local line = {}
        for j = i, math.min(i + 2, #parts) do line[#line + 1] = parts[j] end
        StatLine(list, line)
    end
end

local function Entry(list, role, text)
    text = Str(text)
    if text == "" then return end
    local tpl, vals = FY.Template(text)
    if not tpl:find("%a") then return end -- harf yoksa cevrilecek bir sey yok
    list[#list + 1] = { role = role, tpl = tpl, vals = vals }
end

-- 7020 saniye -> "1 sa 57 dk"
local function Duration(secs)
    secs = tonumber(secs) or 0
    local h, m = math.floor(secs / 3600), math.floor((secs % 3600) / 60)
    if h > 0 then return h .. " sa " .. m .. " dk" end
    if m > 0 then return m .. " dk" end
    return "1 dk'dan az"
end

-- Oyunun bilgi kutusunun koselerindeki kisa yazilarin Turkcesi (Reconstructed, Bound, Not Collected, Bind to add
-- to your set collection, Tradable For / Eligible Players). Sabit metin: modele gitmez.
local function ItemStatus(list, link, bag, slot)
    local parts = {}
    if Api("IsItemLinkReconstructed", link) == true then Part(parts, "Yeniden yapılmış") end
    local bound = Api("IsItemLinkBound", link) == true
    if bound then Part(parts, "Bağlı") end
    if Api("IsItemLinkSetCollectionPiece", link) == true
            and Api("IsItemSetCollectionPieceUnlocked", Api("GetItemLinkItemId", link)) == false then
        Part(parts, bound and "Set koleksiyonunda yok" or "Set koleksiyonunda yok: bağlarsan eklenir")
    end
    if bag ~= nil and slot ~= nil and Api("IsItemBoPAndTradeable", bag, slot) == true then
        local secs = tonumber(Api("GetItemBoPTimeRemainingSeconds", bag, slot)) or 0
        if secs > 0 then Part(parts, "Takas süresi: " .. White(Duration(secs)) .. " (listedeki oyuncularla)") end
    end
    StatLine(list, parts)
end

-- Bir esyanin bilgi kutusundaki metinler: ad, tur ve sayilar, efsun, ozellik, kullanim, set ve bonuslari, hikaye.
-- opts.status: bilgi kutusu icin kisa durum satiri da (opts.bag/opts.slot biliniyorsa takas suresiyle).
function Collect.ItemEntries(link, opts)
    local list = {}
    link = Str(link)
    if link == "" then return list end
    local name = Clean(Api("GetItemLinkName", link))
    if name == "" then return list end -- esya baglantisi degil
    Entry(list, "ad", name)
    ItemStats(list, link)
    if type(opts) == "table" and opts.status then ItemStatus(list, link, opts.bag, opts.slot) end
    local _, enchantHeader, enchant = Api("GetItemLinkEnchantInfo", link)
    Entry(list, "efsun_ad", Clean(enchantHeader))
    Entry(list, "efsun", enchant)
    local traitType, trait = Api("GetItemLinkTraitInfo", link)
    local traitName = {}
    NamePart(traitName, "ITEM_TRAIT_TYPE", traitType, "Özellik: ")
    if #traitName > 0 then list[#list + 1] = { role = "ozellik_ad", parts = traitName } end
    Entry(list, "ozellik", trait)
    local hasUse, _, useText = Api("GetItemLinkOnUseAbilityInfo", link)
    if hasUse then Entry(list, "kullanim", useText) end
    local hasSet, setName, numBonuses = Api("GetItemLinkSetInfo", link, false)
    if hasSet then
        Entry(list, "set", Clean(setName))
        for b = 1, (tonumber(numBonuses) or 0) do
            local _, bonus = Api("GetItemLinkSetBonusInfo", link, false, b)
            Entry(list, "bonus", bonus)
        end
    end
    Entry(list, "hikaye", Api("GetItemLinkFlavorText", link))
    return list
end

-- Bir yetenegin bilgi kutusundaki metinler: ad, ozellikler, baslik, aciklama, bicim degisiminin yeni etkileri.
function Collect.AbilityEntries(abilityId, overrideRank)
    local list = {}
    if type(abilityId) ~= "number" or abilityId <= 0 then return list end
    local name = Clean(Api("GetAbilityName", abilityId))
    if name == "" then return list end
    Entry(list, "ad", name)
    AbilityStats(list, abilityId, overrideRank)
    Entry(list, "baslik", Api("GetAbilityDescriptionHeader", abilityId))
    Entry(list, "aciklama", Api("GetAbilityDescription", abilityId, overrideRank))
    local effects = { Api("GetAbilityNewEffectLines", abilityId) }
    for _, line in ipairs(effects) do
        Entry(list, "yeni", line)
    end
    return list
end

function Collect.SkillLineEntries(skillLineId)
    local list = {}
    if type(skillLineId) ~= "number" or skillLineId <= 0 then return list end
    Entry(list, "ad", Clean(Api("GetSkillLineNameById", skillLineId)))
    return list
end

-- Kesfedilmis yetenek hatlarindaki tum yetenek kimlikleri: aktiflerde temel + iki bicim degisimi,
-- pasiflerde her derece. Donus: { { id =, bought = }, ... }, { hat kimlikleri }.
function Collect.SkillAbilityIds()
    local ids, lines, seen = {}, {}, {}
    local function add(id, bought)
        if type(id) == "number" and id > 0 and not seen[id] then
            seen[id] = true
            ids[#ids + 1] = { id = id, bought = bought == true }
        end
    end
    local morphSlots = {}
    for _, name in ipairs({ "MORPH_SLOT_BASE", "MORPH_SLOT_MORPH_1", "MORPH_SLOT_MORPH_2" }) do
        local slot = FY.G(name)
        if slot ~= nil then morphSlots[#morphSlots + 1] = slot end
    end
    for st = 1, (tonumber(Api("GetNumSkillTypes")) or 0) do
        for ln = 1, (tonumber(Api("GetNumSkillLines", st)) or 0) do
            local _, _, _, discovered = Api("GetSkillLineDynamicInfo", st, ln)
            if discovered then
                local lineId = Api("GetSkillLineId", st, ln)
                if type(lineId) == "number" then lines[#lines + 1] = lineId end
                for sk = 1, (tonumber(Api("GetNumSkillAbilities", st, ln)) or 0) do
                    if not Api("IsCraftedAbilitySkill", st, ln, sk) then
                        local _, _, _, passive, _, purchased = Api("GetSkillAbilityInfo", st, ln, sk)
                        if passive then
                            for rank = 1, (tonumber(Api("GetNumPassiveSkillRanks", st, ln, sk)) or 1) do
                                add((Api("GetSpecificSkillAbilityInfo", st, ln, sk, 0, rank)), purchased)
                            end
                        else
                            local pid = Api("GetProgressionSkillProgressionId", st, ln, sk)
                            for _, slot in ipairs(morphSlots) do
                                if pid then add((Api("GetProgressionSkillMorphSlotAbilityId", pid, slot)), purchased) end
                            end
                        end
                    end
                end
            end
        end
    end
    return ids, lines
end

-- Sampiyon puani (CP) yildizinin bilgi kutusundaki metinler: ad, aciklama, su anki bonus.
function Collect.ChampionEntries(championSkillId, pendingPoints)
    local list = {}
    if type(championSkillId) ~= "number" or championSkillId <= 0 then return list end
    local name = Clean(Api("GetChampionSkillName", championSkillId))
    if name == "" then return list end
    local points = tonumber(pendingPoints) or 0
    Entry(list, "ad", name)
    Entry(list, "aciklama", Api("GetChampionSkillDescription", championSkillId, points))
    Entry(list, "cp_bonus", Api("GetChampionSkillCurrentBonusText", championSkillId, points))
    return list
end

-- Uc disiplindeki tum sampiyon puani yildizlari.
function Collect.ChampionSkillIds()
    local ids = {}
    for d = 1, (tonumber(Api("GetNumChampionDisciplines")) or 0) do
        for s = 1, (tonumber(Api("GetNumChampionDisciplineSkills", d)) or 0) do
            local id = Api("GetChampionSkillId", d, s)
            if type(id) == "number" and id > 0 then ids[#ids + 1] = id end
        end
    end
    return ids
end

-- Set koleksiyonundaki her setin bir parcasinin baglantisi: set adi ve bonuslari (ve o parcanin adi) bundan
-- okunur; oyuncunun hic gormedigi setler de onceden cevrilsin diye.
function Collect.SetPieceLinks(limit)
    local links = {}
    local style, trait = FY.G("LINK_STYLE_DEFAULT"), FY.G("ITEM_TRAIT_TYPE_NONE")
    if style == nil or trait == nil then return links end
    local id = Api("GetNextItemSetCollectionId", nil)
    local n = 0
    while type(id) == "number" and id > 0 and n < (limit or 3000) do
        n = n + 1
        if (tonumber(Api("GetNumItemSetCollectionPieces", id)) or 0) > 0 then
            local pieceId = Api("GetItemSetCollectionPieceInfo", id, 1)
            if type(pieceId) == "number" and pieceId > 0 then
                local link = Str(Api("GetItemSetCollectionPieceItemLink", pieceId, style, trait))
                if link ~= "" then links[#links + 1] = link end
            end
        end
        id = Api("GetNextItemSetCollectionId", id)
    end
    return links
end

-- Bir cantadaki esya baglantilari (yuva numaralari 0'dan baslar).
function Collect.BagLinks(bag)
    local links = {}
    if bag == nil then return links end
    local style = FY.G("LINK_STYLE_DEFAULT")
    for slot = 0, (tonumber(Api("GetBagSize", bag)) or 0) - 1 do
        local link = Str(Api("GetItemLink", bag, slot, style))
        if link ~= "" then links[#links + 1] = link end
    end
    return links
end

function Collect.Hello()
    return {
        t = "hello",
        addon = FY.version,
        proto = FY.protocol,
        api = Api("GetAPIVersion") or 0,
        lang = Str(Api("GetCVar", "Language.2")),
        ui = Api("GetUIGlobalScale") or 1,
        cell = FY.settings and FY.settings.hucre or 4,
        char = FY.charId or "",
    }
end
