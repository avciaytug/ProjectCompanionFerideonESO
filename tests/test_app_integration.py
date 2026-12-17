"""Uygulama bütünü: sahte köprü kaynağı + sahte yerel model + gerçek HTTP sunucusu."""
from __future__ import annotations

import http.client
import json
import os
import queue
import shutil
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

from fakellm import FakeLLM  # noqa: E402
from test_python_core import encode_message, image_of  # noqa: E402


def wait_for(cond, timeout=8.0, step=0.03):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cond():
            return True
        time.sleep(step)
    return False


class FrameFeeder:
    """Eklenti gibi davranır: mesajları çerçeveye çevirip 'ekran görüntüsü' olarak verir."""

    def __init__(self):
        self.q: queue.Queue = queue.Queue()
        self.msg_id = 100
        self.seq = 0
        self.current = None

    def send(self, msg: dict):
        self.msg_id += 1
        for f in encode_message(msg, 2, msg_id=self.msg_id, seq0=self.seq):
            self.q.put(f)
        self.seq += 10

    def __call__(self):
        try:
            self.current = image_of(self.q.get_nowait()) + ("test",)
        except queue.Empty:
            pass
        return self.current


def translator_reply(body):
    user = body["messages"][-1]["content"]
    if "numaralı" in user:
        lines = [ln for ln in user.splitlines() if ln[:1].isdigit()]
        return "\n".join(f"{ln.split(')', 1)[0]}) TR:{ln.split(')', 1)[1].strip()}" for ln in lines)
    if "tek cümleyle" in user:
        return "Önce kapıdaki kaptanla konuş."
    if "<<<" in user:
        src = user.split("<<<", 1)[1].rsplit(">>>", 1)[0].strip()
        return "TR:" + src
    return "Merhaba yol arkadaşım! Kale kapısına gidip Yüzbaşı Rolston ile konuşmalısın."


class AppIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp = tempfile.mkdtemp(prefix="feride-test-")
        os.environ["FERIDE_YOLDAS_VERI"] = str(Path(cls.tmp) / "veri")
        # sahte ESO "live" klasörü ve kurulu eklenti
        cls.live = Path(cls.tmp) / "Elder Scrolls Online" / "live"
        (cls.live / "AddOns").mkdir(parents=True)
        (cls.live / "SavedVariables").mkdir(parents=True)
        cls.fake = FakeLLM(translator_reply, chunk=5).__enter__()

        from feride_yoldas import install
        from feride_yoldas.app import FerideApp
        from feride_yoldas.config import Settings
        from feride_yoldas.server import FerideServer

        install.install(cls.live)
        settings = Settings()
        settings.update({"llm": {"profiller": [cls.fake.profile(ad="sahte")]}, "eso": {"live_klasoru": str(cls.live)},
                         "kopru": {"yakalama_hz": 60}, "oyun": {"panoya": True}, "katman": {"acik": False}})
        cls.feeder = FrameFeeder()
        cls.clips = []  # gerçek panoya dokunma
        # game_focused_fn: bu bilgisayarda oyun önde açık olsa da toplu çeviri (ipucu) beklemesin
        cls.app = FerideApp(settings, bridge_source=cls.feeder, clipboard_fn=lambda t: cls.clips.append(t) or True,
                            game_focused_fn=lambda: False)
        cls.server = FerideServer(cls.app, 0)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.app.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.app.stop()   # iş parçacıklarını bekler
        cls.app.close()  # veritabanlarını kilit altında kapatır (yarış -> çökme olmasın)
        cls.fake.__exit__()
        time.sleep(0.2)
        shutil.rmtree(cls.tmp, ignore_errors=True)
        os.environ.pop("FERIDE_YOLDAS_VERI", None)

    # ------------------------------------------------------------ http yardımcıları
    def req(self, method, path, body=None, token=True, host=None):
        c = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=10)
        headers = {"Content-Type": "application/json", "Host": host or f"127.0.0.1:{self.server.port}"}
        if token:
            headers["X-Feride-Anahtar"] = self.server.token
        c.request(method, path, body=None if body is None else json.dumps(body), headers=headers)
        r = c.getresponse()
        data = r.read()
        c.close()
        return r.status, (json.loads(data) if data[:1] in (b"{", b"[") else data)

    def events(self, stop_when, timeout=15):
        c = http.client.HTTPConnection("127.0.0.1", self.server.port, timeout=timeout)
        c.request("GET", f"/api/olaylar?anahtar={self.server.token}", headers={"Host": f"127.0.0.1:{self.server.port}"})
        r = c.getresponse()
        got = []
        deadline = time.time() + timeout
        while time.time() < deadline:
            line = r.fp.readline().decode("utf-8").strip()
            if line.startswith("data:"):
                ev = json.loads(line[5:])
                got.append(ev)
                if stop_when(ev, got):
                    break
        c.close()
        return got

    # ------------------------------------------------------------ testler
    def test_1_security(self):
        st, _ = self.req("GET", "/api/durum", token=False)
        self.assertEqual(st, 403)
        st, _ = self.req("GET", "/api/durum", host="kotu.example:80")
        self.assertEqual(st, 403)
        st, body = self.req("GET", "/", token=False)
        self.assertEqual(st, 200)
        self.assertIn(self.server.token.encode(), body)

    def test_2_bridge_to_state_translation_and_veri(self):
        f = self.feeder
        f.send({"t": "hello", "char": "c1", "api": 101051, "lang": "en"})
        f.send({"t": "player", "name": "Aelin", "level": 14, "class": "Templar", "race": "Breton"})
        f.send({"t": "zone", "zone": "Glenumbra", "sub": "Daggerfall"})
        f.send({"t": "quest", "i": 1, "name": "The Lion's Den", "step": "Speak with Captain Rolston.", "focus": True,
                "bg": "A traitor hides in the castle.",
                "steps": [{"text": "Speak with Captain Rolston.", "vis": 0, "c": [{"t": "Talk to Captain Rolston", "n": 0, "m": 1}]}]})
        f.send({"t": "quests", "list": [{"i": 1, "name": "The Lion's Den"}], "focus": 1})
        f.send({"t": "dialog", "kind": "greeting", "npc": "Captain Rolston", "text": "Keep your voice down.",
                "opts": [{"t": "Who do you suspect?"}], "zaman": int(time.time())})
        self.assertTrue(wait_for(lambda: self.app.state.last_dialog() is not None))
        self.assertTrue(wait_for(lambda: self.app.cache.get("Keep your voice down.") == "TR:Keep your voice down."))
        self.assertTrue(wait_for(lambda: self.app.cache.get("Talk to Captain Rolston") == "TR:Talk to Captain Rolston"))
        self.assertTrue(wait_for(lambda: self.app.cache.tip("The Lion's Den", "Speak with Captain Rolston.")))
        st, d = self.req("GET", "/api/durum")
        self.assertEqual(st, 200)
        self.assertTrue(d["kopru"]["canli"])
        self.assertEqual(d["oyun"]["oyuncu"]["name"], "Aelin")
        q = d["oyun"]["gorevler"][0]
        self.assertEqual(q["tr"]["name"], "TR:The Lion's Den")
        self.assertEqual(d["oyun"]["konusmalar"][-1]["tr"], "TR:Keep your voice down.")
        self.assertEqual(d["oyun"]["ipucu"], "Önce kapıdaki kaptanla konuş.")
        veri = self.live / "AddOns" / "FerideYoldas" / "FerideYoldas_Veri.lua"
        self.assertTrue(wait_for(lambda: "TR:Keep your voice down." in veri.read_text(encoding="utf-8")))
        self.assertIn("Önce kapıdaki kaptanla konuş.", veri.read_text(encoding="utf-8"))

    def test_3_chat_streaming_over_sse(self):
        holder = {}

        def listen():
            holder["ev"] = self.events(lambda ev, got: ev.get("tur") in ("sohbet_bitti", "sohbet_hata"))

        t = threading.Thread(target=listen)
        t.start()
        time.sleep(0.3)
        st, r = self.req("POST", "/api/sohbet", {"metin": "Şimdi ne yapmalıyım?"})
        self.assertEqual(st, 200)
        t.join(20)
        kinds = [e["tur"] for e in holder["ev"]]
        self.assertIn("sohbet_basla", kinds)
        self.assertIn("sohbet_parca", kinds)
        done = [e for e in holder["ev"] if e["tur"] == "sohbet_bitti"][0]
        self.assertIn("Rolston", done["metin"])
        last = self.fake.requests[-1]
        self.assertEqual(last["messages"][0]["role"], "system")
        self.assertIn("[OYUN DURUMU]", last["messages"][-1]["content"])
        self.assertIn("Şimdi ne yapmalıyım?", last["messages"][-1]["content"])

    def test_4_in_game_question_answered(self):
        n = len(self.app.chat_log)
        self.feeder.send({"t": "ask", "text": "Kaptan bana güveniyor mu?", "n": 7, "zaman": int(time.time())})
        self.assertTrue(wait_for(lambda: len(self.app.chat_log) > n and self.app.chat_log[-1].get("bitti"), 15))
        e = self.app.chat_log[-1]
        self.assertEqual(e["kaynak"], "oyun")
        self.assertEqual(e["soru"], "Kaptan bana güveniyor mu?")
        # oyundan gelen sorunun yanıtı oyun içi panele yapıştırılmak üzere panoya gider
        self.assertTrue(wait_for(lambda: self.clips, 5))
        self.assertTrue(self.clips[-1].startswith("Feride » "))
        self.assertNotIn("\n", self.clips[-1])

    def test_5_savedvars_file_is_read(self):
        src = ROOT / "tests" / "fixtures" / "FerideYoldas_ornek.lua"
        shutil.copy(src, self.live / "SavedVariables" / "FerideYoldas.lua")
        self.assertTrue(wait_for(lambda: self.app.watcher.loaded_at > 0, 10))
        st, d = self.req("GET", "/api/durum")
        self.assertTrue(any(q["name"] == "Wolves at the Door" for q in d["oyun"]["gorevler"]))

    def test_6_settings_and_translate_endpoint(self):
        st, s = self.req("POST", "/api/ayarlar", {"persona": {"ek": "Biraz esprili ol."}, "zararli": {"x": 1}})
        self.assertEqual(st, 200)
        self.assertEqual(s["persona"]["ek"], "Biraz esprili ol.")
        self.assertNotIn("zararli", s)
        st, r = self.req("POST", "/api/cevir", {"metin": "The sea gives, and the sea takes."})
        self.assertEqual(st, 200)
        self.assertTrue(wait_for(lambda: self.app.cache.get("The sea gives, and the sea takes.")))
        st, r = self.req("POST", "/api/kur", {})
        self.assertEqual(st, 400)  # onay olmadan kurulmaz

    def test_7_skill_and_item_templates_reach_veri(self):
        self.feeder.send({"t": "tr", "h": True, "yetenek": ["Deals {1} Flame Damage over {2} seconds."],
                          "esya": ["Ring of the Wild Hunt", "Hunt or be hunted.\nOr hide."]})
        cache = self.app.cache
        self.assertTrue(wait_for(lambda: cache.get_template("Hunt or be hunted.\nOr hide."), 15))
        self.assertTrue(wait_for(lambda: cache.get_template("Deals {1} Flame Damage over {2} seconds.")))
        self.assertTrue(wait_for(lambda: cache.get_template("Ring of the Wild Hunt"), 15))  # ayrı iş: sırası gelince
        self.assertEqual(cache.get_template("Ring of the Wild Hunt"), "TR:Ring of the Wild Hunt")
        from feride_yoldas.hashing import lua_hash
        veri = self.live / "AddOns" / "FerideYoldas" / "FerideYoldas_Veri.lua"
        key = lua_hash("Deals {1} Flame Damage over {2} seconds.")
        self.assertTrue(wait_for(lambda: key in veri.read_text(encoding="utf-8"), 10))
        self.assertIn('"TR:Deals {1} Flame Damage over {2} seconds."', veri.read_text(encoding="utf-8"))
        self.assertTrue(wait_for(lambda: self.app.translator.template_queue() == 0))  # iş kapanışı az sonra
        st, d = self.req("GET", "/api/durum")
        self.assertEqual(d["ceviri"]["kalip"]["adet"], {"yetenek": 1, "esya": 2})
        self.assertEqual(d["ceviri"]["kalip"]["kuyruk"], 0)


if __name__ == "__main__":
    unittest.main()
