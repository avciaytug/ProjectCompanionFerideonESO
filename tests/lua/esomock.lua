-- ESO API taklidi (yalnizca testler icin). Eklentinin kullandigi her global burada tanimli olmali;
-- tanimsiz bir global'e dogrudan erisim STRICT kipte hata verir (ornek: ZOSetTimer, CreateFileReader).
-- Isim ve imzalar resmi ESO arayuz kaynagindan (github.com/esoui/esoui, live) dogrulandi.

MOCK = {
    now = 0,              -- GetGameTimeMilliseconds
    stamp = 1795900000,   -- GetTimeStamp
    uiScale = 1.0,
    lang = "en",
    charId = "8798292000000001",
    player = { name = "Aelin Sarethi^F", level = 12, cp = 0, class = "Templar", race = "Breton", alliance = 2 },
    zone = { name = "Glenumbra", sub = "Daggerfall", map = "Glenumbra", index = 3, id = 3 },
    quests = {},          -- [journalIndex] = { name=, bg=, step=, track=, done=, level=, qtype=, rep=, zone=, focus=, steps={ {text=, vis=, override=, conds={ {t=, n=, m=, ok=, f=, v=} } } } }
    interact = { name = "", caption = "" },
    chatter = { greeting = "", options = {}, farewell = "Goodbye.", backToTOC = "" },
    offer = { dialog = "", response = "" },
    ending = {},          -- [journalIndex] = { goal=, dialog=, confirm=, decline= }
    printed = {},
    reloads = {},
    controls = {},
    strings = {},
}

---------------------------------------------------------------- sabitler
local nextId = 1000
local function const(name)
    nextId = nextId + 1
    _G[name] = nextId
end
for _, n in ipairs({
    "EVENT_ADD_ON_LOADED", "EVENT_PLAYER_ACTIVATED", "EVENT_QUEST_ADDED", "EVENT_QUEST_ADVANCED", "EVENT_QUEST_REMOVED",
    "EVENT_QUEST_COMPLETE", "EVENT_QUEST_CONDITION_COUNTER_CHANGED", "EVENT_QUEST_CONDITION_OVERRIDE_TEXT_CHANGED",
    "EVENT_QUEST_LIST_UPDATED", "EVENT_TRACKING_UPDATE", "EVENT_CHATTER_BEGIN", "EVENT_CONVERSATION_UPDATED",
    "EVENT_QUEST_OFFERED", "EVENT_QUEST_COMPLETE_DIALOG", "EVENT_CHATTER_END", "EVENT_ZONE_CHANGED", "EVENT_LEVEL_UPDATE",
    "EVENT_SHOW_BOOK", "EVENT_CHAT_MESSAGE_CHANNEL", "EVENT_SHOW_SUBTITLE", "EVENT_SCREEN_RESIZED",
    "EVENT_ALL_GUI_SCREENS_RESIZED",
    "CT_CONTROL", "CT_TEXTURE", "CT_LABEL", "CT_BACKDROP", "CT_EDITBOX", "CT_BUTTON", "CT_TOPLEVELCONTROL",
    "DL_BACKGROUND", "DL_CONTROLS", "DL_TEXT", "DL_OVERLAY", "DT_LOW", "DT_MEDIUM", "DT_HIGH",
    "TOPLEFT", "TOPRIGHT", "BOTTOMLEFT", "BOTTOMRIGHT", "TOP", "BOTTOM", "LEFT", "RIGHT", "CENTER",
    "TRACK_TYPE_QUEST", "CHAT_CHANNEL_SAY", "CHAT_CHANNEL_MONSTER_SAY", "CHAT_CHANNEL_MONSTER_YELL",
    "CHAT_CHANNEL_MONSTER_WHISPER", "CHAT_CHANNEL_MONSTER_EMOTE",
}) do const(n) end
MAX_JOURNAL_QUESTS = 25
QUEST_STEP_VISIBILITY_HINT = 0
QUEST_STEP_VISIBILITY_OPTIONAL = 1
QUEST_STEP_VISIBILITY_HIDDEN = 2

---------------------------------------------------------------- kontroller
local Control = {}
Control.__index = Control

local KNOWN_TEMPLATES = {
    ZO_DefaultBackdrop = CT_BACKDROP,
    ZO_EditBackdrop = CT_BACKDROP,
    ZO_DefaultButton = CT_BUTTON,
    ZO_DefaultEditMultiLineForBackdrop = CT_EDITBOX,
}

local function newControl(name, parent, ctype, template)
    if name and name ~= "" and MOCK.controls[name] then
        error("Ayni adli kontrol zaten var: " .. name, 3)
    end
    local c = setmetatable({
        name = name, parent = parent, ctype = ctype, template = template,
        anchors = {}, w = 0, h = 0, hidden = false, color = { 1, 1, 1, 1 }, text = "", handlers = {},
        children = {}, font = nil, mouse = false,
    }, Control)
    if name and name ~= "" then MOCK.controls[name] = c end
    if parent then parent.children[#parent.children + 1] = c end
    return c
end

local function checkPoint(p)
    if type(p) ~= "number" then error("Gecersiz anchor noktasi", 3) end
end

function Control:GetName() return self.name end
function Control:SetDimensions(w, h) self.w, self.h = w, h end
function Control:GetDimensions() return self.w, self.h end
function Control:GetWidth() return self.w end
function Control:GetHeight() return self.h end
function Control:ClearAnchors() self.anchors = {} end
function Control:SetAnchor(point, rel, relPoint, x, y)
    checkPoint(point)
    if #self.anchors >= 2 then error("ESO: bir kontrolde en fazla 2 anchor", 2) end
    self.anchors[#self.anchors + 1] = { point = point, rel = rel, relPoint = relPoint or point, x = x or 0, y = y or 0 }
end
function Control:SetAnchorFill(rel) self.anchors = { { fill = rel or self.parent } } end
function Control:GetLeft()
    local a = self.anchors[1]
    return a and a.x or 0
end
function Control:GetTop()
    local a = self.anchors[1]
    return a and a.y or 0
end
function Control:GetRight() return self:GetLeft() + (self.w or 0) end
function Control:GetBottom() return self:GetTop() + (self.h or 0) end
function Control:SetHidden(h) self.hidden = h and true or false end
function Control:IsHidden() return self.hidden end
function Control:SetColor(r, g, b, a)
    if type(r) ~= "number" or type(g) ~= "number" or type(b) ~= "number" then error("SetColor: sayi bekleniyor", 2) end
    self.color = { r, g, b, a or 1 }
end
function Control:SetDrawLayer(l) if type(l) ~= "number" then error("SetDrawLayer", 2) end self.layer = l end
function Control:SetDrawTier(t) if type(t) ~= "number" then error("SetDrawTier", 2) end self.tier = t end
function Control:SetDrawLevel(l) self.level = l end
function Control:SetMouseEnabled(m) self.mouse = m end
function Control:SetMovable(m) self.movable = m end
function Control:SetClampedToScreen(c) self.clamped = c end
function Control:SetResizeHandleSize(s) self.resize = s end
function Control:SetDimensionConstraints(a, b, c, d) self.constraints = { a, b, c, d } end
function Control:SetHandler(ev, fn)
    if type(ev) ~= "string" then error("SetHandler: olay adi", 2) end
    self.handlers[ev] = fn
end
function Control:GetHandler(ev) return self.handlers[ev] end
function Control:SetFont(f)
    if type(f) ~= "string" or f == "" then error("SetFont: font adi", 2) end
    self.font = f
end
function Control:SetText(t)
    if self.ctype ~= CT_LABEL and self.ctype ~= CT_EDITBOX and self.ctype ~= CT_BUTTON then
        error("SetText bu kontrol turunde yok", 2)
    end
    if self.ctype ~= CT_BUTTON and not self.font and not self.template then
        error("Font atanmadan metin: " .. tostring(self.name), 2)
    end
    self.text = tostring(t)
    if self.ctype == CT_EDITBOX and self.handlers.OnTextChanged then self.handlers.OnTextChanged(self) end
end
function Control:GetText() return self.text end
function Control:SetMaxInputChars(n) self.maxChars = n end
function Control:SetMultiLine(m) self.multiLine = m end
function Control:LoseFocus() self.focused = false end
function Control:TakeFocus() self.focused = true end
function Control:SetHorizontalAlignment(a) self.halign = a end
function Control:SetVerticalAlignment(a) self.valign = a end
function Control:SetPixelRoundingEnabled(e) self.pixelRounding = e end

local wm = {}
function wm:CreateTopLevelWindow(name)
    if type(name) ~= "string" or name == "" then error("CreateTopLevelWindow: ad gerekli", 2) end
    return newControl(name, nil, CT_TOPLEVELCONTROL)
end
function wm:CreateControl(name, parent, ctype)
    if type(parent) ~= "table" then error("CreateControl: ebeveyn gerekli", 2) end
    if type(ctype) ~= "number" then error("CreateControl: tur gerekli", 2) end
    return newControl(name, parent, ctype)
end
function wm:CreateControlFromVirtual(name, parent, template)
    local ctype = KNOWN_TEMPLATES[template]
    if not ctype then error("Bilinmeyen sablon: " .. tostring(template), 2) end
    return newControl(name, parent, ctype, template)
end
WINDOW_MANAGER = wm
GuiRoot = newControl("GuiRoot", nil, CT_CONTROL)
GuiRoot.w, GuiRoot.h = 2560, 1440

---------------------------------------------------------------- olaylar ve zamanlayicilar
local handlers, updates, timers = {}, {}, {}
local em = {}
function em:RegisterForEvent(name, event, fn)
    if type(name) ~= "string" then error("RegisterForEvent: ad", 2) end
    if type(event) ~= "number" then error("RegisterForEvent: gecersiz olay", 2) end
    if type(fn) ~= "function" then error("RegisterForEvent: fonksiyon", 2) end
    handlers[event] = handlers[event] or {}
    if handlers[event][name] then error("Ayni ad/olay ikinci kez kaydedildi: " .. name, 2) end
    handlers[event][name] = fn
    return true
end
function em:UnregisterForEvent(name, event)
    if handlers[event] then handlers[event][name] = nil end
    return true
end
function em:RegisterForUpdate(name, ms, fn)
    if type(ms) ~= "number" or type(fn) ~= "function" then error("RegisterForUpdate", 2) end
    updates[name] = { ms = ms, fn = fn, last = MOCK.now }
    return true
end
function em:UnregisterForUpdate(name)
    updates[name] = nil
    return true
end
EVENT_MANAGER = em

function zo_callLater(fn, ms)
    timers[#timers + 1] = { at = MOCK.now + (ms or 0), fn = fn }
    return #timers
end

-- Test surucusu: olay tetikle.
function MOCK.Fire(eventName, ...)
    local id = _G[eventName]
    local list = handlers[id]
    if not list then return 0 end
    local n = 0
    local names = {}
    for name in pairs(list) do names[#names + 1] = name end
    table.sort(names)
    for _, name in ipairs(names) do
        local fn = list[name]
        if fn then
            fn(id, ...)
            n = n + 1
        end
    end
    return n
end

function MOCK.HasHandler(eventName)
    local list = handlers[_G[eventName]]
    return list ~= nil and next(list) ~= nil
end

-- Test surucusu: zamani ilerlet (ms adimlarla), zamanlayici ve guncellemeleri calistir.
function MOCK.Advance(total, step)
    step = step or 10
    local target = MOCK.now + total
    while MOCK.now < target do
        MOCK.now = MOCK.now + step
        local due = {}
        local keep = {}
        for _, t in ipairs(timers) do
            if t.at <= MOCK.now then due[#due + 1] = t else keep[#keep + 1] = t end
        end
        timers = keep
        for _, t in ipairs(due) do t.fn() end
        local names = {}
        for name in pairs(updates) do names[#names + 1] = name end
        table.sort(names)
        for _, name in ipairs(names) do
            local u = updates[name]
            if u and MOCK.now - u.last >= u.ms then
                u.last = MOCK.now
                u.fn(MOCK.now)
            end
        end
    end
end

function MOCK.UpdateCount()
    local n = 0
    for _ in pairs(updates) do n = n + 1 end
    return n
end

---------------------------------------------------------------- oyun API'si
function GetGameTimeMilliseconds() return MOCK.now end
function GetFrameTimeMilliseconds() return MOCK.now end
function GetTimeStamp() return MOCK.stamp + math.floor(MOCK.now / 1000) end
function GetAPIVersion() return 101051 end
function GetCVar(name)
    if name == "Language.2" then return MOCK.lang end
    return ""
end
function GetUIGlobalScale() return MOCK.uiScale end
function GetCurrentCharacterId() return MOCK.charId end

function GetUnitName(tag)
    if tag == "player" then return MOCK.player.name end
    if tag == "interact" then return MOCK.interact.name end
    return ""
end
function GetUnitCaption(tag)
    if tag == "interact" then return MOCK.interact.caption end
    return ""
end
function GetUnitLevel() return MOCK.player.level end
function GetUnitChampionPoints() return MOCK.player.cp end
function GetUnitClass() return MOCK.player.class end
function GetUnitRace() return MOCK.player.race end
function GetUnitAlliance() return MOCK.player.alliance end
function GetAllianceName(a)
    local names = { "Aldmeri Dominion", "Daggerfall Covenant", "Ebonheart Pact" }
    return names[a] or ""
end
function GetUnitZone() return MOCK.zone.name end
function GetUnitZoneIndex() return MOCK.zone.index end
function GetZoneId() return MOCK.zone.id end
function GetPlayerLocationName() return MOCK.zone.sub end
function GetMapName() return MOCK.zone.map end

function IsValidQuestIndex(i) return MOCK.quests[i] ~= nil end
function GetNumJournalQuests()
    local n = 0
    for _ in pairs(MOCK.quests) do n = n + 1 end
    return n
end
local function Q(i)
    local q = MOCK.quests[i]
    if not q then error("Gecersiz gorev indeksi: " .. tostring(i), 3) end
    return q
end
-- Donus sirasi resmi kaynaktaki questtracker.lua kullanimiyla ayni.
function GetJournalQuestInfo(i)
    local q = Q(i)
    return q.name, q.bg or "", q.step or "", 1, q.track or "", q.done or false, true, q.level or 1, false, q.qtype or 0, 0
end
function GetJournalQuestName(i) return Q(i).name end
function GetJournalQuestLevel(i) return Q(i).level or 1 end
function GetJournalQuestType(i) return Q(i).qtype or 0 end
function GetJournalQuestRepeatType(i) return Q(i).rep or 0 end
function GetJournalQuestIsComplete(i) return Q(i).done or false end
function GetJournalQuestLocationInfo(i) return Q(i).zone or "", "", 0, 0 end
function GetJournalQuestNumSteps(i) return #(Q(i).steps or {}) end
function GetJournalQuestStepInfo(i, s)
    local st = Q(i).steps[s]
    return st.text or "", st.vis or QUEST_STEP_VISIBILITY_HINT, 1, st.override or "", #(st.conds or {})
end
function GetJournalQuestNumConditions(i, s) return #(Q(i).steps[s].conds or {}) end
function GetJournalQuestConditionInfo(i, s, c)
    local cd = Q(i).steps[s].conds[c]
    return cd.t, cd.n or 0, cd.m or 1, cd.f or false, cd.ok or false, false, cd.v ~= false, 0
end
function GetTrackedIsAssisted(trackType, i)
    if trackType ~= TRACK_TYPE_QUEST then return false end
    return MOCK.quests[i] ~= nil and MOCK.quests[i].focus == true
end
function GetJournalQuestEnding(i)
    local e = MOCK.ending[i] or {}
    return e.goal or "", e.dialog or "", e.confirm or "", e.decline or ""
end

function GetChatterGreeting() return MOCK.chatter.greeting end
function GetChatterOption(i)
    local o = MOCK.chatter.options[i]
    if not o then return "", 0, 0, false, false, 0, 0 end
    return o.t, o.ty or 0, 0, o.imp or false, o.ch or false, 0, 0
end
function GetChatterFarewell() return MOCK.chatter.backToTOC, MOCK.chatter.farewell, false end
function GetOfferedQuestInfo() return MOCK.offer.dialog, MOCK.offer.response end

function ReloadUI(mode) MOCK.reloads[#MOCK.reloads + 1] = mode or "" end

function zo_strformat(fmt, ...)
    local args = { ... }
    if fmt == "<<1>>" then
        return (tostring(args[1] or ""):gsub("%^%a+$", ""))
    end
    return (fmt:gsub("<<(%d)>>", function(n) return tostring(args[tonumber(n)] or "") end))
end

function ZO_CreateStringId(id, text)
    if rawget(_G, id) ~= nil then error("String id zaten var: " .. id, 2) end
    nextId = nextId + 1
    _G[id] = nextId
    MOCK.strings[id] = text
end

function d(msg) MOCK.printed[#MOCK.printed + 1] = tostring(msg) end
CHAT_ROUTER = { AddSystemMessage = function(self, msg) MOCK.printed[#MOCK.printed + 1] = tostring(msg) end }
SLASH_COMMANDS = {}

local assistCallbacks = {}
FOCUSED_QUEST_TRACKER = {
    RegisterCallback = function(self, name, fn) assistCallbacks[#assistCallbacks + 1] = { name = name, fn = fn } end,
}
function MOCK.FireAssistChanged()
    for _, cb in ipairs(assistCallbacks) do cb.fn(nil, nil) end
end
QUEST_JOURNAL_MANAGER = {
    GetFocusedQuestIndex = function(self)
        for i, q in pairs(MOCK.quests) do if q.focus then return i end end
        return nil
    end,
}

---------------------------------------------------------------- yetenekler, esyalar ve bilgi kutulari
-- MOCK.skillTypes[type] = { { id=, name=, discovered=, abilities = { { passive=, purchased=, crafted=,
--     ranks = { abilityId... } (pasif), progression = id, morphs = { base, morph1, morph2 } (aktif) } } } }
-- MOCK.abilities[id] = { name=, desc= (metin ya da function(rank)), header=, effects = { ... } }
-- MOCK.bags[bag] = { size=, [slot] = link };  MOCK.items[link] = { name=, flavor=, set = { name=, bonuses = { {n, text} } },
--     enchant = { header, text }, trait = { type, text }, use = { header, text } }
MOCK.skillTypes = {}
MOCK.abilities = {}
MOCK.bags = {}
MOCK.items = {}
MOCK.actionSlots = {}   -- [slot] = { type=, id= }
MOCK.lootLinks, MOCK.storeLinks = {}, {}
-- MOCK.champion = { { id=, name=, skills = { { id=, name=, desc = metin ya da function(puan), bonus = ... } } } }
-- MOCK.itemSets = { { id=, pieces = { { id=, link= } } } }  (koleksiyon sirasi)
MOCK.champion = {}
MOCK.itemSets = {}

for _, n in ipairs({
    "EVENT_INVENTORY_SINGLE_SLOT_UPDATE", "EVENT_SKILL_LINE_ADDED", "EVENT_SKILL_RANK_UPDATE",
    "BAG_WORN", "BAG_BACKPACK", "BAG_BANK", "BAG_SUBSCRIBER_BANK", "LINK_STYLE_DEFAULT",
    "ACTION_TYPE_ABILITY", "ACTION_TYPE_ITEM", "HOTBAR_CATEGORY_PRIMARY",
    "MODIFY_TEXT_TYPE_NONE", "TEXT_ALIGN_LEFT", "TEXT_ALIGN_CENTER",
}) do const(n) end
MORPH_SLOT_BASE, MORPH_SLOT_MORPH_1, MORPH_SLOT_MORPH_2 = 0, 1, 2

-- Esya ve yetenek sabitleri (degerler oyundakinden farkli; eklenti sabitleri adlariyla arar).
ITEMTYPE_NONE, ITEMTYPE_WEAPON, ITEMTYPE_ARMOR, ITEMTYPE_POTION, ITEMTYPE_FOOD = 0, 1, 2, 7, 4
EQUIP_TYPE_INVALID, EQUIP_TYPE_HEAD, EQUIP_TYPE_NECK, EQUIP_TYPE_CHEST = 0, 1, 2, 3
EQUIP_TYPE_ONE_HAND, EQUIP_TYPE_TWO_HAND, EQUIP_TYPE_OFF_HAND, EQUIP_TYPE_RING = 5, 6, 7, 12
ARMORTYPE_NONE, ARMORTYPE_LIGHT, ARMORTYPE_MEDIUM, ARMORTYPE_HEAVY = 0, 1, 2, 3
WEAPONTYPE_NONE, WEAPONTYPE_AXE, WEAPONTYPE_SWORD, WEAPONTYPE_FIRE_STAFF, WEAPONTYPE_SHIELD = 0, 1, 3, 12, 14
ITEM_DISPLAY_QUALITY_TRASH, ITEM_DISPLAY_QUALITY_NORMAL, ITEM_DISPLAY_QUALITY_MAGIC = 0, 1, 2
ITEM_DISPLAY_QUALITY_ARCANE, ITEM_DISPLAY_QUALITY_ARTIFACT, ITEM_DISPLAY_QUALITY_LEGENDARY = 3, 4, 5
ITEM_TRAIT_TYPE_NONE, ITEM_TRAIT_TYPE_WEAPON_SHARPENED, ITEM_TRAIT_TYPE_ARMOR_DIVINES = 0, 7, 18
ITEM_TRAIT_TYPE_JEWELRY_ARCANE = 22
COMBAT_MECHANIC_FLAGS_MAGICKA, COMBAT_MECHANIC_FLAGS_HEALTH, COMBAT_MECHANIC_FLAGS_STAMINA = 1, 2, 4
COMBAT_MECHANIC_FLAGS_ULTIMATE = 8
EQUIP_SLOT_NONE, EQUIP_SLOT_MAIN_HAND, EQUIP_SLOT_OFF_HAND, EQUIP_SLOT_BACKUP_MAIN = -1, 4, 5, 20
TOOLTIP_GAME_DATA_EQUIPPED_INFO, TOOLTIP_GAME_DATA_ITEM_ICON = 5, 7
GAMEPLAY_ACTOR_CATEGORY_PLAYER, GAMEPLAY_ACTOR_CATEGORY_COMPANION = 0, 1
ITEMSTYLE_NONE = 0
-- MOCK.items[link] ek alanlari: bound, reconstructed, collectionPiece, style, tradeSecs (BoP takas suresi),
-- compare = { equipSlot1, equipSlot2 } (karsilastirma yuvalari). MOCK.collected[itemId] = true: koleksiyonda.
MOCK.collected = {}
MOCK.styles = {}
MOCK.compareSwap = false  -- true: oyun ikinci yuvayi birinci karsilastirma kutusuna koyar

local function skillLine(st, ln)
    local t = MOCK.skillTypes[st]
    local l = t and t[ln]
    if not l then error("Gecersiz yetenek hatti: " .. tostring(st) .. "/" .. tostring(ln), 3) end
    return l
end
local function skill(st, ln, sk)
    local a = skillLine(st, ln).abilities[sk]
    if not a then error("Gecersiz yetenek: " .. tostring(sk), 3) end
    return a
end

function GetNumSkillTypes() return #MOCK.skillTypes end
function GetNumSkillLines(st) return #(MOCK.skillTypes[st] or {}) end
function GetSkillLineId(st, ln) return skillLine(st, ln).id end
function GetSkillLineNameById(id)
    for _, t in ipairs(MOCK.skillTypes) do
        for _, l in ipairs(t) do if l.id == id then return l.name end end
    end
    return ""
end
function GetSkillLineDynamicInfo(st, ln)
    local l = skillLine(st, ln)
    return 1, false, l.discovered ~= false, l.discovered ~= false, false, false, false
end
function GetNumSkillAbilities(st, ln) return #(skillLine(st, ln).abilities or {}) end
function GetSkillAbilityInfo(st, ln, sk)
    local a = skill(st, ln, sk)
    return "", "", 1, a.passive == true, false, a.purchased == true, nil, 1
end
function IsCraftedAbilitySkill(st, ln, sk) return skill(st, ln, sk).crafted == true end
function GetNumPassiveSkillRanks(st, ln, sk) return #(skill(st, ln, sk).ranks or {}) end
function GetSpecificSkillAbilityInfo(st, ln, sk, morphChoice, rank)
    local a = skill(st, ln, sk)
    if a.passive then return (a.ranks or {})[rank] or 0, 1, 1 end
    return (a.morphs or {})[(morphChoice or 0) + 1] or 0, 1, 1
end
function GetProgressionSkillProgressionId(st, ln, sk) return skill(st, ln, sk).progression end
function GetProgressionSkillMorphSlotAbilityId(pid, morphSlot)
    if type(morphSlot) ~= "number" then error("morph slot", 2) end
    for _, t in ipairs(MOCK.skillTypes) do
        for _, l in ipairs(t) do
            for _, a in ipairs(l.abilities or {}) do
                if a.progression == pid then return (a.morphs or {})[morphSlot + 1] or 0 end
            end
        end
    end
    return 0
end

local function ability(id) return MOCK.abilities[id] or {} end
function GetAbilityName(id) return ability(id).name or "" end
function GetAbilityDescriptionHeader(id) return ability(id).header or "" end
function GetAbilityDescription(id, rank)
    local d = ability(id).desc
    if type(d) == "function" then return d(rank) end
    return d or ""
end
function GetAbilityNewEffectLines(id) return unpack(ability(id).effects or {}) end

-- Yetenek ozellikleri (ability.stats): oyundaki imzalarla; birim etiketi metin olmali.
local function stats(id, who, fn)
    if who ~= nil and type(who) ~= "string" then error(fn .. ": birim etiketi", 3) end
    return ability(id).stats
end
function GetAbilityCastInfo(id, rank, who)
    local s = stats(id, who, "GetAbilityCastInfo")
    if not s then return nil, nil end
    return s.channeled == true, s.cast
end
function GetAbilityTargetDescription(id, rank, who)
    local s = stats(id, who, "GetAbilityTargetDescription")
    return s and s.target or nil
end
function GetAbilityRange(id, rank, who)
    local s = stats(id, who, "GetAbilityRange")
    if not s then return nil, nil end
    return s.minRange or 0, s.range or 0
end
function GetAbilityRadius(id, rank, who) local s = stats(id, who, "GetAbilityRadius") return s and s.radius or 0 end
function GetAbilityAngleDistance(id) local s = ability(id).stats return s and s.angle or 0 end
function IsAbilityDurationToggled(id, who)
    local s = stats(id, who, "IsAbilityDurationToggled")
    if not s then return nil end
    return s.toggled == true
end
function GetAbilityDuration(id, rank, who) local s = stats(id, who, "GetAbilityDuration") return s and s.duration or 0 end
function GetAbilityCooldown(id, who) local s = stats(id, who, "GetAbilityCooldown") return s and s.cooldown or 0 end
function GetCurrentChainedAbility(id, who) return id end
function GetAbilityBaseCostInfo(id, rank, who)
    local s = stats(id, who, "GetAbilityBaseCostInfo")
    if not s or not s.cost then return 0, nil, false end
    return s.cost, s.mechanic, s.perTick == true
end
function GetAbilityCost(id, flag, rank, who)
    local s = stats(id, who, "GetAbilityCost")
    if type(flag) ~= "number" then error("GetAbilityCost: mekanik", 2) end
    return (s and s.mechanic == flag) and s.cost or 0
end
function GetAbilityCostPerTick(id, flag, rank)
    local s = ability(id).stats
    return (s and s.mechanic == flag) and s.cost or 0
end
function GetAbilityFrequencyMS(id, who) local s = stats(id, who, "GetAbilityFrequencyMS") return s and s.freq or 0 end

function GetBagSize(bag) return (MOCK.bags[bag] or {}).size or 0 end
function GetItemLink(bag, slot, style)
    if style ~= nil and type(style) ~= "number" then error("GetItemLink: link stili", 2) end
    return (MOCK.bags[bag] or {})[slot] or ""
end
local function item(link) return MOCK.items[link] or {} end
function GetItemLinkName(link) return item(link).name or "" end
function GetItemLinkFlavorText(link) return item(link).flavor or "" end
function GetItemLinkSetInfo(link, equipped)
    local s = item(link).set
    if not s then return false, "", 0, 0, 0, 0, 0 end
    return true, s.name, #s.bonuses, 0, 5, 1, 0
end
function GetItemLinkSetBonusInfo(link, equipped, index)
    local b = item(link).set.bonuses[index]
    return b[1], b[2], false
end
function GetItemLinkTraitInfo(link)
    local t = item(link).trait
    if not t then return 0, "" end
    return t[1], t[2]
end
function GetItemLinkEnchantInfo(link)
    local e = item(link).enchant
    if not e then return false, "", "" end
    return true, e[1], e[2]
end
function GetItemLinkOnUseAbilityInfo(link)
    local u = item(link).use
    if not u then return false, "", "", 0, false, 0, 0, false, 0 end
    return true, u[1], u[2], 0, false, 0, 0, false, 0
end
-- Bilgi kutusu ozellikleri: tanimlanmayan esyada bos (oyunda da tur/zirh/seviye olmayan esya vardir).
function GetItemLinkItemType(link) return item(link).itemType or ITEMTYPE_NONE, 0 end
function GetItemLinkEquipType(link) return item(link).equipType or EQUIP_TYPE_INVALID end
function GetItemLinkArmorType(link) return item(link).armorType or ARMORTYPE_NONE end
function GetItemLinkWeaponType(link) return item(link).weaponType or WEAPONTYPE_NONE end
function GetItemLinkArmorRating(link, considerCondition)
    if type(considerCondition) ~= "boolean" then error("GetItemLinkArmorRating: considerCondition", 2) end
    return item(link).armor or 0
end
function GetItemLinkWeaponPower(link) return item(link).power or 0 end
function GetItemLinkRequiredLevel(link) return item(link).level or 0 end
function GetItemLinkRequiredChampionPoints(link) return item(link).cp or 0 end
function GetItemLinkDisplayQuality(link) return item(link).quality end
-- GetString("SI_ITEMTRAITTYPE", 99) -> MOCK.strings["SI_ITEMTRAITTYPE99"]
function GetString(prefix, id)
    if type(prefix) ~= "string" then error("GetString: onek", 2) end
    return MOCK.strings[prefix .. tostring(id or "")] or ""
end
function GetLootItemLink(id, style) return MOCK.lootLinks[id] or "" end
function GetStoreItemLink(i, style) return MOCK.storeLinks[i] or "" end
function GetBuybackItemLink() return "" end
function GetTradingHouseSearchResultItemLink() return "" end
function GetTradingHouseListingItemLink() return "" end
function GetAttachedItemLink() return "" end
function GetQuestRewardItemLink() return "" end
-- Esya durumu (oyunun bilgi kutusu koselerindeki kisa yazilar) ve karsilastirma yuvalari.
function IsItemLinkBound(link) return item(link).bound == true end
function IsItemLinkReconstructed(link) return item(link).reconstructed == true end
function IsItemLinkSetCollectionPiece(link) return item(link).collectionPiece == true end
function GetItemLinkItemId(link) return tonumber(tostring(link or ""):match("^|H%d:item:(%d+)")) or 0 end
function IsItemSetCollectionPieceUnlocked(id)
    if type(id) ~= "number" then error("IsItemSetCollectionPieceUnlocked: parca kimligi", 2) end
    return MOCK.collected[id] == true
end
local function bagItem(bag, slot, fn)
    if type(bag) ~= "number" or type(slot) ~= "number" then error(fn .. ": canta/yuva", 3) end
    return item(GetItemLink(bag, slot))
end
function IsItemBoPAndTradeable(bag, slot) return bagItem(bag, slot, "IsItemBoPAndTradeable").tradeSecs ~= nil end
function GetItemBoPTimeRemainingSeconds(bag, slot)
    return bagItem(bag, slot, "GetItemBoPTimeRemainingSeconds").tradeSecs or 0
end
function GetItemLinkItemStyle(link) return item(link).style or ITEMSTYLE_NONE end
function GetItemStyleName(id)
    if type(id) ~= "number" then error("GetItemStyleName: stil", 2) end
    return MOCK.styles[id] or ""
end
function GetItemLinkComparisonEquipSlots(link)
    local c = item(link).compare or {}
    return c[1] or EQUIP_SLOT_NONE, c[2] or EQUIP_SLOT_NONE
end
function GetWornBagForGameplayActorCategory(cat)
    if type(cat) ~= "number" then error("GetWornBagForGameplayActorCategory: kategori", 2) end
    return BAG_WORN
end
-- Sampiyon puanlari (CP): disiplin ve yildizlar.
local function cpSkill(id)
    for _, d in ipairs(MOCK.champion) do
        for _, sk in ipairs(d.skills or {}) do if sk.id == id then return sk end end
    end
    return {}
end
local function cpText(v, points)
    if type(points) ~= "number" then error("CP: bekleyen puan sayi olmali", 3) end
    if type(v) == "function" then return v(points) end
    return v or ""
end
function GetNumChampionDisciplines() return #MOCK.champion end
function GetNumChampionDisciplineSkills(d) return #((MOCK.champion[d] or {}).skills or {}) end
function GetChampionSkillId(d, s)
    local sk = ((MOCK.champion[d] or {}).skills or {})[s]
    if not sk then error("Gecersiz CP yildizi: " .. tostring(d) .. "/" .. tostring(s), 2) end
    return sk.id
end
function GetChampionSkillName(id) return cpSkill(id).name or "" end
function GetChampionSkillDescription(id, points) return cpText(cpSkill(id).desc, points) end
function GetChampionSkillCurrentBonusText(id, points) return cpText(cpSkill(id).bonus, points) end
-- Set koleksiyonu
function GetNextItemSetCollectionId(last)
    if last == nil then return MOCK.itemSets[1] and MOCK.itemSets[1].id or nil end
    for i, set in ipairs(MOCK.itemSets) do
        if set.id == last then return MOCK.itemSets[i + 1] and MOCK.itemSets[i + 1].id or nil end
    end
    return nil
end
local function itemSet(id)
    for _, set in ipairs(MOCK.itemSets) do if set.id == id then return set end end
    error("Gecersiz set: " .. tostring(id), 3)
end
function GetNumItemSetCollectionPieces(id) return #(itemSet(id).pieces or {}) end
function GetItemSetCollectionPieceInfo(id, index)
    local piece = (itemSet(id).pieces or {})[index]
    if not piece then error("Gecersiz set parcasi", 2) end
    return piece.id, 1
end
function GetItemSetCollectionPieceItemLink(pieceId, style, trait, quality)
    if type(style) ~= "number" or type(trait) ~= "number" then error("GetItemSetCollectionPieceItemLink: stil/ozellik", 2) end
    for _, set in ipairs(MOCK.itemSets) do
        for _, piece in ipairs(set.pieces or {}) do if piece.id == pieceId then return piece.link end end
    end
    return ""
end
function GetSlotType(slot, hotbar) return (MOCK.actionSlots[slot] or {}).type or 0 end
function GetSlotBoundId(slot, hotbar) return (MOCK.actionSlots[slot] or {}).id or 0 end

-- Bilgi kutusu: Set* cagrilari satirlari temizler (oyunda da yeni icerik oncekini siler), AddLine ekler.
local function newTooltip(name)
    local tt = { name = name, lines = {}, controls = {} }
    local function reset(self) self.lines, self.controls = {}, {} end
    for _, m in ipairs({ "SetLink", "SetBagItem", "SetWornItem", "SetLootItem", "SetStoreItem", "SetBuybackItem",
        "SetTradingHouseItem", "SetTradingHouseListing", "SetAttachedMailItem", "SetQuestReward", "SetActiveSkill",
        "SetPassiveSkill", "SetAbilityId", "SetSkillLineById", "SetAction", "SetChampionSkill",
        "SetItemSetCollectionPieceLink" }) do
        tt[m] = function(self, ...) reset(self); self.last = { m, ... } end
    end
    function tt:ClearLines() reset(self) end
    function tt:AddLine(text, font, r, g, b, anchor, modify, align, full)
        if type(text) ~= "string" then error("AddLine: metin", 2) end
        if type(font) ~= "string" then error("AddLine: font", 2) end
        if type(r) ~= "number" or type(g) ~= "number" or type(b) ~= "number" then error("AddLine: renk", 2) end
        if type(anchor) ~= "number" or type(align) ~= "number" then error("AddLine: hizalama", 2) end
        self.lines[#self.lines + 1] = { text = text, font = font, r = r, g = g, b = b }
    end
    function tt:AddControl(c) self.controls[#self.controls + 1] = c end
    tt.hidden, tt.handlers = false, {}
    function tt:IsHidden() return self.hidden end
    function tt:SetHidden(h) self.hidden = h and true or false end
    function tt:SetHandler(ev, fn, name)
        if type(ev) ~= "string" then error("SetHandler: olay adi", 2) end
        self.handlers[ev .. "/" .. (name or "")] = fn
    end
    function tt:GetHandler(ev, name) return self.handlers[ev .. "/" .. (name or "")] end
    return tt
end
ItemTooltip = newTooltip("ItemTooltip")
PopupTooltip = newTooltip("PopupTooltip")
SkillTooltip = newTooltip("SkillTooltip")
AbilityTooltip = newTooltip("AbilityTooltip")
ChampionSkillTooltip = newTooltip("ChampionSkillTooltip")
ComparativeTooltip1 = newTooltip("ComparativeTooltip1")
ComparativeTooltip2 = newTooltip("ComparativeTooltip2")
for _, ct in ipairs({ ComparativeTooltip1, ComparativeTooltip2 }) do
    ct.hidden = true
    -- oyunun kendi isleyicisi (ZO_ItemTooltip_OnAddGameData): ust kosedeki "Equipped"/"Main Hand Backup" yazisi
    ct:SetHandler("OnAddGameData", function(self, gameDataType, equipSlot)
        if gameDataType == TOOLTIP_GAME_DATA_EQUIPPED_INFO then self.equippedSlot = equipSlot end
    end)
end

local function fireGameData(tt, ...)
    for key, fn in pairs(tt.handlers) do
        if key:find("^OnAddGameData/") then fn(tt, ...) end
    end
end

-- Oyun motoru gibi: ana kutudaki esyanin karsilastirma yuvalarinda giyilen esya varsa karsilastirma kutularini
-- doldurur (Lua kancalari cagrilmaz; yalniz OnAddGameData isleyicileri). MOCK.compareSwap: yuva sirasi farkli.
function ItemTooltip:ShowComparativeTooltips()
    local last = self.last or {}
    local link = ""
    if last[1] == "SetBagItem" then link = GetItemLink(last[2], last[3]) elseif last[1] == "SetLink" then link = last[2] end
    local s1, s2 = GetItemLinkComparisonEquipSlots(link)
    local slots = MOCK.compareSwap and { s2, s1 } or { s1, s2 }
    local cts, n = { ComparativeTooltip1, ComparativeTooltip2 }, 0
    for _, slot in ipairs(slots) do
        local worn = slot ~= EQUIP_SLOT_NONE and GetItemLink(BAG_WORN, slot) or ""
        if worn ~= "" then
            n = n + 1
            local ct = cts[n]
            ct:ClearLines()
            ct.hidden, ct.last = false, { "worn", slot }
            fireGameData(ct, TOOLTIP_GAME_DATA_ITEM_ICON, "icon.dds")
            fireGameData(ct, TOOLTIP_GAME_DATA_EQUIPPED_INFO, slot, GAMEPLAY_ACTOR_CATEGORY_PLAYER)
        end
    end
end
function ItemTooltip:HideComparativeTooltips()
    for _, ct in ipairs({ ComparativeTooltip1, ComparativeTooltip2 }) do
        ct:ClearLines()
        ct.hidden = true
    end
end

function ZO_Tooltip_AddDivider(tooltip)
    tooltip:AddControl({ divider = true })
end

-- Resmi ZO_PostHook (esoui/libraries/utility/zo_hook.lua ile ayni): ozgun fonksiyon calisir, sonra kanca.
function ZO_PostHook(objectTable, existingFunctionName, hookFunction)
    if type(objectTable) == "string" then
        hookFunction = existingFunctionName
        existingFunctionName = objectTable
        objectTable = _G
    end
    local existingFn = objectTable[existingFunctionName]
    if existingFn ~= nil and type(existingFn) == "function" then
        local newFn = function(...)
            local returns = { existingFn(...) }
            hookFunction(...)
            return unpack(returns)
        end
        objectTable[existingFunctionName] = newFn
    end
    return existingFn
end

-- Resmi ZO_PostHookHandler (zo_hook.lua ile ayni): onceki isleyici calisir, sonra kanca.
function ZO_PostHookHandler(control, handlerName, hookFunction)
    local existingHandlerFunction = control:GetHandler(handlerName)
    local newHandlerFunction
    if existingHandlerFunction then
        newHandlerFunction = function(...)
            local returns = { existingHandlerFunction(...) }
            hookFunction(...)
            return unpack(returns)
        end
    else
        newHandlerFunction = hookFunction
    end
    control:SetHandler(handlerName, newHandlerFunction)
    return existingHandlerFunction
end

-- Oyundaki SecurePostHook bilgi kutularinda (userdata) "table expected, got userdata" hatasi verir;
-- eklenti onu kullanmamali. Burada da ayni hata.
function SecurePostHook(target)
    if type(target) ~= "table" or rawget(target, "name") and target.lines then
        error("bad argument #1 to 'SecurePostHook' (table expected, got userdata)", 2)
    end
end

---------------------------------------------------------------- katı kip
-- ESO'da olmayan standart kutuphaneleri kaldir, tanimsiz global okumayi hata yap.
function MOCK.Strict()
    io = nil
    os = nil
    require = nil
    dofile = nil
    loadfile = nil
    setmetatable(_G, {
        __index = function(_, k)
            error("ESO'da olmayan/tanimsiz global okundu: " .. tostring(k), 2)
        end,
    })
end
