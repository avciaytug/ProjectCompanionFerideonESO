"""Yerel ESO bilgi tabanı: wikitext ayrıştırma, döküm işleme, aşama eşleştirme, arama.

Örnek sayfalar UESP'nin biçimini taklit eden UYDURMA içeriktir (gerçek UESP metni değil).
"""
from __future__ import annotations

import bz2
import sys
import tempfile
import unittest
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import yalitim  # noqa: E402,F401 - gerçek ESO klasörüne dokunulmasın

from feride_yoldas import bilgi, persona  # noqa: E402
from feride_yoldas.state import GameState  # noqa: E402

QUEST = """{{ONQP Header|summaryWritten=x}}
{{Online Quest Header
|type=Side
|description=Help the farmers of [[Online:Lion Guard Redoubt|Lion Guard]] with a {{Item Link|Wolf Pelt|id=1}}.
|Zone=Glenumbra
|Loc=[[Online:Hoarfrost Farm|Hoarfrost Farm]]
|Giver=[[Online:Farmer Hollis|Hollis]]
|Next=[[Online:Pack Leader|Pack Leader]]
|Reward={{ESO Gold|a}} Gold
|Journal=The farmers near Lion Guard are losing sheep to a wolf pack.
}}
==Quick Walkthrough==
#Talk to [[Online:Farmer Hollis|Hollis]].
#Kill wolves near the farm.
#Find the den.
==Detailed Walkthrough==
===Sheep Trouble===
Hollis waits by the fence. '''Hollis''': ''"They come every night!"''
<!-- gizli yorum -->
===Into the Den===
Follow the tracks north to find the hidden den behind the waterfall.<ref>not</ref>
[[File:x.jpg|thumb|resim]]
==Quest Stages==
{{Online Journal Entries
||Hollis asked me to deal with the wolves.
{{Online Quest Objective||Kill Wolves}}
||The pack came from a den in the hills. I should find it.
{{Online Quest Objective||Find the Wolf Den}}
|fin|The den is empty now. I should tell Hollis.
{{Online Quest Objective||Talk to Hollis}}
}}
[[Category:Online-Quests]]"""

NPC = """{{Online NPC Summary|race=Breton|gender=Male|loc=[[Online:Hoarfrost Farm|Hoarfrost Farm]]}}
'''Farmer Hollis''' is a Breton farmer who keeps sheep near [[Online:Lion Guard Redoubt]].
{{NPC Navbox}}"""

LORE = """'''Molag Bal''' is the [[Lore:Daedric Prince|Daedric Prince]] of domination and the enslavement of mortals.
==Planemeld==
He tried to pull [[Lore:Nirn|Nirn]] into [[Lore:Coldharbour|Coldharbour]]."""


def make_dump(path: Path):
    pages = [
        ("Online:Wolves at the Door", 144, QUEST, None),
        ("Online:Farmer Hollis", 144, NPC, None),
        ("Lore:Molag Bal", 130, LORE, None),
        ("Online:Wolves at the Door/Notes", 144, "alt sayfa", None),
        ("Online:Hollis", 144, "", "Online:Farmer Hollis"),
        ("Skyrim:Whiterun", 104, "başka oyun", None),
    ]
    parts = ['<mediawiki xmlns="http://www.mediawiki.org/xml/export-0.11/">']
    for title, ns, text, redirect in pages:
        parts.append("<page>")
        parts.append(f"<title>{escape(title)}</title><ns>{ns}</ns>")
        if redirect:
            parts.append(f'<redirect title="{escape(redirect)}" />')
        parts.append(f"<revision><text>{escape(text)}</text></revision>")
        parts.append("</page>")
    parts.append("</mediawiki>")
    with bz2.open(path, "wt", encoding="utf-8") as f:
        f.write("\n".join(parts))


class WikitextTests(unittest.TestCase):
    def test_parse_quest(self):
        q = bilgi.parse_quest(QUEST)
        self.assertEqual(q["bolge"], "Glenumbra")
        self.assertEqual(q["yer"], "Hoarfrost Farm")
        self.assertEqual(q["veren"], "Hollis")
        self.assertEqual(q["sonraki"], "Pack Leader")
        self.assertEqual(q["aciklama"], "Help the farmers of Lion Guard with a Wolf Pelt.")
        self.assertEqual(q["hizli"], ["Talk to Hollis.", "Kill wolves near the farm.", "Find the den."])
        self.assertEqual([s["hedefler"] for s in q["asamalar"]], [["Kill Wolves"], ["Find the Wolf Den"], ["Talk to Hollis"]])
        self.assertEqual(q["asamalar"][1]["gunluk"], "The pack came from a den in the hills. I should find it.")
        titles = [b["baslik"] for b in q["bolumler"]]
        self.assertEqual(titles, ["Sheep Trouble", "Into the Den"])
        den = q["bolumler"][1]["metin"]
        self.assertIn("behind the waterfall", den)
        self.assertNotIn("ref", den)
        self.assertNotIn("x.jpg", den)
        self.assertNotIn("gizli yorum", q["bolumler"][0]["metin"])

    def test_stage_marker_at_start(self):
        text = ("{{Online Quest Header|Zone=Deshaan}}\n==Quest Stages==\n{{Online Journal Entries|start|"
                "Llandras needs help.\n{{Online Quest Objective||Talk to Llandras}}\n||Go to the shrine.\n"
                "{{Online Quest Objective||Enter the Shrine}}\n}}")
        q = bilgi.parse_quest(text)
        self.assertEqual([s["gunluk"] for s in q["asamalar"]], ["Llandras needs help.", "Go to the shrine."])

    def test_best_section_avoids_spoilers(self):
        secs = [{"baslik": "A", "metin": "Talk to Byz about the contract in the dens."},
                {"baslik": "B", "metin": "The chief Koth agrees."},
                {"baslik": "C", "metin": "Nelanya contract dens Byz confront final chamber Nelanya."}]
        self.assertEqual(bilgi._best_section(secs, "Search the dens for the contract Byz mentioned", 1, 8)["baslik"], "A")
        self.assertIsNone(bilgi._best_section(secs, "zzz qqq", 0, 3))

    def test_wiki_to_text(self):
        self.assertEqual(bilgi.wiki_to_text("[[Online:A|B]] ve [[Lore:C]] {{Foo|bar}} '''kalın'''"), "B ve C kalın")
        self.assertEqual(bilgi.wiki_to_text("{{ESO Gold|a}} Gold"), "altın Gold")


class BuildAndQueryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.TemporaryDirectory()
        d = Path(cls.tmp.name)
        make_dump(d / "dump.xml.bz2")
        cls.counts = bilgi.build_from_dump(d / "dump.xml.bz2", d / "uesp.sqlite")
        cls.kb = bilgi.KnowledgeBase(d / "uesp.sqlite")

    @classmethod
    def tearDownClass(cls):
        if cls.kb.db:
            cls.kb.db.close()
        cls.tmp.cleanup()

    def test_counts_and_filters(self):
        self.assertEqual(self.counts["gorev"], 1)
        self.assertEqual(self.counts["npc"], 1)
        self.assertEqual(self.counts["lore"], 1)
        self.assertEqual(self.counts["yonlendirme"], 1)
        self.assertIsNone(self.kb.page("Whiterun"))  # başka oyunun sayfası alınmaz
        self.assertIsNone(self.kb.page("Online:Wolves at the Door/Notes"))  # alt sayfa alınmaz
        self.assertTrue(self.kb.stats()["hazir"])

    def test_redirect_and_names(self):
        self.assertEqual(self.kb.page("Hollis")["baslik"], "Online:Farmer Hollis")
        names = [p["baslik"] for p in self.kb.names_in("Farmer Hollis ile konuştum, Molag Bal kimdir?")]
        self.assertEqual(names, ["Online:Farmer Hollis", "Lore:Molag Bal"])

    def test_search(self):
        hits = self.kb.search("Coldharbour Planemeld", 3)
        self.assertEqual(hits[0]["baslik"], "Lore:Molag Bal")
        self.assertEqual(self.kb.search("ne yapmalıyım", 3), [])  # yalnız Türkçe durak sözcükler

    def test_quest_guide_matches_stage(self):
        game_q = {"name": "Wolves at the Door", "step": "The pack came from a den in the hills. I should find it.",
                  "steps": [{"c": [{"t": "Find the Wolf Den", "n": 0, "m": 1}]}]}
        g = self.kb.quest_guide(game_q)
        self.assertIn('[REHBER — UESP: "Wolves at the Door"]', g)
        self.assertIn("Şu anki aşama (2/3)", g)
        self.assertIn("Sıradaki aşamalar: (3) Talk to Hollis", g)
        self.assertIn("behind the waterfall", g)  # ilgili ayrıntılı bölüm
        self.assertIn("Sonraki görev: Pack Leader", g)
        # sayaçlı hedef metni de eşleşir ("Kill Wolves: 2 / 6")
        g2 = self.kb.quest_guide({"name": "Wolves at the Door", "step": "", "steps": [{"c": [{"t": "Kill Wolves: 2 / 6"}]}]})
        self.assertIn("Şu anki aşama (1/3)", g2)
        self.assertIsNone(self.kb.quest_guide({"name": "Bilinmeyen Görev"}))

    def test_context_includes_guide_and_lore(self):
        st = GameState()
        st.apply({"t": "quest", "i": 3, "name": "Wolves at the Door", "focus": True, "zone": "Glenumbra",
                  "step": "Hollis asked me to deal with the wolves.", "steps": [{"c": [{"t": "Kill Wolves", "n": 2, "m": 6}]}]})
        ctx = persona.game_context(st, question="Molag Bal kimdir?", kb=self.kb)
        self.assertIn("[REHBER — UESP", ctx)
        self.assertIn("Şu anki aşama (1/3)", ctx)
        self.assertIn("[BİLGİ — UESP: Molag Bal]", ctx)
        # bilgi tabanı yoksa bağlam yine çalışır
        self.assertNotIn("REHBER", persona.game_context(st, kb=bilgi.KnowledgeBase(Path(self.tmp.name) / "yok.sqlite")))


if __name__ == "__main__":
    unittest.main()
