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

local function Entry(list, role, text)
    text = Str(text)
    if text == "" then return end
    local tpl, vals = FY.Template(text)
    if not tpl:find("%a") then return end -- harf yoksa cevrilecek bir sey yok
    list[#list + 1] = { role = role, tpl = tpl, vals = vals }
end

-- Bir esyanin bilgi kutusundaki metinler: ad, efsun, ozellik, kullanim, set ve bonuslari, hikaye.
function Collect.ItemEntries(link)
    local list = {}
    link = Str(link)
    if link == "" then return list end
    local name = Clean(Api("GetItemLinkName", link))
    if name == "" then return list end -- esya baglantisi degil
    Entry(list, "ad", name)
    local _, _, enchant = Api("GetItemLinkEnchantInfo", link)
    Entry(list, "efsun", enchant)
    local _, trait = Api("GetItemLinkTraitInfo", link)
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

-- Bir yetenegin bilgi kutusundaki metinler: ad, baslik, aciklama, bicim degisiminin yeni etkileri.
function Collect.AbilityEntries(abilityId, overrideRank)
    local list = {}
    if type(abilityId) ~= "number" or abilityId <= 0 then return list end
    local name = Clean(Api("GetAbilityName", abilityId))
    if name == "" then return list end
    Entry(list, "ad", name)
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
