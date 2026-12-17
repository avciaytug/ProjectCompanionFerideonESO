"""Masaüstü tarafının oyun gerektirmeyen birim testleri."""
from __future__ import annotations

import json
import random
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import yalitim  # noqa: E402,F401 - gerçek ESO klasörüne dokunulmasın
sys.path.insert(0, str(ROOT / "tests"))

from feride_yoldas import codec, luasv, persona  # noqa: E402
from feride_yoldas.bridge import BridgeReader, png_bytes  # noqa: E402
from feride_yoldas.hashing import lua_hash  # noqa: E402
from feride_yoldas.llm import LlmClient, LlmError, ThinkFilter  # noqa: E402
from feride_yoldas.luagen import build_veri, write_veri  # noqa: E402
from feride_yoldas.state import GameState, clean_text  # noqa: E402

from fakellm import FakeLLM  # noqa: E402

FIX = ROOT / "tests" / "fixtures"


def encode_message(msg: dict, mode: int = 2, msg_id: int = 1, seq0: int = 0) -> list[bytes]:
    """Eklentinin yaptığı gibi: JSON -> parçalar -> çerçeve baytları."""
    data = json.dumps(msg, ensure_ascii=False).encode("utf-8")
    cap = codec.capacity(mode)
    count = max(1, -(-len(data) // cap))
    return [codec.build_frame_bytes(seq0 + i, mode, msg_id, i, count, data[i * cap:(i + 1) * cap]) for i in range(count)]


def image_of(frame: bytes, mode: int = 2, cell: int = 4):
    return codec.render_bgra(codec.frame_levels(frame, mode), cell)


class CodecTests(unittest.TestCase):
    def test_capacity(self):
        self.assertEqual(codec.capacity(2), 838)
        self.assertEqual(codec.capacity(1), 412)

    def test_roundtrip_multi_chunk_both_modes(self):
        msg = {"t": "book", "title": "Kara Kardeşlik", "body": "Satır 1\nğüşıöç İĞÜŞÖÇ \"tırnak\" " * 60}
        for mode in (1, 2):
            for cell in (2, 3, 4, 7):
                with self.subTest(mode=mode, cell=cell):
                    r = codec.Reassembler()
                    out = []
                    for f in encode_message(msg, mode, msg_id=500 + cell):
                        buf, w, h = image_of(f, mode, cell)
                        self.assertEqual(codec.detect_cell(buf, w, h), cell)
                        out += r.add(codec.decode_image(buf, w, h, cell))
                    self.assertEqual(out, [msg])

    def test_duplicate_and_out_of_order_frames(self):
        msg = {"t": "dialog", "text": "x" * 2000}
        frames = encode_message(msg, 2, msg_id=9)
        r = codec.Reassembler()
        decoded = [codec.decode_image(*image_of(f), 4) for f in frames]
        out = []
        for f in [decoded[1], decoded[1], decoded[0], decoded[2], decoded[2]]:
            out += r.add(f)
        self.assertEqual(out, [msg])
        self.assertEqual(r.add(decoded[0]), [])  # tamamlanmış mesajın geç kopyası

    def test_corruption_detected(self):
        frame = encode_message({"t": "hb", "n": 1})[0]
        levels = codec.frame_levels(frame, 2)
        levels[17] = tuple(3 - v for v in levels[17])
        buf, w, h = codec.render_bgra(levels, 4)
        with self.assertRaises(codec.DecodeError):
            codec.decode_image(buf, w, h, 4)

    def test_no_strip_returns_none(self):
        rnd = random.Random(1)
        buf = bytes(rnd.randrange(256) for _ in range(500 * 80 * 4))
        self.assertIsNone(codec.detect_cell(buf, 500, 80))

    def test_png_preview(self):
        buf, w, h = image_of(encode_message({"t": "hb"})[0])
        png = png_bytes(buf, w, h)
        self.assertTrue(png.startswith(b"\x89PNG"))


class BridgeReaderTests(unittest.TestCase):
    def test_process_frames_and_stats(self):
        got = []
        reader = BridgeReader(got.append, source=lambda: None)
        frames = encode_message({"t": "zone", "zone": "Stonefalls", "sub": "Davon's Watch"}, 2, msg_id=3)
        for f in frames:
            buf, w, h = image_of(f)
            reader.process(buf, w, h, "ekran")
            reader.process(buf, w, h, "ekran")  # aynı görüntü tekrar: yok sayılır
        self.assertEqual(got, [{"t": "zone", "zone": "Stonefalls", "sub": "Davon's Watch"}])
        st = reader.stats.as_dict()
        self.assertEqual(st["durum"], "bağlı")
        self.assertEqual(st["hucre"], 4)
        self.assertTrue(st["canli"])

    def test_threaded_reader_with_source(self):
        frames = encode_message({"t": "ask", "text": "Nereye gitmeliyim?", "n": 1, "zaman": 1}, 2, msg_id=77)
        images = [image_of(f) + ("test",) for f in frames]
        got = []
        it = iter(images)
        reader = BridgeReader(got.append, hz=50, source=lambda: next(it, None))
        reader.start()
        deadline = time.time() + 3
        while not got and time.time() < deadline:
            time.sleep(0.02)
        reader.stop()
        self.assertEqual(got[0]["text"], "Nereye gitmeliyim?")


class LuaSvTests(unittest.TestCase):
    def test_parse_sample_savedvariables(self):
        data = luasv.load_file(FIX / "FerideYoldas_ornek.lua")
        sv = data["FerideYoldasSV"]
        self.assertEqual(sv["yapistirilan"], "Feride: kuzeydeki mezarlığa git.")  # \ddd UTF-8 baytları
        self.assertEqual(sv["ayarlar"]["panelX"], 812.5)
        char = sv["karakterler"]["8798292000000001"]
        self.assertEqual(char["gorevler"][0]["bg"].count('"'), 2)
        self.assertEqual(char["konusmalar"][0]["text"].count("\n"), 1)
        self.assertEqual(char["sorular"][0]["text"], "Kaptan bana güveniyor mu?")
        self.assertEqual(char["npc"], {})

    def test_rejects_code(self):
        with self.assertRaises(luasv.LuaParseError):
            luasv.loads('X = { a = os.execute("calc") }')
        with self.assertRaises(luasv.LuaParseError):
            luasv.loads("X = 1 Y")

    def test_dump_and_comments(self):
        value = {"a": [1, 2.5, True, "x\ny"], "b": {"c": "ğ"}}
        text = "-- yorum\n--[[ uzun\nyorum ]]\n" + luasv.dumps("S", value)
        self.assertEqual(luasv.loads(text)["S"], value)


class StateTests(unittest.TestCase):
    def test_messages_update_state(self):
        st = GameState()
        st.apply({"t": "hello", "char": "c1", "api": 101051})
        st.apply({"t": "quest", "i": 4, "name": "A", "step": "s1", "focus": True, "steps": []})
        st.apply({"t": "quest", "i": 5, "name": "B", "step": "s2", "focus": False, "steps": []})
        self.assertEqual(st.focused_quest()["name"], "A")
        ch = st.apply({"t": "quests", "list": [{"i": 5, "name": "B"}], "focus": 5})
        self.assertEqual(ch[0][0], "quests")
        self.assertEqual(list(st.quests), [5])
        self.assertEqual(st.focused_quest()["name"], "B")
        d = {"t": "dialog", "kind": "greeting", "npc": "Rolston", "text": "|cFFFFFFHey|r you", "opts": [{"t": "Hi"}]}
        self.assertEqual(st.apply(d)[0][0], "dialog")
        self.assertEqual(st.apply(d), [])  # tekrar yayın yeni konuşma sayılmaz
        self.assertEqual(st.last_dialog()["text"], "Hey you")
        self.assertEqual(st.apply({"t": "ask", "text": "x", "n": 1, "zaman": 5})[0][0], "ask")
        self.assertEqual(st.apply({"t": "ask", "text": "x", "n": 1, "zaman": 5}), [])
        # karakter değişince eski görevler temizlenir
        st.apply({"t": "hello", "char": "c2"})
        self.assertEqual(st.quests, {})

    def test_savedvars_import(self):
        sv = luasv.load_file(FIX / "FerideYoldas_ornek.lua")["FerideYoldasSV"]
        st = GameState()
        changes = st.apply_savedvars(sv)
        self.assertIn("quests", [c[0] for c in changes])
        self.assertEqual(st.player["name"], "Aelin Sarethi")
        self.assertEqual(st.focused_quest()["name"], "The Lion's Den")
        self.assertEqual(st.last_dialog()["opts"][1]["t"], "[Persuade] Tell me everything, Captain.")
        self.assertEqual(len(st.books), 1)
        self.assertEqual(st.to_dict()["kaynak"], "kayıt")

    def test_clean_text(self):
        self.assertEqual(clean_text("|c00FF00Yeşil|r metin |t32:32:EsoUI/x.dds|t"), "Yeşil metin")


class PersonaTests(unittest.TestCase):
    def setUp(self):
        sv = luasv.load_file(FIX / "FerideYoldas_ornek.lua")["FerideYoldasSV"]
        self.st = GameState()
        self.st.apply_savedvars(sv)

    def test_context_has_quest_dialog_and_translation(self):
        tr = {"The Lion's Den": "Aslanın İni"}.get
        ctx = persona.game_context(self.st, tr=tr)
        self.assertIn("Odak görev: \"The Lion's Den\" (Aslanın İni)", ctx)
        self.assertIn("[ ] Talk to Captain Rolston", ctx)
        self.assertIn("(isteğe bağlı) [ ] Search the guard barracks for clues (1/3)", ctx)
        self.assertIn("Captain Rolston", ctx)
        self.assertIn("Wolves at the Door", ctx)
        self.assertLess(len(ctx), 2600)

    def test_messages_stable_prefix(self):
        a = persona.build_messages([], "Ne yapmalıyım?", "ctx1")
        b = persona.build_messages([{"role": "user", "content": "x"}, {"role": "assistant", "content": "y"}],
                                   "Peki sonra?", "ctx2")
        self.assertEqual(a[0], b[0])  # sistem istemi bayt bayt aynı (KV önbelleği)
        self.assertIn("Feride", a[0]["content"])
        self.assertTrue(b[-1]["content"].startswith("ctx2"))
        self.assertEqual([m["role"] for m in b], ["system", "user", "assistant", "user"])

    def test_empty_state_context(self):
        self.assertIn("Henüz oyun verisi yok", persona.game_context(GameState()))


class LlmTests(unittest.TestCase):
    def test_stream_filters_reasoning_and_think(self):
        with FakeLLM(lambda b: "Kale kapısına git, Rolston seni bekliyor.", reasoning="hmm", think_tags=True,
                     chunk=3) as fake:
            seen = []
            c = LlmClient(fake.profile())
            out = "".join(c.stream_chat([{"role": "user", "content": "?"}], on_reasoning=seen.append))
            self.assertEqual(out, "Kale kapısına git, Rolston seni bekliyor.")
            self.assertEqual(seen, ["hmm"])
            body = fake.requests[-1]
            self.assertEqual(body["model"], "sahte-model")  # boş model -> /models'ten ilk
            self.assertEqual(body["chat_template_kwargs"], {"enable_thinking": False})
            self.assertTrue(body["stream"])

    def test_cancel(self):
        with FakeLLM(lambda b: "a" * 400, chunk=4, delay=0.01) as fake:
            cancel = threading.Event()
            c = LlmClient(fake.profile())
            got = []
            for piece in c.stream_chat([{"role": "user", "content": "?"}], cancel=cancel):
                got.append(piece)
                if len(got) == 3:
                    cancel.set()
            self.assertLess(len("".join(got)), 400)

    def test_errors_are_turkish(self):
        with FakeLLM() as fake:
            fake.status_override = (400, '{"error":{"type":"exceed_context_size_error"}}')
            with self.assertRaises(LlmError) as cm:
                LlmClient(fake.profile(model="m")).chat([{"role": "user", "content": "?"}])
            self.assertIn("Bağlam", str(cm.exception))
        with self.assertRaises(LlmError) as cm:
            LlmClient({"base_url": "http://127.0.0.1:9/v1", "model": "m"}, timeout=2).chat([{"role": "user", "content": "?"}])
        self.assertIn("ulaşılamadı", str(cm.exception))
        with self.assertRaises(LlmError):
            LlmClient({"base_url": "https://api.example.com/v1"})

    def test_think_filter_split_tags(self):
        f = ThinkFilter()
        parts = ["Mer", "<thi", "nk>gizli</th", "ink>haba", " <", "dünya"]
        out = "".join(f.feed(p) for p in parts) + f.flush()
        self.assertEqual(out, "Merhaba <dünya")


class ClipboardTests(unittest.TestCase):
    def test_for_game_prefix_single_line(self):
        from feride_yoldas import clipboard

        out = clipboard.for_game("**Kuzeye** git.\n\nGaston mezarlıkta.")
        self.assertEqual(out, "Feride » Kuzeye git. Gaston mezarlıkta.")
        # eklentideki önek ile aynı bayt dizisi
        lua_prefix = (ROOT / "addon" / "FerideYoldas" / "src" / "Panel.lua").read_text(encoding="utf-8")
        self.assertIn('Panel.ANSWER_PREFIX = "Feride \\194\\187 "', lua_prefix)
        self.assertEqual(clipboard.ANSWER_PREFIX.encode("utf-8"), b"Feride \xc2\xbb ")
        self.assertLessEqual(len(clipboard.for_game("a" * 9000)), 3800 + len(clipboard.ANSWER_PREFIX))

    def test_persona_count_not_duplicated(self):
        self.assertEqual(persona._cond_line({"t": "Kill Fabled: 4 / 10", "n": 4, "m": 10}), "[ ] Kill Fabled: 4 / 10")
        self.assertEqual(persona._cond_line({"t": "Kill Wolves", "n": 2, "m": 6}), "[ ] Kill Wolves (2/6)")

    def test_hdr_hint_for_mode2(self):
        frame = encode_message({"t": "hb", "n": 1}, 2)[0]
        levels = codec.frame_levels(frame, 2)
        curve = {0: 0, 1: 3, 2: 3, 3: 3}  # canlı oyundaki gibi ara seviyeler beyaza kırpılıyor
        levels = [tuple(curve[v] for v in c) for c in levels]
        buf, w, h = codec.render_bgra(levels, 3)
        with self.assertRaises(codec.DecodeError) as cm:
            codec.decode_image(buf, w, h, 3)
        self.assertEqual(str(cm.exception), codec.HDR_HINT)


class OverlayTests(unittest.TestCase):
    def test_compose_dialog_with_translation_partial_and_options(self):
        from feride_yoldas.overlay import compose

        d = {"kind": "greeting", "npc": "Gerielle Gidric", "text": "In this, our chironasium...",
             "opts": [{"t": "Can you tell me about enchanting?"}, {"t": "Store (Enchanter)"}]}
        tr = {"In this, our chironasium...": "Burada, chironasium'umuzda...",
              "Can you tell me about enchanting?": "Bana büyücülüğü anlatır mısın?"}.get
        c = compose(d, tr)
        self.assertEqual(c["who"], "Gerielle Gidric")
        self.assertEqual(c["text"], "Burada, chironasium'umuzda...")
        self.assertEqual(c["opts"], ["1) Bana büyücülüğü anlatır mısın?", "2) Store (Enchanter)"])
        self.assertFalse(c["pending"])
        # çeviri henüz akıyorsa yarım metin, o da yoksa bekleme yazısı
        c = compose(d, lambda s: None, lambda s: "Burada, chiro")
        self.assertEqual(c["text"], "Burada, chiro")
        self.assertTrue(c["pending"])
        self.assertEqual(compose(d, lambda s: None)["text"], "(Feride çeviriyor…)")
        self.assertIsNone(compose(None, tr))

    def test_compose_event(self):
        from feride_yoldas.overlay import compose_event

        quests = {13: {"step": "I should search the archival wings."}}
        tr = {"I should search the archival wings.": "Arşiv kanatlarını aramalıyım.",
              "Infinite Avenger": "Sonsuz İntikamcı"}.get
        c = compose_event({"e": "quest_advanced", "i": 13, "name": "Infinite Avenger", "zaman": 1}, quests, tr)
        self.assertEqual(c["who"], "Görev ilerledi: Sonsuz İntikamcı")
        self.assertEqual(c["text"], "Arşiv kanatlarını aramalıyım.")
        self.assertIsNone(compose_event({"e": "zone", "name": "x"}, quests, tr))

    def test_token_persists(self):
        from feride_yoldas.server import load_token

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "anahtar.txt"
            a = load_token(p)
            self.assertEqual(load_token(p), a)
            self.assertGreaterEqual(len(a), 16)


class DialogReplayTests(unittest.TestCase):
    """Hata: NPC'den uzaklaşınca eski konuşma altyazıda kendiliğinden yeniden beliriyordu."""

    def test_repeats_do_not_reopen_dialog(self):
        from feride_yoldas.overlay import dialog_visible

        st = GameState()
        d = {"t": "dialog", "kind": "greeting", "npc": "Serge Arcole", "text": "Karımı fidye için tutuyorlar!",
             "opts": [], "n": 4, "zaman": int(time.time())}
        self.assertEqual(st.apply(d)[0][0], "dialog")
        self.assertTrue(st.dialog_open)
        st.apply({"t": "dialog_end"})
        self.assertFalse(st.dialog_open)
        # eski eklentinin r işaretsiz tekrar yayını da, yeni eklentinin r=true yayını da yeniden açmaz
        self.assertEqual(st.apply(dict(d)), [])
        self.assertEqual(st.apply(dict(d, r=True)), [])
        self.assertFalse(st.dialog_open)
        self.assertFalse(dialog_visible(st.dialogs[-1], st.dialog_open, st.dialog_opened_at, 0, time.time()))
        # aynı NPC aynı sözü YENİ bir konuşmada söylerse (yeni n) yine görünür
        st.apply(dict(d, n=5, zaman=int(time.time()) + 1))
        self.assertTrue(st.dialog_open)
        # bitiş kaçsa bile en fazla 90 sn görünür
        self.assertFalse(dialog_visible(st.dialogs[-1], True, time.time() - 120, 0, time.time()))

    def test_chat_overlay_helpers(self):
        from feride_yoldas.overlay import chat_lines, panel_chat_rect

        log = [{"soru": "Nerede kalmıştım?", "yanit": "Toothmaul'da kanıt arıyordun.", "bitti": True},
               {"soru": "Peki şimdi?", "yanit": "", "bitti": False}]
        self.assertEqual(chat_lines(log), [("sen", "Sen: Nerede kalmıştım?"), ("feride", "Feride: Toothmaul'da kanıt arıyordun."),
                                           ("sen", "Sen: Peki şimdi?"), ("bekle", "Feride düşünüyor…")])
        now = time.time()
        p = {"vis": True, "tab": "sohbet", "x": 812.4, "y": 300, "w": 492, "h": 280, "alindi": now}
        self.assertEqual(panel_chat_rect(p, now), (812, 300, 492, 280))
        self.assertIsNone(panel_chat_rect(dict(p, tab="gorev"), now))
        self.assertIsNone(panel_chat_rect(dict(p, vis=False), now))
        self.assertIsNone(panel_chat_rect({"vis": True, "tab": "sohbet"}, now))


class QuestResumeTests(unittest.TestCase):
    def test_mentioned_quest_gets_full_block(self):
        sv = luasv.load_file(FIX / "FerideYoldas_ornek.lua")["FerideYoldasSV"]
        st = GameState()
        st.apply_savedvars(sv)
        q = persona.quest_resume_question("Wolves at the Door")
        ctx = persona.game_context(st, question=q)
        self.assertIn("Sorulan görev: \"Wolves at the Door\"", ctx)
        self.assertIn("Arka plan: Farmers near Lion Guard Redoubt", ctx)
        # Türkçe adıyla ve kısmi sorulduğunda da bulunur
        tr = {"Wolves at the Door": "Kapıdaki Kurtlar"}.get
        found = persona.mentioned_quests("kapıdaki kurtlar görevinde ne yapıyordum", list(st.quests.values()), tr)
        self.assertEqual([x["name"] for x in found], ["Wolves at the Door"])
        self.assertEqual(persona.mentioned_quests("bugün hava nasıl", list(st.quests.values()), tr), [])
        full = persona.game_context(st, all_quests=True)
        self.assertIn("Tüm diğer görevler (ayrıntılı)", full)
        self.assertIn("Kill Wolves (2/6)", full)


class ModelManagerTests(unittest.TestCase):
    def test_parse_cmdline(self):
        from feride_yoldas import models

        a = models.parse_cmdline('"C:\\x\\llama-server.exe"  -m "C:\\m\\Huihui-Qwen3.8-27B-abliterated-Q8_0.gguf" '
                                 '--host 127.0.0.1 --port 8080 -ngl 99 --alias "huihui-qwen3.8-27b"')
        self.assertEqual((a["port"], a["alias"]), (8080, "huihui-qwen3.8-27b"))
        self.assertTrue(a["yol"].endswith("Q8_0.gguf"))
        b = models.parse_cmdline("C:\\l\\llama-server.exe -m C:\\m\\gemma-4-12b-it-Q8_0.gguf --port 8082")
        self.assertEqual((b["port"], b["alias"]), (8082, "gemma-4-12b-it-Q8_0"))

    def test_installed_models_and_stop_guard(self):
        from feride_yoldas import models
        from feride_yoldas.config import Settings

        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "mmproj").mkdir()
            big = d / "buyuk-Q8_0.gguf"
            with open(big, "wb") as f:
                f.truncate(models.MIN_SIZE + 10)
            (d / "kucuk.gguf").write_bytes(b"0" * 100)
            (d / "yarim.gguf.part").write_bytes(b"0")
            old = models.MODEL_DIRS
            models.MODEL_DIRS = [d]
            try:
                found = models.installed_models()
                self.assertEqual([m["ad"] for m in found], ["buyuk-Q8_0"])
                mgr = models.ServerManager(d, Settings(d / "ayarlar.json"))
                with self.assertRaises(ValueError):
                    mgr.stop(4242)  # Feride'nin başlatmadığı sunucu asla durdurulmaz
                with self.assertRaises(ValueError):
                    mgr.start(str(d / "baska.gguf"))  # yalnızca listedeki modeller
            finally:
                models.MODEL_DIRS = old


class TranslatorFallbackTests(unittest.TestCase):
    def test_falls_back_to_chat_model_when_translation_server_down(self):
        from feride_yoldas.config import Settings
        from feride_yoldas.llm import ServerLocks
        from feride_yoldas.translate import TranslationCache, Translator

        with tempfile.TemporaryDirectory() as tmp, FakeLLM(lambda b: "Kurtları avla.") as fake:
            settings = Settings(Path(tmp) / "ayarlar.json")
            settings.update({"llm": {"profiller": [fake.profile(ad="sohbet"),
                                                   {"ad": "kapalı", "base_url": "http://127.0.0.1:9/v1", "model": "m"}],
                                     "sohbet_profili": 0, "ceviri_profili": 1, "zaman_asimi": 3}})
            cache = TranslationCache(Path(tmp) / "c.sqlite")
            tr = Translator(settings, cache, ServerLocks(), {})
            tr.start()
            try:
                tr.request("Hunt the wolves.", "gorev", prio=1)
                deadline = time.time() + 15
                while not cache.get("Hunt the wolves.") and time.time() < deadline:
                    time.sleep(0.05)
                self.assertEqual(cache.get("Hunt the wolves."), "Kurtları avla.")
            finally:
                tr.stop()
                cache.db.close()


class LuaGenTests(unittest.TestCase):
    def test_veri_file_escaping_and_keys(self):
        tr = {'He said "run"\\\n': 'O "kaç" dedi\\\n', "Wolves": "Kurtlar"}
        text = build_veri(tr, {"Wolves": "Kurtları avla"}, created="2026-11-28")
        self.assertIn(f'["{lua_hash("Wolves")}"] = "Kurtlar"', text)
        self.assertIn('\\"kaç\\"', text)
        with tempfile.TemporaryDirectory() as tmp:
            p = write_veri(tmp, tr, created="x")
            self.assertTrue(p.is_file())
            self.assertEqual(list(Path(tmp).glob(".veri-*")), [])
            try:
                from lupa import lua51
            except ImportError:
                self.skipTest("lupa yok")
            L = lua51.LuaRuntime()
            L.execute(p.read_text(encoding="utf-8"))
            ceviri = L.globals().FerideYoldas_Veri.ceviri
            self.assertEqual(ceviri[lua_hash('He said "run"\\\n')], 'O "kaç" dedi\\\n')


if __name__ == "__main__":
    unittest.main()
