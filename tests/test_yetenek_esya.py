"""Yetenek ve eşya bilgi kutularının Türkçesi: kalıplar, eklenti (Lua) ve uygulama tarafı."""
from __future__ import annotations

import os
import random
import re
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import yalitim  # noqa: E402,F401 - gerçek ESO klasörüne dokunulmasın
sys.path.insert(0, str(ROOT / "tests"))

from luaharness import AddonHarness, lua51  # noqa: E402

from feride_yoldas.hashing import fill, lua_hash, placeholders_ok, template  # noqa: E402
from feride_yoldas.luagen import build_veri, write_veri  # noqa: E402
from feride_yoldas.state import GameState  # noqa: E402

from fakellm import FakeLLM  # noqa: E402

NEEDS_LUA = unittest.skipIf(lua51 is None, "lupa (Lua 5.1) kurulu değil")

# ---------------------------------------------------------------- oyun verisi (ESO'daki biçimleriyle)
ROBE = "|H1:item:59384:363:50:26582:370:50:0:0:0:0:0:0:0:0:0:28:0:0:0:0:0|h|h"
RING = "|H1:item:71203:364:50:0:0:0:0:0:0:0:0:0:0:0:0:22:0:0:0:0:0|h|h"
POTION = "|H1:item:64710:308:50:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0|h|h"
NEW_ITEM = "|H1:item:45000:1:1:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0|h|h"
SASH = "|H1:item:171436:363:50:0:0:0:0:0:0:0:0:0:0:0:0:1:0:0:0:10000:0|h|h"  # set koleksiyonundan, oyuncuda yok
CUIRASS = "|H1:item:147237:370:50:0:0:0:0:0:0:0:0:0:0:0:0:1:0:0:0:10000:0|h|h"
SWORD = "|H1:item:43529:308:50:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0|h|h"
AMULET = "|H1:item:43593:30:1:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0|h|h"
SHIELD = "|H1:item:43556:308:50:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0:0|h|h"
STAFF = "|H1:item:166132:363:50:0:0:0:0:0:0:0:0:0:0:0:0:15:0:0:0:10000:0|h|h"  # çantada, takas edilebilir
FRONT = "|H1:item:166200:363:50:0:0:0:0:0:0:0:0:0:0:0:0:1:0:0:0:10000:0|h|h"  # ön çubukta giyilen
BACK = "|H1:item:166300:363:50:0:0:0:0:0:0:0:0:0:0:0:0:1:0:0:0:10000:0|h|h"   # arka çubukta giyilen

ITEMS = {
    ROBE: {
        "name": "Mother's Sorrow Robe^n",
        "flavor": "Woven by the witches of Glenumbra.",
        "set": {"name": "Mother's Sorrow^n", "bonuses": [
            [2, "(2 items) Adds |cffffff1096|r Maximum Magicka"],
            [5, "(5 items) Adds |cffffff1528|r Spell Critical"],
        ]},
        "trait": [26, "Increases Magicka Recovery by |cffffff9|r%."],
        "enchant": ["Maximum Magicka Enchantment", "Adds |cffffff868|r Maximum Magicka."],
    },
    RING: {"name": "Ring of the Wild Hunt^n", "flavor": "Hunt or be hunted."},
    POTION: {"name": "Essence of Health^p",
             "use": ["Use", "Restore |cffffff7,582|r Health immediately.\nIncrease Max Health by 4.5% for 23.2 seconds."]},
    NEW_ITEM: {"name": "Rusty Dagger^n"},
    SASH: {"name": "False God's Perfected Sash^n", "set": {"name": "Perfected False God's Devotion^n", "bonuses": [
        [2, "(2 items) Adds |cffffff1096|r Maximum Magicka"],
        [5, "(5 items) Reduces the cost of your Ultimate abilities by |cffffff8|r%."],
    ]}},
}

# şampiyon puanları: 3 disiplinden 1'i yeter
CHAMPION = [{"id": 1, "name": "Craft", "skills": [
    {"id": 76, "name": "Rationer", "desc": "Increases the duration of consumed food and drink by |cffffff30|r minutes.",
     "bonus": "Current bonus: |cffffff30|r minutes"},
    {"id": 61, "name": "Gilded Fingers", "desc": "Increases the gold you find by |cffffff10|r%.", "bonus": ""},
]}]
ITEM_SETS = [{"id": 501, "pieces": [{"id": 9001, "link": ROBE}]},
             {"id": 502, "pieces": []},  # parçasız set atlanır
             {"id": 503, "pieces": [{"id": 9002, "link": SASH}]}]

SKILLS = [[  # tür 1, hatlar
    {"id": 31, "name": "Aedric Spear", "discovered": True, "abilities": [
        {"passive": False, "purchased": True, "progression": 501, "morphs": [26114, 26792, 26797]},
        {"passive": True, "purchased": True, "ranks": [31698, 44046]},
        {"passive": False, "purchased": False, "progression": 503, "morphs": [22138, 0, 0]},
        {"passive": False, "purchased": False, "crafted": True, "progression": 502, "morphs": [1, 2, 3]},
    ]},
    {"id": 32, "name": "Hidden Line", "discovered": False, "abilities": [{"passive": True, "ranks": [999]}]},
]]

ABILITIES = {
    26114: {"name": "Puncturing Strikes",
            "desc": "Launch a relentless assault, dealing |cffffff1161|r Physical Damage to enemies in front of you."},
    26792: {"name": "Biting Jabs", "desc": "Launch a relentless assault, dealing |cffffff1199|r Physical Damage.",
            "effects": ["Converts to Magicka.", "Adds |cffffff2|r extra hits."]},
    26797: {"name": "Puncturing Sweep", "desc": "Heals you for |cffffff46|r% of the damage dealt."},
    31698: {"name": "Piercing Spear", "desc": "Increases your Critical Damage by |cffffff6|r%."},
    44046: {"name": "Piercing Spear", "desc": "Increases your Critical Damage by |cffffff12|r%."},
    22138: {"name": "Radial Sweep", "desc": "Deals |cffffff2323|r Magic Damage over |cffffff6|r seconds."},
    1: {"name": "Crafted"}, 2: {"name": "Crafted 2"}, 3: {"name": "Crafted 3"},
    999: {"name": "Secret", "desc": "Should not be collected."},
}

TR = {
    "Mother's Sorrow Robe": "Annenin Kederi Cüppesi",
    "Mother's Sorrow": "Annenin Kederi",
    "({1} items) Adds {2} Maximum Magicka": "({1} parça) Maksimum Magicka'yı {2} artırır",
    "Puncturing Strikes": "Delici Darbeler",
    "Biting Jabs": "Isıran Dürtmeler",
    "Launch a relentless assault, dealing {1} Physical Damage.": "Amansız bir saldırıyla {1} Fiziksel Hasar verir.",
    "Converts to Magicka.": "Magicka'ya dönüşür.",
    "Adds {1} extra hits.": "{1} ek vuruş ekler.",
    "Increases your Critical Damage by {1}%.": "Kritik Hasarını %{1} artırır.",
    "Rationer": "Erzakçı",
    "Increases the duration of consumed food and drink by {1} minutes.":
        "Yenen yemek ve içeceklerin süresini {1} dakika uzatır.",
    "Current bonus: {1} minutes": "Şu anki bonus: {1} dakika",
}


def lua_items(h, items):
    return h.to_lua({k: {kk: vv for kk, vv in v.items()} for k, v in items.items()})


def harness(translations=None, sv=None, bags=None, slots=None) -> AddonHarness:
    extra = build_veri({}, {}, "test", translations if translations is not None else TR)
    h = AddonHarness(extra_lua=extra, saved_variables=sv)
    h.mock.items = lua_items(h, ITEMS)
    h.mock.skillTypes = h.to_lua(SKILLS)
    h.mock.abilities = h.to_lua(ABILITIES)
    h.mock.champion = h.to_lua(CHAMPION)
    h.mock.itemSets = h.to_lua(ITEM_SETS)
    G = h.G
    if bags is None:
        bags = {"BAG_WORN": {"size": 3, 1: ROBE}, "BAG_BACKPACK": {"size": 6, 0: POTION},
                "BAG_BANK": {"size": 5, 4: RING}}
    h.mock.bags = h.to_lua({G[name]: content for name, content in bags.items()})
    if slots:
        h.mock.actionSlots = h.to_lua(slots)
    return h


def texts(tooltip) -> list[str]:
    lines = tooltip.lines
    return [lines[i].text for i in range(1, len(lines) + 1)]


def tr_messages(msgs) -> list[dict]:
    return [m for m in msgs if m.get("t") == "tr"]


def requested(msgs, kind) -> list[str]:
    out = []
    for m in tr_messages(msgs):
        out += m.get(kind) or []
    return out


# ---------------------------------------------------------------- kalıp kuralları
class TemplateTests(unittest.TestCase):
    def test_numbers_become_placeholders(self):
        self.assertEqual(template("Deals |cffffff1096|r Flame Damage over 4.5 seconds."),
                         ("Deals {1} Flame Damage over {2} seconds.", ["1096", "4.5"]))
        self.assertEqual(template("Restore 7,582 Health.\r\nCost: 2,300"),
                         ("Restore {1} Health.\nCost: {2}", ["7,582", "2,300"]))
        self.assertEqual(template("  |t32:32:esoui/art/icon.dds|t|H1:item:1|hRing|h of 5.  "),
                         ("Ring of {1}.", ["5"]))
        self.assertEqual(template("No numbers here"), ("No numbers here", []))

    def test_fill_and_placeholder_check(self):
        self.assertEqual(fill("Hasarını %{2} artırır, {1} saniye", ["4", "12"]), "Hasarını %12 artırır, 4 saniye")
        self.assertEqual(fill("{3} yok", ["1"]), " yok")
        self.assertTrue(placeholders_ok("Deals {1} over {2}", "{2} boyunca {1} verir"))
        self.assertFalse(placeholders_ok("Deals {1} over {2}", "{1} verir"))
        self.assertFalse(placeholders_ok("Deals {1}", "{1} ve {3} verir"))


@NEEDS_LUA
class LuaTemplateParityTests(unittest.TestCase):
    def test_lua_template_and_fill_match_python(self):
        h = AddonHarness()
        samples = [
            "Deals |cffffff1096|r Flame Damage over 4.5 seconds.",
            "Restore 7,582 Health.\r\nCost: 2,300",
            "  |t32:32:esoui/art/icon.dds|t|H1:item:1|hRing|h of 5.  ",
            "(2 items) Adds |c00ff001528|r Spell Critical",
            "Ağır zırh 3 parça: 12.5% ve 1,000,000 altın. Sonu 5.",
            "x2 hits, 10x, 3.a, 4,b, 1..2, ,5, .6",
            "",
        ]
        rng = random.Random(11)
        alphabet = ["1", "2", "0", ".", ",", "a", "B", " ", "\n", "\r", "|", "c", "r", "t", "H", "h", "f", "ğ", "%", "{", "}"]
        samples += ["".join(rng.choice(alphabet) for _ in range(rng.randint(0, 40))) for _ in range(600)]
        fy = h.FY
        for s in samples:
            tpl, vals = fy.Template(s)
            want_tpl, want_vals = template(s)
            self.assertEqual(tpl, want_tpl, repr(s))
            self.assertEqual(h.to_py(vals) or [], want_vals, repr(s))
            self.assertEqual(fy.Hash(tpl), lua_hash(want_tpl))
        vals = h.to_lua(["4", "12"])
        self.assertEqual(fy.Fill("Hasarını %{2} artırır, {1} saniye", vals), "Hasarını %12 artırır, 4 saniye")
        self.assertEqual(fy.Fill("{2} ve {1}", vals, "ffffff"), "|cffffff12|r ve |cffffff4|r")
        self.assertEqual(fy.Fill("{3} yok", vals), " yok")


# ---------------------------------------------------------------- oyun içi bilgi kutuları
@NEEDS_LUA
class TooltipTests(unittest.TestCase):
    def test_item_tooltip_turkish_lines_and_hover_request(self):
        h = harness()
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        tt = h.G.ItemTooltip
        tt.SetBagItem(tt, h.G.BAG_WORN, 1)
        lines = texts(tt)
        self.assertEqual(lines[0], "Annenin Kederi Cüppesi")
        self.assertIn("Annenin Kederi", lines)
        self.assertIn("(|cffffff2|r parça) Maksimum Magicka'yı |cffffff1096|r artırır", lines)
        self.assertEqual(lines[-1], "(Bazı bölümlerin Türkçesi hazırlanıyor...)")
        self.assertEqual(len(tt.controls), 1)  # ayırıcı çizgi
        self.assertEqual(tt.lines[1].font, "ZoFontGameBold")
        # eksik bölümler hemen (öncelikli) istenir; aynı kutu tekrar açılınca yeniden istenmez
        tt.SetBagItem(tt, h.G.BAG_WORN, 1)
        msgs = h.run_bridge(4000)
        reqs = tr_messages(msgs)
        self.assertEqual(len(reqs), 1)
        self.assertIs(reqs[0]["h"], True)
        self.assertEqual(sorted(reqs[0]["esya"]), sorted([
            "Woven by the witches of Glenumbra.",
            "({1} items) Adds {2} Spell Critical",
            "Increases Magicka Recovery by {1}%.",
            "Maximum Magicka Enchantment",
            "Adds {1} Maximum Magicka.",
        ]))
        pending = h.to_py(h.G.FerideYoldasSV.cevrilecek)
        self.assertEqual(pending[lua_hash("Adds {1} Maximum Magicka.")], {"k": "esya", "t": "Adds {1} Maximum Magicka."})
        self.assertIsNone(h.FY.errorCount)

    def test_untranslated_item_link_and_popup(self):
        h = harness(translations={})
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        tt = h.G.PopupTooltip
        tt.SetLink(tt, RING)
        self.assertEqual(texts(tt), ["(Türkçesi hazırlanıyor...)"])
        tt.SetLink(tt, "")  # boş bağlantı: hiçbir şey eklenmez
        self.assertEqual(texts(tt), [])
        h.mock.lootLinks = h.to_lua({7: POTION})
        it = h.G.ItemTooltip
        it.SetLootItem(it, 7)
        self.assertEqual(texts(it), ["(Türkçesi hazırlanıyor...)"])
        msgs = h.run_bridge(4000)
        self.assertIn("Restore {1} Health immediately.\nIncrease Max Health by {2}% for {3} seconds.",
                      requested(msgs, "esya"))
        self.assertIn("Ring of the Wild Hunt", requested(msgs, "esya"))

    def test_skill_and_action_bar_tooltips(self):
        slots = {3: {"type": None, "id": 26114}, 4: {"type": None, "id": 5}}
        h = harness(slots=slots)
        h.mock.actionSlots[3].type = h.G.ACTION_TYPE_ABILITY
        h.mock.actionSlots[4].type = h.G.ACTION_TYPE_ITEM
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        st = h.G.SkillTooltip
        st.SetActiveSkill(st, 1, 1, 1, h.G.MORPH_SLOT_MORPH_1, True, False, False, 0, False, False, False, False)
        lines = texts(st)
        self.assertEqual(lines[:2], ["Isıran Dürtmeler", "Amansız bir saldırıyla |cffffff1199|r Fiziksel Hasar verir."])
        self.assertIn("- Magicka'ya dönüşür.", lines)
        self.assertIn("- |cffffff2|r ek vuruş ekler.", lines)
        # override yetenek kimliği
        st.SetActiveSkill(st, 1, 1, 1, h.G.MORPH_SLOT_BASE, True, False, False, 0, False, False, False, False, None, 26792)
        self.assertEqual(texts(st)[0], "Isıran Dürtmeler")
        st.SetPassiveSkill(st, 1, 1, 2, 2, 2, 0, False)  # 2. derece: kendi yetenek kimliği ve sayısı
        self.assertEqual(texts(st), ["Kritik Hasarını %|cffffff12|r artırır.",
                                     "(Bazı bölümlerin Türkçesi hazırlanıyor...)"])
        st.SetSkillLineById(st, 31)
        self.assertEqual(texts(st), ["(Türkçesi hazırlanıyor...)"])
        at = h.G.AbilityTooltip
        at.SetAction(at, 3, h.G.HOTBAR_CATEGORY_PRIMARY)
        self.assertEqual(texts(at)[0], "Delici Darbeler")
        at.SetAction(at, 4, h.G.HOTBAR_CATEGORY_PRIMARY)
        self.assertEqual(texts(at), [])  # eşya yuvası: yetenek değil
        self.assertIsNone(h.FY.errorCount)

    def test_champion_point_tooltip(self):
        h = harness()
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        ct = h.G.ChampionSkillTooltip
        ct.SetChampionSkill(ct, 76, 0, 0, False)
        self.assertEqual(texts(ct), ["Erzakçı", "Yenen yemek ve içeceklerin süresini |cffffff30|r dakika uzatır.",
                                     "Şu anki bonus: |cffffff30|r dakika"])
        self.assertEqual(ct.lines[1].font, "ZoFontGameBold")
        ct.SetChampionSkill(ct, 61, 3, 10, True)  # çevirisi yok: hemen (öncelikli) istenir
        self.assertEqual(texts(ct), ["(Türkçesi hazırlanıyor...)"])
        reqs = tr_messages(h.run_bridge(4000))
        self.assertEqual(len(reqs), 1)
        self.assertIs(reqs[0]["h"], True)
        self.assertEqual(sorted(reqs[0]["yetenek"]), ["Gilded Fingers", "Increases the gold you find by {1}%."])
        self.assertIsNone(h.FY.errorCount)

    def test_set_collection_tooltip(self):
        h = harness(translations=dict(TR, **{"False God's Perfected Sash": "Sahte Tanrı'nın Kusursuz Kuşağı",
                                             "Perfected False God's Devotion": "Kusursuz Sahte Tanrı Bağlılığı"}))
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        tt = h.G.ItemTooltip
        tt.SetItemSetCollectionPieceLink(tt, SASH, False)
        lines = texts(tt)
        self.assertEqual(lines[:2], ["Sahte Tanrı'nın Kusursuz Kuşağı", "Kusursuz Sahte Tanrı Bağlılığı"])
        self.assertIn("(|cffffff2|r parça) Maksimum Magicka'yı |cffffff1096|r artırır", lines)
        self.assertEqual(lines[-1], "(Bazı bölümlerin Türkçesi hazırlanıyor...)")  # 5 parça bonusu henüz yok
        self.assertIsNone(h.FY.errorCount)

    def test_comparison_tooltips_and_status_line(self):
        h = harness(translations=dict(TR, **{"Deadly Inferno Staff": "Ölümcül Ateş Asası",
                                             "Lightning Staff of the Resilient Yokeda": "Dirençli Yokeda'nın Şimşek Asası",
                                             "Celestial": "Göksel"}))
        G = h.G
        items = dict(ITEMS)
        items[STAFF] = {"name": "Ophidian Inferno Staff of Celerity^n", "collectionPiece": True, "style": 3,
                        "tradeSecs": 7020, "compare": [G.EQUIP_SLOT_MAIN_HAND, G.EQUIP_SLOT_BACKUP_MAIN]}
        items[FRONT] = {"name": "Deadly Inferno Staff^n", "bound": True, "reconstructed": True, "collectionPiece": True}
        items[BACK] = {"name": "Lightning Staff of the Resilient Yokeda^n"}
        h.mock.items = lua_items(h, items)
        h.mock.styles = h.to_lua({3: "Celestial"})
        h.mock.collected = h.to_lua({166200: True})
        h.mock.bags = h.to_lua({G.BAG_WORN: {"size": 22, G.EQUIP_SLOT_MAIN_HAND: FRONT, G.EQUIP_SLOT_BACKUP_MAIN: BACK},
                                G.BAG_BACKPACK: {"size": 6, 2: STAFF}})
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        it, c1, c2 = G.ItemTooltip, G.ComparativeTooltip1, G.ComparativeTooltip2
        it.SetBagItem(it, G.BAG_BACKPACK, 2)
        lines = texts(it)
        self.assertIn("Stil: Göksel", lines)
        self.assertIn("Set koleksiyonunda yok: bağlarsan eklenir  ·  "
                      "Takas süresi: |cffffff1 sa 57 dk|r (listedeki oyuncularla)", lines)
        # karşılaştırma kutularını oyun kendisi doldurur; eklenti her birine o yuvada giyilenin Türkçesini ekler
        it.HideComparativeTooltips(it)
        it.ShowComparativeTooltips(it)
        self.assertEqual(texts(c1)[0], "Ölümcül Ateş Asası")
        self.assertIn("Yeniden yapılmış  ·  Bağlı", texts(c1))
        self.assertEqual(texts(c2)[0], "Dirençli Yokeda'nın Şimşek Asası")
        self.assertEqual(c1.equippedSlot, G.EQUIP_SLOT_MAIN_HAND)  # oyunun kendi işleyicisi de çalıştı
        # oyun yuvaları başka sırayla koysa da her kutuya kendi eşyası
        h.mock.compareSwap = True
        it.HideComparativeTooltips(it)
        it.ShowComparativeTooltips(it)
        self.assertEqual(texts(c1)[0], "Dirençli Yokeda'nın Şimşek Asası")
        self.assertEqual(texts(c2)[0], "Ölümcül Ateş Asası")
        # tek yuvada eşya: ikinci kutu gizli kalır, ona satır eklenmez
        h.mock.compareSwap = False
        h.mock.bags[G.BAG_WORN][G.EQUIP_SLOT_BACKUP_MAIN] = None
        it.HideComparativeTooltips(it)
        it.ShowComparativeTooltips(it)
        self.assertEqual(texts(c1)[0], "Ölümcül Ateş Asası")
        self.assertTrue(c2.hidden)
        self.assertEqual(texts(c2), [])
        self.assertIsNone(h.FY.errorCount)

    def test_item_property_lines(self):
        h = harness(translations={**TR, "Perfected Pearlescent Cuirass": "Kusursuz İnci Göğüslük",
                                  "Maximum Health Enchantment": "Maksimum Can Efsunu"})
        G = h.G
        h.mock["items"][CUIRASS] = h.to_lua({
            "name": "Perfected Pearlescent Cuirass^n", "itemType": G.ITEMTYPE_ARMOR, "equipType": G.EQUIP_TYPE_CHEST,
            "armorType": G.ARMORTYPE_HEAVY, "armor": 2772, "level": 50, "cp": 160,
            "quality": G.ITEM_DISPLAY_QUALITY_LEGENDARY,
            "trait": [G.ITEM_TRAIT_TYPE_ARMOR_DIVINES, "Increases Mundus Stone effects by |cffffff7.5|r%."],
            "enchant": ["Maximum Health Enchantment", "Adds |cffffff868|r Maximum Health."]})
        h.mock["items"][SWORD] = h.to_lua({
            "name": "Iron Sword^n", "itemType": G.ITEMTYPE_WEAPON, "equipType": G.EQUIP_TYPE_ONE_HAND,
            "weaponType": G.WEAPONTYPE_SWORD, "power": 1335, "level": 50, "quality": G.ITEM_DISPLAY_QUALITY_ARCANE,
            "trait": [G.ITEM_TRAIT_TYPE_WEAPON_SHARPENED, "Increases Physical and Spell Penetration by |cffffff1376|r."]})
        h.mock["items"][SHIELD] = h.to_lua({
            "name": "Oak Shield^n", "itemType": G.ITEMTYPE_ARMOR, "equipType": G.EQUIP_TYPE_OFF_HAND,
            "weaponType": G.WEAPONTYPE_SHIELD, "armor": 1720, "level": 50})
        h.mock["items"][AMULET] = h.to_lua({"name": "Odd Amulet^n", "itemType": G.ITEMTYPE_ARMOR,
                                         "equipType": G.EQUIP_TYPE_NECK, "trait": [99, ""]})
        h.mock.strings["SI_ITEMTRAITTYPE99"] = "Mysterious"
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        tt = G.ItemTooltip
        tt.SetLink(tt, CUIRASS)
        self.assertEqual(texts(tt), [
            "Kusursuz İnci Göğüslük",
            "Göğüs  ·  Ağır zırh  ·  Efsanevi",
            "Zırh |cffffff2772|r  ·  Seviye |cffffff50|r  ·  Şampiyon puanı |cffffff160|r",
            "Maksimum Can Efsunu",
            "Özellik: İlahi",
            "(Bazı bölümlerin Türkçesi hazırlanıyor...)",
        ])
        self.assertEqual((tt.lines[2].font, tt.lines[4].font), ("ZoFontGame", "ZoFontGameBold"))
        tt.SetLink(tt, SWORD)
        self.assertEqual(texts(tt)[:3], ["Kılıç  ·  Tek el  ·  Üstün", "Hasar |cffffff1335|r  ·  Seviye |cffffff50|r",
                                         "Özellik: Bilenmiş"])
        tt.SetLink(tt, SHIELD)  # kalkan: zırh türünde ama silah türü kalkan
        self.assertEqual(texts(tt)[:2], ["Kalkan  ·  Yan el", "Zırh |cffffff1720|r  ·  Seviye |cffffff50|r"])
        # tabloda olmayan özellik: oyunun İngilizce adı hemen istenir, Türkçesi gelince o yazılır
        tt.SetLink(tt, AMULET)
        self.assertEqual(texts(tt), ["Kolye", "Özellik: Mysterious", "(Bazı bölümlerin Türkçesi hazırlanıyor...)"])
        msgs = h.run_bridge(3000)
        self.assertIn("Mysterious", requested(msgs, "esya"))
        self.assertIn("Odd Amulet", requested(msgs, "esya"))
        G.FerideYoldas_Veri.kalip[lua_hash("Mysterious")] = "Gizemli"
        tt.SetLink(tt, AMULET)
        self.assertEqual(texts(tt)[:2], ["Kolye", "Özellik: Gizemli"])
        self.assertIsNone(h.FY.errorCount, h.FY.lastError)

    def test_skill_property_lines(self):
        h = harness()
        G = h.G
        h.mock.abilities[40001] = h.to_lua({"name": "Puncturing Strikes", "stats": {
            "cast": 0, "target": "Enemy", "range": 2800, "cost": 2700, "mechanic": G.COMBAT_MECHANIC_FLAGS_MAGICKA}})
        h.mock.abilities[40002] = h.to_lua({"name": "Biting Jabs", "stats": {
            "channeled": True, "cast": 1500, "target": "Cone", "minRange": 700, "range": 2800, "radius": 800,
            "angle": 250, "duration": 10000, "cooldown": 4000, "cost": 300, "perTick": True, "freq": 1000,
            "mechanic": G.COMBAT_MECHANIC_FLAGS_STAMINA}})
        h.mock.abilities[40003] = h.to_lua({"name": "Strange Aura", "stats": {
            "target": "Self and nearby allies", "toggled": True}})
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        at = G.AbilityTooltip
        at.SetAbilityId(at, 40001)
        self.assertEqual(texts(at), [
            "Delici Darbeler",
            "Kullanım süresi: Anında  ·  Hedef: Düşman  ·  Menzil: |cffffff28|r metre",
            "Maliyet: |cffffff2700|r Magicka",
        ])
        at.SetAbilityId(at, 40002)
        self.assertEqual(texts(at), [
            "Isıran Dürtmeler",
            "Kanallama süresi: |cffffff1,5|r saniye  ·  Hedef: Koni  ·  Menzil: |cffffff7|r-|cffffff28|r metre",
            "Alan: |cffffff8|r x |cffffff5|r metre  ·  Süre: |cffffff10|r saniye  ·  Bekleme süresi: |cffffff4|r saniye",
            "Maliyet: |cffffff300|r Stamina / |cffffff1|r saniye",
        ])
        at.SetAbilityId(at, 40003)
        self.assertEqual(texts(at), ["Hedef: Self and nearby allies  ·  Süre: Açılıp kapatılır",
                                     "(Bazı bölümlerin Türkçesi hazırlanıyor...)"])
        msgs = h.run_bridge(3000)
        self.assertIn("Self and nearby allies", requested(msgs, "yetenek"))
        self.assertIsNone(h.FY.errorCount, h.FY.lastError)

    def test_off_switch_and_status(self):
        h = harness()
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        h.slash("kutu kapat")
        tt = h.G.ItemTooltip
        tt.SetBagItem(tt, h.G.BAG_WORN, 1)
        self.assertEqual(texts(tt), [])
        h.slash("kutu ac")
        tt.SetBagItem(tt, h.G.BAG_WORN, 1)
        self.assertEqual(texts(tt)[0], "Annenin Kederi Cüppesi")
        h.slash("durum")
        self.assertTrue(any("Yetenek/eşya Türkçesi: 12 hazır" in p for p in h.printed()), h.printed())

    def test_hook_error_never_breaks_game_tooltip(self):
        h = harness()
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        h.lua.execute('GetItemLinkName = function() error("oyun API hatası") end')
        tt = h.G.ItemTooltip
        tt.SetBagItem(tt, h.G.BAG_WORN, 1)  # hata dışarı taşmaz
        self.assertEqual(tt.last[1], "SetBagItem")  # oyunun kendi işlevi çalıştı
        self.assertEqual(texts(tt), [])
        self.assertGreaterEqual(h.FY.errorCount, 1)

    def test_addon_works_when_old_file_list_skips_tooltips(self):
        # Oyun açıkken güncellenip yalnızca /reloadui yapılırsa ESO eski dosya listesini kullanır:
        # yeni Main.lua, Tooltips.lua olmadan da hatasız çalışmalı.
        h = AddonHarness(skip_files=("src/Tooltips.lua",))
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        h.fire("EVENT_PLAYER_ACTIVATED", True)
        msgs = h.run_bridge(12000)
        self.assertTrue(any(m.get("t") == "hello" for m in msgs))
        h.slash("durum")
        h.slash("kutu kapat")
        h.fire("EVENT_INVENTORY_SINGLE_SLOT_UPDATE", h.G.BAG_BACKPACK, 0, True)
        self.assertIsNone(h.FY.errorCount, h.FY.lastError)

    def test_sade_letters(self):
        h = harness()
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        h.slash("harf sade")
        tt = h.G.ItemTooltip
        tt.SetBagItem(tt, h.G.BAG_WORN, 1)
        # sade kip yalnızca oyun yazı tipinde olmayan ğ ş ı harflerini değiştirir
        self.assertIn("(|cffffff2|r parça) Maksimum Magicka'yi |cffffff1096|r artirir", texts(tt))


# ---------------------------------------------------------------- karakterin yetenek ve eşyalarını tarama
@NEEDS_LUA
class ScanTests(unittest.TestCase):
    def test_scan_sends_missing_templates_in_order_and_saves_them(self):
        sv = {"cevrilecek": {lua_hash("Puncturing Strikes"): {"k": "yetenek", "t": "Puncturing Strikes"},
                             "eski": {"k": "esya", "t": "Old item"}}}
        h = harness(sv=sv)
        h.mock.champion = h.to_lua([])
        h.mock.itemSets = h.to_lua([])
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        h.FY.Tooltips.SCAN_OVER_BRIDGE = True  # eski yol: tarama köprüden de gönderir (varsayılan kapalı)
        pending = h.to_py(h.G.FerideYoldasSV.cevrilecek)
        self.assertNotIn(lua_hash("Puncturing Strikes"), pending)  # Türkçesi gelmiş: silindi
        self.assertIn("eski", pending)
        h.fire("EVENT_PLAYER_ACTIVATED", True)
        msgs = h.run_bridge(40000)
        skills = requested(msgs, "yetenek")
        items = requested(msgs, "esya")
        self.assertTrue(tr_messages(msgs))
        self.assertFalse(any(m.get("h") for m in tr_messages(msgs)))
        self.assertEqual(len(skills), len(set(skills)))
        self.assertEqual(set(skills), {
            "Aedric Spear",
            "Launch a relentless assault, dealing {1} Physical Damage to enemies in front of you.",
            "Puncturing Sweep", "Heals you for {1}% of the damage dealt.",
            "Piercing Spear",
            "Radial Sweep", "Deals {1} Magic Damage over {2} seconds.",
        })
        self.assertEqual(set(items), {
            "Woven by the witches of Glenumbra.", "({1} items) Adds {2} Spell Critical",
            "Increases Magicka Recovery by {1}%.", "Maximum Magicka Enchantment", "Adds {1} Maximum Magicka.",
            "Essence of Health", "Restore {1} Health immediately.\nIncrease Max Health by {2}% for {3} seconds.",
            "Ring of the Wild Hunt", "Hunt or be hunted.",
        })
        # sıra: giyilenler, satın alınmış yetenekler, çanta, kalanlar, banka
        self.assertLess(items.index("Adds {1} Maximum Magicka."), items.index("Essence of Health"))
        self.assertLess(items.index("Essence of Health"), items.index("Ring of the Wild Hunt"))
        self.assertLess(skills.index("Puncturing Sweep"), skills.index("Radial Sweep"))
        pending = h.to_py(h.G.FerideYoldasSV.cevrilecek)
        self.assertEqual(len(pending), len(skills) + len(items) + 1)
        self.assertEqual(h.mock.UpdateCount(), 1)  # tarama bitti, yalnızca köprü kaldı
        self.assertIsNone(h.FY.errorCount)
        # yeni eşya gelince yalnızca o istenir
        h.mock.bags[h.G.BAG_BACKPACK][3] = NEW_ITEM
        h.fire("EVENT_INVENTORY_SINGLE_SLOT_UPDATE", h.G.BAG_BACKPACK, 3, True)
        more = h.run_bridge(3000)
        self.assertEqual(requested(more, "esya"), ["Rusty Dagger"])

    def test_small_chunks_and_dialog_not_delayed(self):
        h = harness(translations={})
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        h.FY.Tooltips.SCAN_OVER_BRIDGE = True
        h.FY.Tooltips.CHUNK_BYTES = 30
        h.fire("EVENT_PLAYER_ACTIVATED", True)
        h.run_bridge(9000)  # tarama 8 sn sonra başladı, parça parça gönderiliyor
        self.assertGreater(h.FY.Tooltips.OutboxLeft(), 0)
        h.mock.interact.name = "Captain Rolston"
        h.mock.chatter.greeting = "Keep your voice down."
        h.mock.chatter.options = h.to_lua([])
        h.fire("EVENT_CHATTER_BEGIN", 0, 0)
        got = h.run_bridge(2500)
        self.assertTrue(any(m.get("t") == "dialog" for m in got))
        msgs = got + h.run_bridge(60000)
        self.assertEqual(h.FY.Tooltips.OutboxLeft(), 0)
        self.assertGreater(len(tr_messages(msgs)), 5)
        self.assertIn("Mother's Sorrow Robe", requested(h.messages, "esya"))

    def test_default_scan_is_quiet_and_covers_champion_points_and_all_sets(self):
        h = harness(translations={})
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        self.assertFalse(h.FY.Tooltips.SCAN_OVER_BRIDGE)
        h.fire("EVENT_PLAYER_ACTIVATED", True)
        msgs = h.run_bridge(60000)
        # tarama köprü şeridini meşgul etmez: eksikler oyunun kayıt dosyasıyla (SavedVariables) gider
        self.assertEqual(tr_messages(msgs), [])
        self.assertIsNone(h.FY.Tooltips.scan)
        pending = {v["t"]: v["k"] for v in h.to_py(h.G.FerideYoldasSV.cevrilecek).values()}
        for text in ("Rationer", "Increases the duration of consumed food and drink by {1} minutes.",
                     "Current bonus: {1} minutes", "Gilded Fingers", "Increases the gold you find by {1}%.",
                     "Puncturing Strikes"):
            self.assertEqual(pending.get(text), "yetenek", text)
        # oyuncuda olmayan set de (koleksiyondan): parça adı, set adı ve bonuslar
        for text in ("False God's Perfected Sash", "Perfected False God's Devotion",
                     "({1} items) Reduces the cost of your Ultimate abilities by {2}%.", "Mother's Sorrow"):
            self.assertEqual(pending.get(text), "esya", text)
        self.assertNotIn("", pending)
        self.assertIsNone(h.FY.errorCount)
        # bakılan bilgi kutusu yine hemen istenir
        tt = h.G.ItemTooltip
        tt.SetLink(tt, NEW_ITEM)
        reqs = tr_messages(h.run_bridge(4000))
        self.assertEqual([r["esya"] for r in reqs], [["Rusty Dagger"]])

    def test_scan_skipped_when_switched_off(self):
        h = harness(translations={}, sv={"ayarlar": {"bilgiKutusu": False}})
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        h.fire("EVENT_PLAYER_ACTIVATED", True)
        msgs = h.run_bridge(20000)
        self.assertEqual(tr_messages(msgs), [])


# ---------------------------------------------------------------- uygulama tarafı
class LuaGenTemplateTests(unittest.TestCase):
    def test_kalip_table(self):
        text = build_veri({"Wolves": "Kurtlar"}, {}, "x", {"Deals {1} Flame Damage.": "{1} Ateş Hasarı verir."})
        self.assertIn('["' + lua_hash("Deals {1} Flame Damage.") + '"] = "{1} Ateş Hasarı verir."', text)
        if lua51 is None:
            self.skipTest("lupa yok")
        L = lua51.LuaRuntime()
        L.execute(text)
        v = L.globals().FerideYoldas_Veri
        self.assertEqual(v.kalip[lua_hash("Deals {1} Flame Damage.")], "{1} Ateş Hasarı verir.")
        self.assertEqual(v.ceviri[lua_hash("Wolves")], "Kurtlar")


class StateTemplateTests(unittest.TestCase):
    def test_bridge_message_and_savedvars(self):
        st = GameState()
        v = st.version
        ch = st.apply({"t": "tr", "yetenek": ["Deals {1}"], "esya": ["Ring", 5, ""], "h": True})
        self.assertEqual(ch, [("tr", {"yetenek": ["Deals {1}"], "esya": ["Ring"], "acil": True})])
        self.assertEqual(st.version, v)  # oyun durumu değişmedi
        self.assertEqual(st.apply({"t": "tr"}), [])
        root = {"cevrilecek": {"a": {"k": "yetenek", "t": "X {1}"}, "b": {"k": "esya", "t": "Y"},
                               "c": {"k": "baska", "t": "Z"}, "d": "bozuk"}}
        ch = st.apply_savedvars(root)
        self.assertEqual(ch, [("tr", {"yetenek": ["X {1}"], "esya": ["Y"], "acil": False, "kayit": True})])


def _template_reply(body):
    user = body["messages"][-1]["content"]
    good = {
        "Deals {1} Flame Damage.": "{1} Ateş Hasarı verir.",
        "({1} items) Adds {2} Maximum Magicka": "({1} parça) Maksimum Magicka'yı {2} artırır",
        "Bad {1} and {2}": "Kötü {1}",
    }
    if "numaralı" in user:
        out = []
        for ln in user.splitlines():
            m = re.match(r"^(\d+)\) (.*)$", ln)
            if m:
                src = m.group(2)
                tr = good.get(src, "TR:" + src)
                if src.startswith("({1} items)"):
                    tr = "({1} parça) Maksimum Magicka"  # toplu çeviride {2} kayboldu
                out.append(f"{m.group(1)}) {tr}")
        return "\n".join(out)
    src = user.split("<<<", 1)[1].rsplit(">>>", 1)[0].strip()
    return "<<<" + good.get(src, "TR:" + src) + ">>>"


class TranslatorTemplateTests(unittest.TestCase):
    def test_batches_validation_retry_and_veri(self):
        from feride_yoldas.config import Settings
        from feride_yoldas.llm import ServerLocks
        from feride_yoldas.translate import TranslationCache, Translator

        with tempfile.TemporaryDirectory() as tmp, FakeLLM(_template_reply) as fake:
            settings = Settings(Path(tmp) / "ayarlar.json")
            settings.update({"llm": {"profiller": [fake.profile(ad="ceviri")], "sohbet_profili": 0,
                                     "ceviri_profili": 0, "zaman_asimi": 5}})
            cache = TranslationCache(Path(tmp) / "c.sqlite")
            addon = Path(tmp) / "addon"
            addon.mkdir()
            tr = Translator(settings, cache, ServerLocks(), {"Flame Damage": "Alev Hasarı"},
                            addon_dir_fn=lambda: addon)
            multi = "Restore {1} Health.\nIncrease Max Health by {2}%."
            n = tr.request_templates(["Deals {1} Flame Damage.", "({1} items) Adds {2} Maximum Magicka",
                                      "Bad {1} and {2}", multi, "{1}", "Deals {1} Flame Damage."], "esya", prio=5)
            self.assertEqual(n, 4)  # tekrar ve harfsiz kalıp elenir
            self.assertEqual(tr.template_queue(), 4)
            self.assertEqual(tr.request_templates(["x"], "gorev"), 0)  # bilinmeyen tür
            tr.start()
            try:
                deadline = time.time() + 20
                while tr.template_queue() and time.time() < deadline:
                    time.sleep(0.05)
                self.assertEqual(tr.template_queue(), 0)
            finally:
                tr.stop()
                tr.join(10)
            self.assertEqual(cache.get_template("Deals {1} Flame Damage."), "{1} Ateş Hasarı verir.")
            self.assertEqual(cache.get_template("({1} items) Adds {2} Maximum Magicka"),
                             "({1} parça) Maksimum Magicka'yı {2} artırır")  # tek başına yeniden çevrildi
            self.assertEqual(cache.get_template(multi), "TR:" + multi)  # <<< >>> ayıklandı
            self.assertIsNone(cache.get_template("Bad {1} and {2}"))  # yer tutucu kayıp: saklanmaz
            self.assertIsNone(cache.get("Deals {1} Flame Damage."))  # görev çevirileriyle karışmaz
            self.assertEqual(tr.request_templates(["Bad {1} and {2}"], "esya"), 0)  # bu oturumda yeniden denenmez
            self.assertEqual(cache.count_templates(), {"esya": 3})
            users = [r["messages"][-1]["content"] for r in fake.requests]
            batch = [u for u in users if "numaralı" in u]
            self.assertEqual(len(batch), 1)
            self.assertIn("Flame Damage = Alev Hasarı", batch[0])  # kullanıcı sözlüğü oyun terimini ezer
            self.assertIn("({1} items) = ({1} parça)", batch[0])
            self.assertNotIn(multi.replace("\n", " "), batch[0])
            self.assertTrue(any(multi in u and "<<<" in u for u in users))  # çok satırlı: tek başına
            self.assertIn("yer tutucular", fake.requests[0]["messages"][0]["content"])
            path = tr.maybe_write_veri(force=True)
            text = Path(path).read_text(encoding="utf-8")
            self.assertIn('["' + lua_hash("Deals {1} Flame Damage.") + '"] = "{1} Ateş Hasarı verir."', text)
            cache.db.close()


IDENTITY_FIRST = {"Shadow Cloak", "Soul Trap", "Grand Healing", "Mehrunes Dagon"}
STRICT_ANSWERS = {"Shadow Cloak": "Gölge Pelerini", "Soul Trap": "Ruh Tuzağı", "Grand Healing": "Büyük İyileştirme",
                  "With a two-handed weapon equipped": "İki elli silah kuşanılmışken"}


def _stubborn_reply(body):
    """Adları ilk denemede (toplu ya da tek) İngilizce bırakan model; açık talimatla çevirir."""
    user = body["messages"][-1]["content"]
    if "numaralı" in user:
        return "\n".join(f"{m.group(1)}) {m.group(2)}" for m in re.finditer(r"(?m)^(\d+)\) (.*)$", user))
    src = user.split("<<<", 1)[1].rsplit(">>>", 1)[0].strip()
    if src in IDENTITY_FIRST and "İngilizce bırakma" not in user:
        return "<<<" + src + ">>>"
    return "<<<" + STRICT_ANSWERS.get(src, src) + ">>>"


class TemplateQualityTests(unittest.TestCase):
    def test_untranslated_names_caps_headers_and_old_entries(self):
        from feride_yoldas.config import Settings
        from feride_yoldas.llm import ServerLocks
        from feride_yoldas.translate import TranslationCache, Translator

        with tempfile.TemporaryDirectory() as tmp, FakeLLM(_stubborn_reply) as fake:
            settings = Settings(Path(tmp) / "ayarlar.json")
            settings.update({"llm": {"profiller": [fake.profile(ad="ceviri")], "sohbet_profili": 0,
                                     "ceviri_profili": 0, "zaman_asimi": 5}})
            cache = TranslationCache(Path(tmp) / "c.sqlite")
            # eski sürümden: İngilizce bırakılmış ad, özel ad olduğu anlaşılmış ad, düzgün çeviri
            cache.put_template("Grand Healing", "Grand Healing", "eski", "yetenek")
            cache.put_template("Vivec", "Vivec", "eski|ayni", "yetenek")
            cache.put_template("Deals {1} Flame Damage.", "{1} Ateş Hasarı verir.", "eski", "yetenek")
            tr = Translator(settings, cache, ServerLocks(), {})
            self.assertEqual(tr.retry_untranslated(), 1)  # yalnızca İngilizce bırakılmış ad yeniden sırada
            self.assertIsNone(cache.get_template("Grand Healing"))
            self.assertEqual(cache.get_template("Vivec"), "Vivec")
            caps = "WITH A TWO-HANDED WEAPON EQUIPPED"
            tr.request_templates(["Shadow Cloak"], "yetenek", prio=1)  # tek başına
            tr.request_templates(["Soul Trap", caps, "Mehrunes Dagon"], "yetenek", prio=2)  # toplu
            tr.start()
            try:
                deadline = time.time() + 20
                while tr.template_queue() and time.time() < deadline:
                    time.sleep(0.05)
                self.assertEqual(tr.template_queue(), 0)
            finally:
                tr.stop()
                tr.join(10)
            self.assertEqual(cache.get_template("Shadow Cloak"), "Gölge Pelerini")
            self.assertEqual(cache.get_template("Soul Trap"), "Ruh Tuzağı")
            self.assertEqual(cache.get_template("Grand Healing"), "Büyük İyileştirme")
            self.assertEqual(cache.get_template(caps), "İKİ ELLİ SİLAH KUŞANILMIŞKEN")  # Türkçe büyük harf
            self.assertEqual(cache.get_template("Mehrunes Dagon"), "Mehrunes Dagon")  # özel ad: aynen
            users = [r["messages"][-1]["content"] for r in fake.requests]
            self.assertFalse(any(caps in u for u in users))  # model başlığı cümle gibi gördü
            self.assertTrue(any("With a two-handed weapon equipped" in u for u in users))
            self.assertEqual(sum("İngilizce bırakma" in u for u in users), 4)  # her ad için tek açık deneme
            self.assertIn("Major Brutality (Büyük Vahşet)", fake.requests[0]["messages"][0]["content"])
            self.assertEqual(tr.retry_untranslated(), 0)  # özel ad işaretli: yeniden istenmez
            cache.db.close()


class AppTemplateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="feride-kalip-")
        self.old_env = os.environ.get("FERIDE_YOLDAS_VERI")
        os.environ["FERIDE_YOLDAS_VERI"] = str(Path(self.tmp) / "veri")
        from feride_yoldas.app import FerideApp
        from feride_yoldas.config import Settings

        self.app = FerideApp(Settings(Path(self.tmp) / "ayarlar.json"), bridge_source=lambda: None,
                             game_running_fn=lambda: False, eso_process_fn=lambda: False,
                             game_focused_fn=lambda: False)
        self.calls = []
        self.app.translator.request_templates = lambda texts, kind, prio=45: self.calls.append((list(texts), kind, prio))

    def tearDown(self):
        self.app.close()
        if self.old_env is None:
            os.environ.pop("FERIDE_YOLDAS_VERI", None)
        else:
            os.environ["FERIDE_YOLDAS_VERI"] = self.old_env
        import shutil
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_requests_are_queued_by_priority(self):
        app = self.app
        sub = app.hub.subscribe()
        app.on_bridge_message({"t": "tr", "yetenek": ["A {1}"], "esya": ["B"], "h": True})
        self.assertEqual(self.calls, [(["A {1}"], "yetenek", 3), (["B"], "esya", 3)])
        self.assertTrue(sub.empty())  # ekranda değişen bir şey yok: durum olayı yayınlanmaz
        self.calls.clear()
        app.on_bridge_message({"t": "tr", "esya": ["C"]})
        app._on_savedvars({"cevrilecek": {"x": {"k": "yetenek", "t": "D"}}})
        self.assertEqual(self.calls, [(["C"], "esya", 45), (["D"], "yetenek", 46)])
        self.calls.clear()
        app.settings.update({"ceviri": {"yetenek_esya": False}})
        app.on_bridge_message({"t": "tr", "esya": ["E"]})
        self.assertEqual(self.calls, [])

    def test_reload_notice_is_rate_limited(self):
        app = self.app
        sub = app.hub.subscribe()
        queue_left = [0]
        app.translator.template_queue = lambda: queue_left[0]

        def translated(k):
            for _ in range(k):
                app._on_translation_event({"tur": "kalip", "anahtar": "a", "kaynak": "x", "metin": "y", "kind": "esya"})

        def written():
            app._on_translation_event({"tur": "veri_yazildi", "yol": "p", "adet": 0, "kalip": 1})

        translated(3)
        self.assertTrue(sub.empty())  # tek tek arayüze gönderilmez
        written()
        self.assertIn("(3 yeni)", app.notice["metin"])
        self.assertIn("/reloadui", app.notice["metin"])
        app.notice = None
        translated(1)
        written()
        self.assertIsNone(app.notice)  # 10 dakika dolmadı
        app.template_notice_at -= 601
        queue_left[0] = 40
        written()
        self.assertIsNone(app.notice)  # kuyruk sürüyor ve 100'den az
        translated(120)
        app.template_notice_at -= 300
        written()
        self.assertIn("(121 yeni)", app.notice["metin"])


if __name__ == "__main__":
    unittest.main()
