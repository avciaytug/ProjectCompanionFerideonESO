"""Eklentinin gerçek Lua 5.1 içinde, katı ESO API taklidiyle uçtan uca testleri."""
from __future__ import annotations

import json
import random
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from luaharness import ADDON, AddonHarness, lua51, manifest_files  # noqa: E402

from feride_yoldas import luasv  # noqa: E402
from feride_yoldas.hashing import lua_hash  # noqa: E402
from feride_yoldas.luagen import build_veri  # noqa: E402

NEEDS_LUA = unittest.skipIf(lua51 is None, "lupa (Lua 5.1) kurulu değil")


def started(**kw) -> AddonHarness:
    h = AddonHarness(**kw)
    h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
    h.fire("EVENT_PLAYER_ACTIVATED", True)
    return h


def by_type(msgs, t):
    return [m for m in msgs if m.get("t") == t]


@NEEDS_LUA
class LoadTests(unittest.TestCase):
    def test_manifest_files_exist(self):
        for name in manifest_files():
            self.assertTrue((ADDON / name).is_file(), name)

    def test_loads_in_strict_mode_and_registers(self):
        h = AddonHarness()
        # Başka eklentinin yüklenme olayı yok sayılmalı.
        h.fire("EVENT_ADD_ON_LOADED", "BaskaEklenti")
        self.assertFalse(h.mock.HasHandler("EVENT_PLAYER_ACTIVATED"))
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        for ev in ("EVENT_PLAYER_ACTIVATED", "EVENT_QUEST_ADDED", "EVENT_CHATTER_BEGIN", "EVENT_CONVERSATION_UPDATED",
                   "EVENT_QUEST_OFFERED", "EVENT_QUEST_COMPLETE_DIALOG", "EVENT_SHOW_BOOK", "EVENT_ZONE_CHANGED"):
            self.assertTrue(h.mock.HasHandler(ev), ev)
        self.assertIsNotNone(h.G.SLASH_COMMANDS["/feride"])
        self.assertEqual(h.mock.UpdateCount(), 1)  # köprü güncellemesi
        for fn in h.bindings_handlers():
            self.assertIsNotNone(h.G[fn], fn)
        self.assertEqual(h.FY.errorCount, None)

    def test_saved_variables_kept(self):
        sv = {"ayarlar": {"hucre": 6, "harf": "sade"}, "yapistirilan": "eski"}
        h = AddonHarness(saved_variables=sv)
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        self.assertEqual(h.FY.settings.hucre, 6)
        self.assertEqual(h.FY.settings.harf, "sade")
        self.assertEqual(h.FY.settings.bekleme, 250)  # eksik ayar varsayılandan
        self.assertEqual(h.G.FerideYoldasSV.yapistirilan, "eski")


@NEEDS_LUA
class ScenarioTests(unittest.TestCase):
    def scenario(self, h: AddonHarness):
        fx = h.fixture
        h.run_bridge(4000)
        # NPC selamı
        h.mock.interact.name = fx["dialog"]["npc"]
        h.mock.interact.caption = fx["dialog"]["caption"]
        h.mock.chatter.greeting = fx["dialog"]["greeting"]
        h.mock.chatter.options = h.to_lua(fx["dialog"]["options"])
        h.fire("EVENT_CHATTER_BEGIN", len(fx["dialog"]["options"]), 0)
        h.run_bridge(1500)
        h.fire("EVENT_CONVERSATION_UPDATED", fx["conversation"], 1)
        h.mock.offer.dialog = fx["offer"]["dialog"]
        h.mock.offer.response = fx["offer"]["response"]
        h.fire("EVENT_QUEST_OFFERED")
        h.fire("EVENT_CHATTER_END")
        h.run_bridge(2000)
        # görev ilerlemesi
        h.mock.quests[3].steps[1].conds[1].n = 3
        h.fire("EVENT_QUEST_CONDITION_COUNTER_CHANGED", 3, "Wolves at the Door")
        h.fire("EVENT_QUEST_ADVANCED", 1, "The Lion's Den", False, False, True)
        # kitap, NPC sözü, altyazı, bölge
        h.fire("EVENT_SHOW_BOOK", fx["book"]["title"], fx["book"]["body"], 1, True, 77)
        h.fire("EVENT_CHAT_MESSAGE_CHANNEL", h.G.CHAT_CHANNEL_MONSTER_SAY, fx["npc_say"]["from"], fx["npc_say"]["text"], False, "")
        h.fire("EVENT_CHAT_MESSAGE_CHANNEL", h.G.CHAT_CHANNEL_SAY, "Oyuncu", "selam", False, "@biri")
        h.fire("EVENT_SHOW_SUBTITLE", 1, fx["subtitle"]["speaker"], fx["subtitle"]["text"])
        h.mock.zone.sub = "Lion Guard Redoubt"
        h.fire("EVENT_ZONE_CHANGED", "Glenumbra", "Lion Guard Redoubt", True, 3, 99)
        # oyundan soru
        h.slash("Kaptan bana güveniyor mu sence?")
        # görev bitiş diyaloğu
        h.mock.ending[1] = h.to_lua(fx["ending"])
        h.fire("EVENT_QUEST_COMPLETE_DIALOG", 1)
        h.run_bridge(14000)
        return h.messages

    def test_full_scenario_end_to_end(self):
        h = started()
        msgs = self.scenario(h)
        fx = h.fixture
        self.assertEqual(h.FY.errorCount, None, h.FY.lastError)
        self.assertEqual(h.decode_failures, 0)
        types = {m["t"] for m in msgs}
        for t in ("hello", "player", "zone", "quests", "quest", "dialog", "dialog_end", "event", "book", "npc", "ask"):
            self.assertIn(t, types)

        hello = by_type(msgs, "hello")[0]
        self.assertEqual(hello["api"], 101051)
        self.assertEqual(hello["lang"], "en")

        player = by_type(msgs, "player")[0]
        self.assertEqual(player["name"], "Aelin Sarethi")  # ^F temizlendi
        self.assertEqual(player["alliance"], "Daggerfall Covenant")

        quests = {q["i"]: q for q in by_type(msgs, "quest")}
        lion = quests[1]
        self.assertTrue(lion["focus"])
        texts = json.dumps(lion)
        self.assertNotIn("Hidden condition", texts)  # gizli adım sızmamalı
        self.assertIn("Search the guard barracks for clues", texts)
        wolves = [q for q in by_type(msgs, "quest") if q["i"] == 3]
        self.assertEqual(wolves[-1]["steps"][0]["c"][0]["n"], 3)  # sayaç güncellendi

        dialogs = by_type(msgs, "dialog")
        kinds = [d["kind"] for d in dialogs]
        for k in ("greeting", "conversation", "offer", "complete"):
            self.assertIn(k, kinds)
        greet = [d for d in dialogs if d["kind"] == "greeting"][0]
        self.assertEqual(greet["npc"], "Captain Rolston")
        self.assertEqual(greet["text"], fx["dialog"]["greeting"])
        self.assertEqual([o["t"] for o in greet["opts"]], [o["t"] for o in fx["dialog"]["options"]])
        offer = [d for d in dialogs if d["kind"] == "offer"][0]
        self.assertEqual(offer["opts"][0]["t"], fx["offer"]["response"])
        done = [d for d in dialogs if d["kind"] == "complete"][0]
        self.assertEqual(done["quest"], "The Lion's Den")
        self.assertEqual(done["text"], fx["ending"]["dialog"])

        book = by_type(msgs, "book")[0]
        self.assertEqual(book["body"], fx["book"]["body"])  # satır sonu ve tırnaklar korunur
        npc = by_type(msgs, "npc")
        self.assertEqual({n["ch"] for n in npc}, {"say", "subtitle"})  # oyuncu sohbeti alınmaz
        ask = by_type(msgs, "ask")[0]
        self.assertEqual(ask["text"], "Kaptan bana güveniyor mu sence?")
        zones = by_type(msgs, "zone")
        self.assertEqual(zones[-1]["sub"], "Lion Guard Redoubt")
        events = {e["e"] for e in by_type(msgs, "event")}
        self.assertIn("quest_advanced", events)
        self.assertIn("zone", events)

    def test_savedvariables_snapshot_roundtrip(self):
        """Eklentinin SV tablosu ESO biçiminde yazılınca Python okuyucusu aynısını geri okumalı."""
        h = started()
        self.scenario(h)
        sv = h.to_py(h.G.FerideYoldasSV)
        char = sv["karakterler"][h.mock.charId]
        self.assertEqual(sv["sonKarakter"], h.mock.charId)
        self.assertEqual(len(char["gorevler"]), 2)
        self.assertEqual(char["odak"], 1)
        self.assertEqual(char["bolge"]["sub"], "Lion Guard Redoubt")
        self.assertGreaterEqual(len(char["konusmalar"]), 4)
        self.assertEqual(char["kitaplar"][0]["title"], h.fixture["book"]["title"])
        self.assertEqual(char["sorular"][0]["text"], "Kaptan bana güveniyor mu sence?")
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "FerideYoldas.lua"
            path.write_text(luasv.dumps("FerideYoldasSV", sv), encoding="utf-8")
            back = luasv.load_file(path)["FerideYoldasSV"]
        self.assertEqual(back["karakterler"][h.mock.charId]["gorevler"], char["gorevler"])
        self.assertEqual(back["karakterler"][h.mock.charId]["kitaplar"][0]["body"], h.fixture["book"]["body"])

    def test_chat_hint_once_per_version(self):
        h = started()
        h.advance(13000)
        hints = [p for p in h.printed() if "/fsor" in p]
        self.assertEqual(len(hints), 1, h.printed())
        self.assertIn("Sohbet sekmesinde", hints[0])
        self.assertEqual(h.FY.settings.sohbetIpucu, h.FY.version)
        h.fire("EVENT_PLAYER_ACTIVATED", True)  # bölge değişimi: yeniden yazılmaz
        h.advance(13000)
        self.assertEqual(len([p for p in h.printed() if "/fsor" in p]), 1)

    def test_slash_commands(self):
        h = started()
        h.slash("durum")
        h.slash("test")
        h.slash("harf sade")
        self.assertEqual(h.FY.settings.harf, "sade")
        h.slash("harf tam")
        h.slash("kip 1")
        self.assertEqual(h.FY.settings.mod, 1)
        h.slash("hucre 6")
        self.assertEqual(h.FY.Bridge.CellPixels(), 6)
        h.slash("hiz 120")
        self.assertEqual(h.FY.Bridge.HoldMs(), 120)
        h.slash("kopru kapat")
        self.assertFalse(h.FY.Bridge.active)
        self.assertEqual(h.mock.UpdateCount(), 0)
        h.slash("kopru ac")
        self.assertTrue(h.FY.Bridge.active)
        h.slash("yardim")
        h.slash("kaydet")
        h.advance(500)
        self.assertEqual(list(h.to_py(h.mock.reloads)), ["ingame"])
        self.assertFalse(h.FY.Panel.IsVisible())
        h.G.SLASH_COMMANDS["/fsor"]("hızlı soru")
        out = "\n".join(h.printed())
        self.assertIn("Köprü: açık", out)
        self.assertIn("Feride'ye iletildi: hızlı soru", out)
        # yanıt görünsün diye panel Sohbet sekmesinde açılır, soru sohbet kaydına yazılır
        self.assertTrue(h.FY.Panel.IsVisible())
        self.assertEqual(h.FY.Panel.tab, "sohbet")
        self.assertIn("hızlı soru", h.FY.Panel.ChatText())
        h.G.SLASH_COMMANDS["/fsor"]("   ")  # boş soru: hiçbir şey olmaz
        h.slash("Kaptan nerede?")  # /feride <soru> da aynı yoldan
        self.assertIn("Kaptan nerede?", h.FY.Panel.ChatText())
        self.assertIsNone(h.FY.errorCount, h.FY.lastError)
        # kip 1 + 6 px + 120 ms ile de çözülmeli
        h.slash("test")
        got = h.run_bridge(3000)
        self.assertTrue(by_type(got, "test"))
        self.assertEqual(by_type(got, "test")[-1]["text"], "Feride köprü testi: ğüşıöç İĞÜŞÖÇ")


@NEEDS_LUA
class BridgeRobustnessTests(unittest.TestCase):
    def decode_test(self, ui_scale=1.0, cell=4, mode=2, distort=None):
        h = AddonHarness(ui_scale=ui_scale, saved_variables={"surum": 2, "ayarlar": {"hucre": cell, "mod": mode}})
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        h.fire("EVENT_PLAYER_ACTIVATED", True)
        h.slash("test")
        msgs = h.run_bridge(9000, distort=distort)
        self.assertEqual(h.decode_failures, 0, f"scale={ui_scale} cell={cell} mode={mode}")
        tests = by_type(msgs, "test")
        self.assertTrue(tests, "test mesajı çözülemedi")
        self.assertEqual(tests[0]["dolgu"], "0123456789" * 180)
        return h

    def test_ui_scales_and_cell_sizes(self):
        for scale in (1.0, 0.75, 1.25, 1.3333333, 0.6666667):
            for cell in (3, 4, 6):
                with self.subTest(scale=scale, cell=cell):
                    self.decode_test(ui_scale=scale, cell=cell)

    def test_gamma_hdr_and_noise_mode2(self):
        rnd = random.Random(7)

        def distort(r, g, b, k):
            def f(v):
                x = (v / 255) ** 0.8 * 0.86 + 0.05  # parlaklık/gama/HDR ton eşlemesi benzeri
                return max(0, min(255, round(x * 255 + rnd.randint(-4, 4))))
            return f(r), f(g), f(b)

        self.decode_test(distort=distort)

    def test_heavy_distortion_mode1(self):
        rnd = random.Random(3)

        def distort(r, g, b, k):
            def f(v):
                x = (v / 255) ** 1.6 * 0.7 + 0.12
                return max(0, min(255, round(x * 255 + rnd.randint(-12, 12))))
            return f(r), f(g), f(b)

        self.decode_test(mode=1, distort=distort)

    def test_measured_hdr_curve(self):
        """Canlı oyunda ölçülen HDR eğrisi: gri 85 -> 223, 170 ve 255 -> 255 (ara seviyeler kırpılıyor)."""
        curve = {0: 0, 85: 223, 170: 255, 255: 255}

        def hdr(r, g, b, k):
            return curve.get(r, r), curve.get(g, g), curve.get(b, b)

        self.decode_test(mode=1, distort=hdr)  # varsayılan kip: çözülmeli
        h = AddonHarness(saved_variables={"surum": 2, "ayarlar": {"mod": 2}})
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        h.fire("EVENT_PLAYER_ACTIVATED", True)
        h.slash("test")
        h.run_bridge(2000, distort=hdr)
        self.assertEqual(h.reassembler.messages, 0)
        self.assertGreater(h.decode_failures, 0)

    def test_strip_hides_when_idle(self):
        h = started()
        h.run_bridge(20000)  # ilk eşitleme biter, şerit boşta gizlenir
        self.assertFalse(h.strip_visible())
        h.slash("test")
        h.advance(int(h.FY.Bridge.HoldMs()))
        self.assertTrue(h.strip_visible())
        h.slash("kopru surekli")
        h.run_bridge(20000)
        self.assertTrue(h.strip_visible())

    def test_migrates_old_defaults(self):
        h = AddonHarness(saved_variables={"surum": 1, "ayarlar": {"mod": 2, "hucre": 4}})
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        self.assertEqual(h.FY.settings.mod, 1)
        self.assertEqual(h.FY.settings.hucre, 3)
        self.assertEqual(h.G.FerideYoldasSV.surum, 2)

    def test_corrupted_frames_are_rejected(self):
        h = started()
        h.slash("test")
        h.advance(250)

        def flip(r, g, b, k):
            return (255 - r, g, b) if k == 40 else (r, g, b)  # başlık/yük bölgesindeki bir hücre

        before = h.reassembler.messages
        h.capture(distort=flip)
        self.assertEqual(h.reassembler.messages, before)
        self.assertEqual(h.decode_failures, 1)


@NEEDS_LUA
class HashAndPanelTests(unittest.TestCase):
    def test_hash_parity_with_python(self):
        h = AddonHarness()
        samples = ["", "a", "The Lion's Den", "Kaptan bana güveniyor mu? ğüşıöç İĞÜŞÖÇ",
                   "x" * 5000, "satır\nsonu \"tırnak\" \\ ters"]
        for s in samples:
            self.assertEqual(h.FY.Hash(s), lua_hash(s), s[:20])

    def test_json_encoder_roundtrip(self):
        h = AddonHarness()
        value = h.to_lua({"a": "tırnak \" ters \\ satır\nsekme\t\u0001son", "n": [1, 2.5, -3], "b": True,
                          "bos": [], "ic": {"x": "ğ"}})
        out = json.loads(h.FY.Json.Encode(value))
        self.assertEqual(out["a"], "tırnak \" ters \\ satır\nsekme\t\u0001son")
        self.assertEqual(out["n"], [1, 2.5, -3])
        self.assertEqual(out["ic"], {"x": "ğ"})

    def test_sade_letters(self):
        h = AddonHarness()
        self.assertEqual(h.FY.Sade("Ğüşıöç İ değil şehir"), "Güsiöç I degil sehir")

    def test_panel_shows_turkish_from_generated_veri(self):
        fx = AddonHarness().fixture
        lion = fx["quests"]["1"]
        tr = {
            lion["name"]: "Aslanın İni",
            lion["step"]: "Kale kapısında Yüzbaşı Rolston ile konuşmalıyım.",
            "Talk to Captain Rolston": "Yüzbaşı Rolston ile konuş",
            fx["dialog"]["greeting"]: "Kralın gönderdiği sen misin? Sesini alçalt.",
            "Who do you suspect?": "Kimden şüpheleniyorsun?",
        }
        tips = {lion["name"]: "Önce kapıdaki kaptanla konuş; kışlayı aramak isteğe bağlı."}
        veri = build_veri(tr, tips, created="2026-11-28 22:00")
        h = AddonHarness(extra_lua=veri)
        h.fire("EVENT_ADD_ON_LOADED", "FerideYoldas")
        h.fire("EVENT_PLAYER_ACTIVATED", True)
        h.slash("")  # paneli aç (varsayılan sekme: sohbet)
        self.assertIn("Alttaki kutuya sorunu yaz", h.FY.Panel.edit.text)
        h.FY.Panel.Show("gorev")
        text = h.FY.Panel.edit.text
        self.assertIn("GÖREV: Aslanın İni", text)
        self.assertIn("Şimdi: Kale kapısında Yüzbaşı Rolston ile konuşmalıyım.", text)
        self.assertIn("[ ] Yüzbaşı Rolston ile konuş", text)
        self.assertIn("Feride: Önce kapıdaki kaptanla konuş", text)
        self.assertIn("(1/3)", text)
        # konuşma sekmesi
        h.mock.interact.name = fx["dialog"]["npc"]
        h.mock.chatter.greeting = fx["dialog"]["greeting"]
        h.mock.chatter.options = h.to_lua(fx["dialog"]["options"])
        h.fire("EVENT_CHATTER_BEGIN", 3, 0)
        h.FY.Panel.Show("konusma")
        text = h.FY.Panel.edit.text
        self.assertIn("Captain Rolston:", text)
        self.assertIn("Kralın gönderdiği sen misin?", text)
        self.assertIn("1) Kimden şüpheleniyorsun?", text)
        self.assertIn("2) What do you need me to do?", text)  # çevirisi olmayan İngilizce kalır
        # sade harf kipi paneli de etkiler
        h.slash("harf sade")
        self.assertIn("Kralin gönderdigi sen misin?", h.FY.Panel.edit.text)  # yalnız ğ ş ı İ değişir
        self.assertIn("Kimden süpheleniyorsun?", h.FY.Panel.edit.text)
        h.slash("harf tam")
        # sohbet sekmesi: yaz + Enter -> soru köprüye; panodan yapıştırılan yanıt kayda düşer
        h.FY.Panel.Show("sohbet")
        inp = h.FY.Panel.input
        self.assertFalse(inp.hidden)
        inp.SetText(inp, "Kaptan nerede?")
        inp.handlers.OnEnter(inp)
        self.assertEqual(inp.text, "")
        pending = h.FY.Bridge.Pending()
        self.assertGreater(pending, 0)
        inp.SetText(inp, "Feride » Kuzeydeki mezarlığa git, Gaston orada.")
        self.assertEqual(inp.text, "")  # Enter beklemeden alındı
        text = h.FY.Panel.edit.text
        self.assertIn("Sen: Kaptan nerede?", text)
        self.assertIn("Feride: Kuzeydeki mezarlığa git, Gaston orada.", text)
        log = h.to_py(h.G.FerideYoldasSV.sohbet)
        self.assertEqual([e["kim"] for e in log], ["sen", "feride"])
        got = h.run_bridge(3000)
        self.assertEqual([m["text"] for m in got if m.get("t") == "ask"], ["Kaptan nerede?"])
        h.FY.Panel.Show("gorev")
        self.assertTrue(h.FY.Panel.input.hidden)
        self.assertIsNone(h.FY.errorCount, h.FY.lastError)

    def test_panel_geometry_and_repeat_flag(self):
        h = started()
        h.run_bridge(20000)
        h.slash("")  # paneli aç (sohbet sekmesi)
        got = h.run_bridge(3000)
        panels = [m for m in got if m.get("t") == "panel"]
        self.assertTrue(panels, "panel konumu gönderilmedi")
        self.assertTrue(panels[-1]["vis"])
        self.assertEqual(panels[-1]["tab"], "sohbet")
        self.assertIn("x", panels[-1])
        # konuşmanın tekrar yayını r=true ile işaretli gelir (masaüstü yeniden açmasın)
        h.mock.interact.name = "Serge Arcole"
        h.mock.chatter.greeting = "They hold my wife for ransom!"
        h.mock.chatter.options = h.to_lua([])
        h.fire("EVENT_CHATTER_BEGIN", 0, 0)
        got = h.run_bridge(6000)
        ds = [m for m in got if m.get("t") == "dialog"]
        self.assertFalse(ds[0].get("r"))
        self.assertTrue(any(m.get("r") for m in ds[1:]), "tekrar yayını görülmedi")
        h.slash("")  # paneli kapat
        got = h.run_bridge(3000)
        self.assertFalse([m for m in got if m.get("t") == "panel"][-1]["vis"])
        self.assertIsNone(h.FY.errorCount, h.FY.lastError)

    def test_condition_count_not_duplicated(self):
        h = AddonHarness()
        self.assertEqual(h.FY.Panel.CountSuffix(h.to_lua({"t": "Kill Fabled: 4 / 10", "n": 4, "m": 10})), "")
        self.assertEqual(h.FY.Panel.CountSuffix(h.to_lua({"t": "Kill Wolves", "n": 2, "m": 6})), " (2/6)")
        self.assertEqual(h.FY.Panel.CountSuffix(h.to_lua({"t": "Talk to X", "n": 0, "m": 1})), "")


if __name__ == "__main__":
    unittest.main()
