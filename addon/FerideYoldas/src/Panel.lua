-- Feride Yoldas: oyun ici Turkce panel.
--   Sohbet  : alttaki kutuya yaz + Enter -> soru veri seridiyle Feride'ye gider. Yanit masaustu
--             penceresinde ve (acildiysa) seste gelir; uygulama yaniti panoya da kopyalar, kutuya
--             Ctrl+V yapinca burada gorunur. (ESO eklentileri disaridan veri alamaz; tek canli yol pano.)
--   Gorev   : odaktaki gorev; Turkcesi FerideYoldas_Veri.lua'dan (/reloadui ile yuklenir).
--   Konusma : son NPC konusmasi ve secenekler.

local FY = FerideYoldas
local Panel = {}
FY.Panel = Panel

Panel.tab = "sohbet"

-- Masaustu uygulamasi panoya bu onekle kopyalar; yapistirilan metin boyle taninir.
Panel.ANSWER_PREFIX = "Feride \194\187 " -- "Feride » "

local function WM()
    return FY.G("WINDOW_MANAGER")
end

local function Veri()
    local v = FY.G("FerideYoldas_Veri")
    if type(v) ~= "table" then return {} end
    return v
end

local function Trim(s)
    return (FY.Str(s):gsub("^[ \t\r\n]+", ""):gsub("[ \t\r\n]+$", ""))
end

-- Ingilizce metnin Turkcesi (varsa). Donus: metin, cevrildi_mi
function Panel.Tr(text)
    text = FY.Str(text)
    if text == "" then return "", false end
    local v = Veri()
    local tr = type(v.ceviri) == "table" and v.ceviri[FY.Hash(text)] or nil
    if type(tr) == "string" and tr ~= "" then return tr, true end
    return text, false
end

function Panel.Tip(questName)
    local v = Veri()
    local tip = type(v.ipucu) == "table" and v.ipucu[FY.Hash(FY.Str(questName))] or nil
    if type(tip) == "string" and tip ~= "" then return tip end
    return nil
end

-- "Kill Fabled: 4 / 10" gibi metinler sayaci zaten icerir; ikinci kez eklenmez.
function Panel.CountSuffix(c)
    if type(c.m) ~= "number" or c.m <= 1 then return "" end
    if FY.Str(c.t):find("%d+ ?/ ?%d+") then return "" end
    return string.format(" (%d/%d)", c.n or 0, c.m)
end

---------------------------------------------------------------- sekme metinleri

function Panel.QuestText()
    local i = FY.Collect.FocusedIndex()
    local q = i and FY.Collect.Quest(i) or nil
    if not q then
        return "Şu an odakta bir görev yok. Görev günlüğünden (J) bir görevi izlemeye al."
    end
    local lines = {}
    local name, ok = Panel.Tr(q.name)
    lines[#lines + 1] = "GÖREV: " .. name
    if q.zone ~= "" then lines[#lines + 1] = "Bölge: " .. q.zone end
    local step = Panel.Tr(q.step)
    if step ~= "" then
        lines[#lines + 1] = ""
        lines[#lines + 1] = "Şimdi: " .. step
    end
    for _, st in ipairs(q.steps) do
        for _, c in ipairs(st.c) do
            local mark = c.ok and "[x] " or "[ ] "
            lines[#lines + 1] = mark .. (Panel.Tr(c.t)) .. Panel.CountSuffix(c)
        end
    end
    local tip = Panel.Tip(q.name)
    if tip then
        lines[#lines + 1] = ""
        lines[#lines + 1] = "Feride: " .. tip
    end
    local bg = Panel.Tr(q.bg)
    if bg ~= "" then
        lines[#lines + 1] = ""
        lines[#lines + 1] = "Hikâye: " .. bg
    end
    if not ok then
        lines[#lines + 1] = ""
        lines[#lines + 1] = "(Türkçesi henüz oyunda yok. Masaüstünde Feride.bat açıkken görev çevrilir; sonra /reloadui yap. Canlı Türkçe masaüstü penceresinde.)"
    end
    return table.concat(lines, "\n")
end

function Panel.DialogText()
    local d = FY.lastDialog
    if not d then
        return "Henüz bir NPC konuşması yakalanmadı. Bir NPC ile konuştuğunda burada görünür."
    end
    local lines = {}
    local who = (d.npc ~= "" and d.npc) or "NPC"
    if d.quest and d.quest ~= "" then who = who .. " — " .. (Panel.Tr(d.quest)) end
    lines[#lines + 1] = who .. ":"
    local text, ok = Panel.Tr(d.text)
    lines[#lines + 1] = text
    if #d.opts > 0 then
        lines[#lines + 1] = ""
        lines[#lines + 1] = "Seçenekler:"
        for n, o in ipairs(d.opts) do
            lines[#lines + 1] = n .. ") " .. (Panel.Tr(o.t))
        end
    end
    if not ok then
        lines[#lines + 1] = ""
        lines[#lines + 1] = "(Canlı Türkçesi ekranın altındaki Feride altyazısında ve masaüstü penceresinde; panele almak için /reloadui.)"
    end
    return table.concat(lines, "\n")
end

local function ChatLog()
    if not FY.sv then return {} end
    if type(FY.sv.sohbet) ~= "table" then FY.sv.sohbet = {} end
    return FY.sv.sohbet
end

function Panel.ChatText()
    local log = ChatLog()
    if #log == 0 then
        return "Feride ile buradan konuşabilirsin:\n"
            .. "1) Alttaki kutuya sorunu yaz, Enter'a bas.\n"
            .. "2) Feride'nin yanıtı bu alanda canlı belirir (masaüstünde Feride.bat açıkken).\n\n"
            .. "Örnek: \"Toothmaul Ploy görevinde nerede kalmıştım?\"\n"
            .. "Kutudan çıkmak için Esc."
    end
    local lines = {}
    for _, e in ipairs(log) do
        lines[#lines + 1] = ((e.kim == "feride") and "Feride: " or "Sen: ") .. FY.Str(e.metin)
        lines[#lines + 1] = ""
    end
    return table.concat(lines, "\n")
end

function Panel.AddChat(who, text)
    text = Trim(text)
    if text == "" then return end
    FY.Push(ChatLog(), { kim = who, metin = FY.Cut(text, 4000), zaman = FY.Stamp() }, 30)
    if Panel.tab == "sohbet" then Panel.Render() end
end

-- Yapistirilan metin Feride yaniti mi? (masaustu uygulamasi "Feride » " onekiyle kopyalar)
function Panel.IsAnswer(text)
    local p = Panel.ANSWER_PREFIX
    return FY.Str(text):sub(1, #p) == p
end

function Panel.SubmitInput(text)
    text = Trim(text)
    if text == "" then return false end
    if Panel.IsAnswer(text) then
        Panel.AddChat("feride", text:sub(#Panel.ANSWER_PREFIX + 1))
        Panel.SetStatus("")
        return true
    end
    Panel.AddChat("sen", text)
    if FY.Ask(text, true) then
        Panel.SetStatus("Soru gönderildi; Feride'nin yanıtı yukarıda belirecek.")
    else
        Panel.SetStatus("Veri şeridi kapalı: /feride kopru ac")
    end
    return true
end

---------------------------------------------------------------- kurulum

local function FooterText()
    local test = "ğ ü ş ı ö ç İ Ğ Ü Ş Ö Ç"
    if FY.settings and FY.settings.harf == "sade" then
        return "Harf testi: " .. test .. "  (sade kip; geri almak için /feride harf tam)"
    end
    return "Harf testi: " .. test .. "  ·  Masaüstünde Feride.bat açık olmalı"
end

local function Solid(wm, name, parent, r, g, b, a)
    local t = wm:CreateControl(name, parent, CT_TEXTURE)
    t:SetColor(r, g, b, a)
    return t
end

function Panel.Build()
    if Panel.win then return true end
    local wm = WM()
    if not wm then return false end
    local s = FY.settings or {}

    local win = wm:CreateTopLevelWindow("FerideYoldasPanel")
    win:SetDimensions(s.panelW or 520, s.panelH or 460)
    win:SetMouseEnabled(true)
    win:SetMovable(true)
    win:SetClampedToScreen(true)
    win:SetDrawLayer(DL_OVERLAY)
    win:ClearAnchors()
    if type(s.panelX) == "number" and type(s.panelY) == "number" then
        win:SetAnchor(TOPLEFT, GuiRoot, TOPLEFT, s.panelX, s.panelY)
    else
        win:SetAnchor(CENTER, GuiRoot, CENTER, 320, -80)
    end
    win:SetHidden(true)
    FY.Call(win.SetResizeHandleSize, win, 8)
    FY.Call(win.SetDimensionConstraints, win, 380, 300, 1400, 1100)
    win:SetHandler("OnMoveStop", function(self)
        s.panelX = self:GetLeft()
        s.panelY = self:GetTop()
        Panel.QueueGeometry()
    end)
    win:SetHandler("OnResizeStop", function(self)
        s.panelW = self:GetWidth()
        s.panelH = self:GetHeight()
        Panel.QueueGeometry()
    end)

    -- koyu, opak zemin: parlak sahnede (ve HDR'de) yazi okunur kalsin
    local bg = Solid(wm, "FerideYoldasPanelBG", win, 0.06, 0.05, 0.09, 0.92)
    bg:SetAnchorFill(win)
    FY.Call(wm.CreateControlFromVirtual, wm, "FerideYoldasPanelFrame", win, "ZO_DefaultBackdrop")

    local title = wm:CreateControl("FerideYoldasPanelTitle", win, CT_LABEL)
    title:SetFont("ZoFontWinH4")
    title:SetColor(0.93, 0.80, 0.50, 1)
    title:SetAnchor(TOPLEFT, win, TOPLEFT, 14, 10)
    Panel.title = title

    local close = wm:CreateControl("FerideYoldasPanelClose", win, CT_LABEL)
    close:SetFont("ZoFontWinH4")
    close:SetText("X")
    close:SetColor(0.9, 0.9, 0.9, 1)
    close:SetAnchor(TOPRIGHT, win, TOPRIGHT, -14, 10)
    close:SetMouseEnabled(true)
    close:SetHandler("OnMouseUp", function(_, _, upInside)
        if upInside then Panel.Hide() end
    end)

    Panel.buttons = {}
    local function Button(key, text, x)
        local name = "FerideYoldasPanelTab" .. key
        local b = FY.Call(wm.CreateControlFromVirtual, wm, name, win, "ZO_DefaultButton")
        if b then
            b:SetDimensions(124, 28)
            b:SetHandler("OnClicked", function() Panel.Show(key) end)
        else
            b = wm:CreateControl(name, win, CT_LABEL)
            b:SetFont("ZoFontGameBold")
            b:SetMouseEnabled(true)
            b:SetHandler("OnMouseUp", function(_, _, upInside)
                if upInside then Panel.Show(key) end
            end)
        end
        b:SetAnchor(TOPLEFT, win, TOPLEFT, x, 40)
        Panel.buttons[key] = { control = b, text = text }
    end
    Button("sohbet", "Sohbet", 14)
    Button("gorev", "Görev", 144)
    Button("konusma", "Konuşma", 274)

    -- icerik kutusu (cok satirli; tekerlekle kayar)
    local cbg = Solid(wm, "FerideYoldasPanelTextBG", win, 0, 0, 0, 0.55)
    cbg:SetAnchor(TOPLEFT, win, TOPLEFT, 14, 76)
    cbg:SetAnchor(BOTTOMRIGHT, win, BOTTOMRIGHT, -14, -96)
    Panel.textBG = cbg
    -- oyundaki ilk denemede bu sablon dogru calisti (kaydirma, imlec); yalnizca zemini bizim
    local edit = FY.Call(wm.CreateControlFromVirtual, wm, "FerideYoldasPanelText", win, "ZO_DefaultEditMultiLineForBackdrop")
    if edit then
        edit:ClearAnchors()
    else
        edit = wm:CreateControl("FerideYoldasPanelText", win, CT_EDITBOX)
        FY.Call(edit.SetMultiLine, edit, true)
    end
    edit:SetFont("ZoFontGame")
    FY.Call(edit.SetMaxInputChars, edit, 16000)
    edit:SetAnchor(TOPLEFT, cbg, TOPLEFT, 8, 6)
    edit:SetAnchor(BOTTOMRIGHT, cbg, BOTTOMRIGHT, -8, -6)
    edit:SetHandler("OnEscape", function(self) self:LoseFocus() end)
    Panel.edit = edit

    -- durum ve sohbet girdisi
    local status = wm:CreateControl("FerideYoldasPanelStatus", win, CT_LABEL)
    status:SetFont("ZoFontGameSmall")
    status:SetColor(0.80, 0.74, 0.95, 1)
    status:SetAnchor(BOTTOMLEFT, win, BOTTOMLEFT, 14, -70)
    Panel.status = status

    local ibg = Solid(wm, "FerideYoldasPanelInputBG", win, 0.14, 0.12, 0.20, 0.95)
    ibg:SetAnchor(BOTTOMLEFT, win, BOTTOMLEFT, 14, -36)
    ibg:SetAnchor(TOPRIGHT, win, BOTTOMRIGHT, -14, -64)
    Panel.inputBG = ibg
    local input = wm:CreateControl("FerideYoldasPanelInput", win, CT_EDITBOX)
    input:SetFont("ZoFontGame")
    input:SetMouseEnabled(true)
    FY.Call(input.SetMaxInputChars, input, 8000)
    input:SetAnchor(TOPLEFT, ibg, TOPLEFT, 8, 3)
    input:SetAnchor(BOTTOMRIGHT, ibg, BOTTOMRIGHT, -8, -3)
    input:SetHandler("OnEnter", function(self)
        local text = self:GetText()
        Panel.settingInput = true
        self:SetText("")
        Panel.settingInput = false
        Panel.SubmitInput(text)
    end)
    input:SetHandler("OnTextChanged", function(self)
        if Panel.settingInput then return end
        local text = self:GetText()
        if Panel.IsAnswer(text) then -- Ctrl+V ile yapistirilan yanit: Enter beklemeden al
            Panel.settingInput = true
            self:SetText("")
            Panel.settingInput = false
            Panel.SubmitInput(text)
        end
    end)
    input:SetHandler("OnEscape", function(self) self:LoseFocus() end)
    Panel.input = input

    local foot = wm:CreateControl("FerideYoldasPanelFoot", win, CT_LABEL)
    foot:SetFont("ZoFontGameSmall")
    foot:SetColor(0.72, 0.72, 0.76, 1)
    foot:SetAnchor(BOTTOMLEFT, win, BOTTOMLEFT, 14, -10)
    Panel.foot = foot

    Panel.win = win
    Panel.ApplyTexts()
    return true
end

-- Panelin metin alaninin ekrandaki yerini (fiziksel piksel) masaustune bildirir: Feride'nin sohbet
-- katmani tam bu alanin ustune cizilir; yanitlar oyun icinde canli gorunur.
function Panel.SendGeometry()
    local bridge = FY.Bridge
    if not bridge or not bridge.active then return end
    local vis = Panel.IsVisible()
    local msg = { t = "panel", vis = vis, tab = Panel.tab }
    local c = Panel.textBG
    if vis and c then
        local scale = FY.Api("GetUIGlobalScale") or 1
        local l, t = FY.Call(c.GetLeft, c), FY.Call(c.GetTop, c)
        local r, b = FY.Call(c.GetRight, c), FY.Call(c.GetBottom, c)
        if l and t and r and b then
            msg.x, msg.y = l * scale, t * scale
            msg.w, msg.h = (r - l) * scale, (b - t) * scale
        end
    end
    bridge.Send(msg, "high", "panel")
end

-- Yerlesim bir sonraki karede kesinlesir; kisa gecikmeyle gonder.
function Panel.QueueGeometry()
    FY.Debounce("panelGeo", 120, Panel.SendGeometry)
end

function Panel.SetStatus(text)
    if Panel.status then Panel.status:SetText(FY.Display(text or "")) end
end

-- Sabit yazilari (harf kipine gore) yeniler.
function Panel.ApplyTexts()
    if not Panel.win then return end
    Panel.title:SetText(FY.Display("Feride Yoldaş — Türkçe yol arkadaşın"))
    for key, b in pairs(Panel.buttons) do
        local label = b.text
        if key == Panel.tab then label = "> " .. label end
        b.control:SetText(FY.Display(label))
    end
    Panel.foot:SetText(FooterText())
    local chat = Panel.tab == "sohbet"
    Panel.input:SetHidden(not chat)
    Panel.inputBG:SetHidden(not chat)
    Panel.status:SetHidden(not chat)
end

function Panel.SetText(text)
    if not Panel.edit then return end
    Panel.edit:SetText(FY.Display(text))
end

function Panel.Render()
    if not Panel.win then return end
    local text
    if Panel.tab == "konusma" then
        text = Panel.DialogText()
    elseif Panel.tab == "gorev" then
        text = Panel.QuestText()
    else
        text = Panel.ChatText()
    end
    Panel.ApplyTexts()
    Panel.SetText(text)
end

function Panel.IsVisible()
    return Panel.win ~= nil and not Panel.win:IsHidden()
end

function Panel.Show(tab)
    if not Panel.Build() then return end
    if tab == "yapistir" then tab = "sohbet" end -- eski sekme adi
    if tab then Panel.tab = tab end
    Panel.win:SetHidden(false)
    if FY.settings then
        FY.settings.panelAcik = true
        FY.settings.panelSekme = Panel.tab
    end
    Panel.Render()
    Panel.QueueGeometry()
end

function Panel.Hide()
    if Panel.win then
        FY.Call(Panel.edit.LoseFocus, Panel.edit)
        FY.Call(Panel.input.LoseFocus, Panel.input)
        Panel.win:SetHidden(true)
    end
    if FY.settings then FY.settings.panelAcik = false end
    Panel.QueueGeometry()
end

function Panel.Toggle()
    if Panel.IsVisible() then Panel.Hide() else Panel.Show() end
end

-- Veri degisince acik sekmeyi tazele (sohbet sekmesi kendi kaydini gosterir).
function Panel.Refresh()
    if Panel.IsVisible() and Panel.tab ~= "sohbet" then
        Panel.Render()
    end
end
