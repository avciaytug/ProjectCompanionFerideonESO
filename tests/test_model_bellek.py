"""Model belleği ve çevirinin kesintiye dayanması: sayfa dosyası payı, oyun sürerken yeniden deneme,
model kapalıyken işlerin korunması, sohbetin çeviri modeline düşmesi, bilgi kutusu hazır bildirimi."""
from __future__ import annotations

import os
import shutil
import socket
import sys
import tempfile
import threading
import time
import unittest
from collections import namedtuple
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "tests"))
import yalitim  # noqa: E402,F401 - gerçek ESO klasörüne dokunulmasın
sys.path.insert(0, str(Path(__file__).resolve().parent))

from fakellm import FakeLLM  # noqa: E402

GiB = 1024 ** 3
Usage = namedtuple("Usage", "total used free")


def wait_for(cond, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cond():
            return True
        time.sleep(0.02)
    return False


def closed_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]  # kapandıktan sonra bu portta kimse dinlemiyor


class PagefileGrowthTests(unittest.TestCase):
    def grow(self, files, free_gib, total_gib=912, phys_gib=32, limit_gib=80):
        from feride_yoldas.models import pagefile_growth

        return pagefile_growth(phys_gib * GiB, limit_gib * GiB, files,
                               disk_usage=lambda d: Usage(total_gib * GiB, 0, free_gib * GiB)) / GiB

    def test_system_managed_pagefile_counts_up_to_two_times_ram(self):
        # bugün 48 GB sayfa dosyası; hesapta en çok 64 GB'a (RAM'in 2 katı) büyür, diskte 20 GB kalmalı
        self.assertEqual(self.grow([("C:", None)], free_gib=70), 16)
        self.assertEqual(self.grow([("C:", None)], free_gib=30), 10)   # disk sınırlar
        self.assertEqual(self.grow([("C:", None)], free_gib=15), 0)    # disk dolu: büyüme yok
        self.assertEqual(self.grow([("C:", None)], free_gib=500, total_gib=400), 2)  # birimin 1/8'i: 50 GB
        self.assertEqual(self.grow([("C:", None)], free_gib=200, limit_gib=100), 0)  # zaten 2 katta

    def test_big_model_waits_while_another_big_model_is_open(self):
        """2026-12-18 akşamı: oyun + FerIDE'nin 27B modeli açıkken 26B açıldı, boş commit 0,7 GB'a indi.
        O andaki ölçümlerle 26B reddedilmeli, 12B açılabilmeli."""
        from feride_yoldas import models

        phys, limit, avail = 31.6 * GiB, 77.5 * GiB, 15.5 * GiB
        grow = models.pagefile_growth(int(phys), int(limit), [("C:", None)],
                                      disk_usage=lambda d: Usage(912 * GiB, 0, 71 * GiB))
        startable = avail + grow
        big = models.memory_need(26_860_000_000)    # gemma-4-26B-A4B-it-Q8_0.gguf
        small = models.memory_need(12_670_000_000)  # gemma-4-12b-it-Q8_0.gguf
        self.assertGreater(big + models.MEMORY_MARGIN, startable)
        self.assertLessEqual(small + models.MEMORY_MARGIN, startable)
        # oyun ve FerIDE'nin modeli kapalıyken (commit'in ~32 GB'ı boşalır) büyük model yine açılabilir
        self.assertLessEqual(big + models.MEMORY_MARGIN, startable + 32 * GiB)

    def test_fixed_size_or_several_pagefiles(self):
        self.assertEqual(self.grow([("C:", 64 * GiB)], free_gib=200), 16)
        self.assertEqual(self.grow([("C:", 40 * GiB)], free_gib=200), 0)  # zaten üst sınırda
        self.assertEqual(self.grow([("C:", None), ("D:", None)], free_gib=200), 0)  # temkinli
        self.assertEqual(self.grow([], free_gib=200), 0)

        from feride_yoldas.models import pagefile_growth

        def broken(_):
            raise OSError("yok")

        self.assertEqual(pagefile_growth(32 * GiB, 80 * GiB, [("Z:", None)], disk_usage=broken), 0)

    def test_check_memory_counts_growth(self):
        from feride_yoldas import models

        tmp = tempfile.mkdtemp(prefix="feride-bellek-")
        try:
            f = Path(tmp) / "kucuk.gguf"
            f.write_bytes(b"0" * 1024)
            mgr = models.ServerManager(Path(tmp), settings=None)
            old = models.startable_commit_bytes
            try:
                models.startable_commit_bytes = lambda: 2 * GiB  # ihtiyaç ~3 GB
                with self.assertRaises(models.MemoryShort):
                    mgr.check_memory(str(f))
                models.startable_commit_bytes = lambda: 9 * GiB  # model sığar ama geriye 8 GB kalmaz
                with self.assertRaises(models.MemoryShort):
                    mgr.check_memory(str(f))
                models.startable_commit_bytes = lambda: 12 * GiB
                mgr.check_memory(str(f))  # yetiyor: hata yok
            finally:
                models.startable_commit_bytes = old
        finally:
            shutil.rmtree(tmp, ignore_errors=True)


class FakeClient:
    up: set = set()

    def __init__(self, profile, timeout=5, **kw):
        self.base = (profile.get("base_url") or "").rstrip("/")

    def health(self):
        return {"ok": self.base in FakeClient.up}


class FakeServers:
    def __init__(self):
        self.memory = False
        self.started, self.checked = [], 0

    def find(self, name):
        return {"ad": "gemma-4-12b-it-Q8_0", "yol": "C:/m/gemma-4-12b-it-Q8_0.gguf", "boyut": 1}

    def check_memory(self, path):
        from feride_yoldas.models import MemoryShort

        self.checked += 1
        if not self.memory:
            raise MemoryShort("Bellek yetmiyor: 16 GB gerekiyor, 7 GB boş.")

    def start(self, path, port=None, timeout=300):
        base = f"http://127.0.0.1:{port or 8090}/v1"
        FakeClient.up.add(base)
        self.started.append(path)
        return {"pid": 4343, "yol": path, "port": port or 8090, "alias": "gemma", "base_url": base}

    def stop(self, pid):
        return True


class AppCase(unittest.TestCase):
    def make_app(self, **kw):
        self.tmp = tempfile.mkdtemp(prefix="feride-bellek-app-")
        self.old_env = os.environ.get("FERIDE_YOLDAS_VERI")
        os.environ["FERIDE_YOLDAS_VERI"] = str(Path(self.tmp) / "veri")
        from feride_yoldas.app import FerideApp
        from feride_yoldas.config import Settings

        settings = Settings(Path(self.tmp) / "ayarlar.json")
        settings.update({"kopru": {"acik": False}, "katman": {"acik": False}, **kw.pop("settings", {})})
        kw.setdefault("game_focused_fn", lambda: False)  # bu bilgisayarda oyun açık olsa da
        self.app = FerideApp(settings, bridge_source=lambda: None, **kw)
        # bu bilgisayardaki gerçek llama-server süreçleri testleri etkilemesin (FerIDE koruması ayrıca sınanır)
        self.app.servers.foreign_ports = lambda *a, **k: set()
        return self.app

    def tearDown(self):
        if not hasattr(self, "app"):
            return
        self.app.stop()
        self.app.close()
        if self.old_env is None:
            os.environ.pop("FERIDE_YOLDAS_VERI", None)
        else:
            os.environ["FERIDE_YOLDAS_VERI"] = self.old_env
        shutil.rmtree(self.tmp, ignore_errors=True)


class GameRetryTests(AppCase):
    def test_model_starts_once_memory_frees_up_while_playing(self):
        port = closed_port()
        FakeClient.up = set()
        self.running = False
        app = self.make_app(client_factory=FakeClient, game_running_fn=lambda: self.running,
                            eso_process_fn=lambda: False,
                            settings={"modeller": {"ceviri_modeli": "gemma-4-12b", "kapat_dk": 0},
                                      "llm": {"profiller": [{"ad": "c", "base_url": f"http://127.0.0.1:{port}/v1",
                                                             "model": ""}],
                                              "sohbet_profili": 0, "ceviri_profili": 0}})
        fake = FakeServers()
        app.servers = fake
        app.model_retry_s = 0.05
        notices = []
        real = app.set_notice
        app.set_notice = lambda text, seconds=6.0: (notices.append(text), real(text, seconds))
        threading.Thread(target=app._game_loop, kwargs={"interval": 0.01}, daemon=True).start()
        self.running = True
        self.assertTrue(wait_for(lambda: fake.checked >= 5))  # oyun sürerken arada bir yeniden denendi
        self.assertEqual(fake.started, [])
        self.assertEqual(len(notices), 1, notices)  # uyarı bir kez (sessiz denemeler 10 dakikada bir)
        self.assertIn("belleği dolu", notices[0])
        self.assertFalse(any("hazırlanıyor" in n for n in notices))
        fake.memory = True  # ör. başka bir model kapandı
        self.assertTrue(wait_for(lambda: fake.started))
        self.assertTrue(wait_for(lambda: any("Türkçe çeviri açık" in n for n in notices)))
        self.assertEqual(app.auto_started, [4343])  # oyun kapanınca Feride kapatacak
        n = fake.checked
        time.sleep(0.3)
        self.assertEqual(len(fake.started), 1)  # model açıkken yeniden başlatılmaz
        self.assertEqual(fake.checked, n)        # açıkken bellek bile sorulmaz


class TranslatorOutageTests(unittest.TestCase):
    def test_jobs_wait_while_no_model_is_open_and_finish_later(self):
        from feride_yoldas.config import Settings
        from feride_yoldas.llm import ServerLocks
        from feride_yoldas.translate import TranslationCache, Translator

        down1, down2 = closed_port(), closed_port()
        with tempfile.TemporaryDirectory() as tmp, FakeLLM(lambda body: "1. Kılıç\n2. Kalkan") as fake:
            settings = Settings(Path(tmp) / "ayarlar.json")
            settings.update({"llm": {"profiller": [{"ad": "ceviri", "base_url": f"http://127.0.0.1:{down1}/v1"},
                                                   {"ad": "sohbet", "base_url": f"http://127.0.0.1:{down2}/v1"}],
                                     "ceviri_profili": 0, "sohbet_profili": 1, "zaman_asimi": 5}})
            cache = TranslationCache(Path(tmp) / "c.sqlite")
            events = []
            tr = Translator(settings, cache, ServerLocks(), {}, on_event=events.append)
            tr.retry_wait = 0.05
            tr.start()
            try:
                self.assertEqual(tr.request_templates(["Sword", "Shield"], "esya"), 2)
                # iki sunucu da kapalı (Windows'ta kapalı porta bağlanmak ~2 sn sürer)
                self.assertTrue(wait_for(lambda: "bekliyor" in tr.last_error, 20))
                self.assertEqual(tr.template_queue(), 2)  # iş kaybolmadı
                self.assertFalse([e for e in events if e.get("tur") == "ceviri_hata"])
                self.assertEqual(tr.request_templates(["Sword"], "esya"), 0)  # zaten sırada
                profiles = settings.get("llm.profiller")
                profiles[0]["base_url"] = fake.profile()["base_url"]  # çeviri modeli açıldı
                settings.update({"llm": {"profiller": profiles}})
                self.assertTrue(wait_for(lambda: tr.template_queue() == 0))
                self.assertEqual(cache.get_template("Sword"), "Kılıç")
                self.assertEqual(cache.get_template("Shield"), "Kalkan")
            finally:
                tr.stop()
                cache.close()


class LoadingServerTests(unittest.TestCase):
    def test_jobs_survive_while_model_is_still_loading(self):
        from feride_yoldas.config import Settings
        from feride_yoldas.llm import LlmClient, LlmError, ServerLocks
        from feride_yoldas.translate import TranslationCache, Translator

        with tempfile.TemporaryDirectory() as tmp, FakeLLM(lambda body: "Kılıç") as fake:
            fake.status_override = (503, '{"error":{"code":503,"message":"Loading model","type":"unavailable_error"}}')
            with self.assertRaises(LlmError) as cm:
                list(LlmClient(fake.profile(model="m"), timeout=5).stream_chat([{"role": "user", "content": "x"}]))
            self.assertTrue(cm.exception.unavailable)
            settings = Settings(Path(tmp) / "ayarlar.json")
            settings.update({"llm": {"profiller": [fake.profile(ad="ceviri", model="m")], "ceviri_profili": 0,
                                     "sohbet_profili": 0, "zaman_asimi": 5}})
            cache = TranslationCache(Path(tmp) / "c.sqlite")
            events = []
            tr = Translator(settings, cache, ServerLocks(), {}, on_event=events.append)
            tr.retry_wait = 0.05
            tr.start()
            try:
                tr.request_templates(["Sword"], "esya")
                self.assertTrue(wait_for(lambda: "bekliyor" in tr.last_error, 10))
                self.assertEqual(tr.template_queue(), 1)
                self.assertFalse([e for e in events if e.get("tur") == "ceviri_hata"])
                fake.status_override = None  # model yüklendi
                self.assertTrue(wait_for(lambda: cache.get_template("Sword") == "Kılıç"))
            finally:
                tr.stop()
                cache.close()


class ChatFallbackTests(AppCase):
    def test_chat_uses_translation_model_when_chat_model_is_down(self):
        with FakeLLM(lambda body: "Buradayım, yardım edeyim.") as fake:
            app = self.make_app(game_running_fn=lambda: False, eso_process_fn=lambda: False,
                                settings={"llm": {"profiller": [
                                    {"ad": "eski", "base_url": f"http://127.0.0.1:{closed_port()}/v1", "model": ""},
                                    fake.profile(ad="ceviri")], "sohbet_profili": 0, "ceviri_profili": 1,
                                    "zaman_asimi": 5}})
            sub = app.hub.subscribe()
            app.chat("Orada mısın?")
            self.assertTrue(wait_for(lambda: len(app.history) == 2))
            self.assertEqual(app.history[1]["content"], "Buradayım, yardım edeyim.")
            kinds = []
            while not sub.empty():
                kinds.append(sub.get()["tur"])
            self.assertNotIn("sohbet_hata", kinds)
            self.assertTrue(wait_for(lambda: not app.chat_busy))  # sohbet bitince çeviri yine sunucuyu kullanır
            self.assertEqual(app.translator.chat_base, "")

    def test_chat_error_when_every_model_is_down(self):
        app = self.make_app(game_running_fn=lambda: False, eso_process_fn=lambda: False,
                            settings={"llm": {"profiller": [
                                {"ad": "a", "base_url": f"http://127.0.0.1:{closed_port()}/v1", "model": ""},
                                {"ad": "b", "base_url": f"http://127.0.0.1:{closed_port()}/v1", "model": ""}],
                                "sohbet_profili": 0, "ceviri_profili": 1, "zaman_asimi": 5}})
        sub = app.hub.subscribe()
        app.chat("Orada mısın?")
        seen = []

        def got_error():
            while not sub.empty():
                seen.append(sub.get())
            return any(e.get("tur") == "sohbet_hata" for e in seen)

        self.assertTrue(wait_for(got_error))
        self.assertIn("ulaşılamadı", next(e for e in seen if e.get("tur") == "sohbet_hata")["hata"])


class IdeServerGuardTests(AppCase):
    """FerIDE'nin model sunucusu (FerIDE'nin llama-server'ı, Feride başlatmadı) hiçbir iş için kullanılmaz:
    FerIDE'nin önbelleği boşalırsa FerIDE'nin her adımı dakikalarca uzar."""

    def test_foreign_ports_and_cmdline(self):
        from feride_yoldas import models

        ide_exe = str(models.FERIDE_HOME / "bin" / "llama-cpp" / "b1" / "llama-server.exe")
        info = models.parse_cmdline(f'"{ide_exe}"  -m "C:\\m\\qwen.gguf" --host 127.0.0.1 --port 8080')
        self.assertEqual((info["exe"], info["port"]), (ide_exe, 8080))
        self.assertTrue(models.is_feride_binary(ide_exe))
        self.assertFalse(models.is_feride_binary("D:/llama/llama-server.exe"))
        tmp = tempfile.mkdtemp(prefix="feride-ide-")
        try:
            sm = models.ServerManager(Path(tmp), None)
            sm._save([{"pid": 12, "yol": "C:/m/gemma.gguf", "port": 8085}])
            running = [
                {"pid": 11, "port": 8080, "yol": "C:/m/qwen.gguf", "exe": ide_exe},           # FerIDE'nin
                {"pid": 12, "port": 8085, "yol": "C:/m/gemma.gguf", "exe": ide_exe},          # Feride'nin
                {"pid": 13, "port": 9000, "yol": "C:/m/x.gguf", "exe": "D:/llama/llama-server.exe"},  # kullanıcının
            ]
            self.assertEqual(sm.foreign_ports(servers=running), {8080})
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_same_model_open_in_feride_is_not_reused(self):
        from unittest import mock

        from feride_yoldas import models

        ide_exe = str(models.FERIDE_HOME / "bin" / "llama-cpp" / "b1" / "llama-server.exe")
        path = "C:/m/gemma-4-12b-it-Q8_0.gguf"
        ide = {"pid": 21, "port": 8080, "yol": path, "exe": ide_exe, "alias": "g",
               "base_url": "http://127.0.0.1:8080/v1"}
        settings = type("S", (), {"get": lambda self, key, default=None: default})()
        tmp = tempfile.mkdtemp(prefix="feride-ide-")
        try:
            sm = models.ServerManager(Path(tmp), settings)
            with mock.patch.object(models, "installed_models", lambda extra=(): [{"yol": path}]), \
                    mock.patch.object(models, "running_servers", lambda max_age=5.0: [ide]), \
                    mock.patch.object(models, "llama_server_path", lambda: None):
                with self.assertRaises(RuntimeError):  # FerIDE'ninkini döndürmedi, kendi sunucusunu açmaya çalıştı
                    sm.start(path)
                sm._save([{"pid": 21, "yol": path, "port": 8080}])  # bizim başlattığımız: yeniden kullanılır
                self.assertEqual(sm.start(path)["pid"], 21)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_feride_never_sends_work_to_ferides_server(self):
        with FakeLLM(lambda body: "FerIDE yanıtı") as ide, FakeLLM(lambda body: "Feride yanıtı") as own:
            ide_port = int(ide.url.split(":")[2].split("/")[0])
            app = self.make_app(game_running_fn=lambda: False, eso_process_fn=lambda: False,
                                settings={"llm": {"profiller": [ide.profile(ad="Qwen3.8 27B (8080)"),
                                                                own.profile(ad="gemma"),
                                                                {"ad": "kapalı", "model": "",
                                                                 "base_url": f"http://127.0.0.1:{closed_port()}/v1"}],
                                                  "sohbet_profili": 0, "ceviri_profili": 1, "zaman_asimi": 5}})

            class Guard:
                def foreign_ports(self):
                    return {ide_port}

            app.servers = Guard()
            health = app.check_health()
            self.assertFalse(health["sohbet"]["ok"])
            self.assertIn("FerIDE", health["sohbet"]["hata"])
            self.assertTrue(health["ceviri"]["ok"])
            with self.assertRaises(ValueError):
                app.select_model(base_url=ide.url)
            app.chat("Orada mısın?")  # sohbet Feride'nin modeline düşer
            self.assertTrue(wait_for(lambda: len(app.history) == 2))
            self.assertEqual(app.history[1]["content"], "Feride yanıtı")
            self.assertTrue(wait_for(lambda: not app.chat_busy))
            # çeviri sunucusu kapalıyken işler FerIDE'nin sunucusuna düşmez, bekler
            app.settings.update({"llm": {"ceviri_profili": 2}})
            app.translator.retry_wait = 0.05
            app.translator.request_templates(["Sword"], "esya", prio=5)
            app.translator.start()
            self.assertTrue(wait_for(lambda: "bekliyor" in app.translator.last_error, 10))
            self.assertEqual(app.translator.template_queue(), 1)
            self.assertEqual(ide.requests, [])
            # sohbet için ayrı model seçilmemiş: sohbet de Feride'nin çeviri profiline geçer
            app.settings.update({"llm": {"ceviri_profili": 1}})
            app._avoid_ide_server()
            self.assertEqual(app.settings.get("llm.sohbet_profili"), 1)
            self.assertTrue(wait_for(lambda: app.translator.template_queue() == 0, 10))
            self.assertEqual(ide.requests, [])


class UrgentNoticeTests(AppCase):
    def test_hovered_items_get_a_quick_reload_notice(self):
        from feride_yoldas.hashing import lua_hash

        app = self.make_app(game_running_fn=lambda: False, eso_process_fn=lambda: False)
        app.translator.request_templates = lambda texts, kind, prio=45: len(texts)
        app.translator.template_queue = lambda: 500  # toplu çeviri uzun sürüyor
        app.on_bridge_message({"t": "tr", "h": True, "esya": ["Ring of the Wild Hunt", "Adds {1} Maximum Health"]})
        app.on_bridge_message({"t": "tr", "esya": ["Bank item"]})  # toplu: acil değil
        self.assertEqual(app.template_urgent, {lua_hash("Ring of the Wild Hunt"), lua_hash("Adds {1} Maximum Health")})

        def done(text):
            app._on_translation_event({"tur": "kalip", "anahtar": lua_hash(text), "kaynak": text, "metin": "x",
                                       "kind": "esya"})

        def written():
            app._on_translation_event({"tur": "veri_yazildi", "yol": "p", "adet": 0, "kalip": 1})

        done("Bank item")
        written()
        self.assertIsNone(app.notice)  # yalnız toplu çeviri: 100'e ulaşmadı
        done("Ring of the Wild Hunt")
        written()
        self.assertIn("Baktığın eşya", app.notice["metin"])
        self.assertIn("/reloadui", app.notice["metin"])
        app.notice = None
        done("Adds {1} Maximum Health")
        written()
        self.assertIsNone(app.notice)  # 2 dakika dolmadı
        app.template_notice_at -= 121
        written()
        self.assertIn("Baktığın eşya", app.notice["metin"])
        self.assertEqual(app.template_urgent, set())


if __name__ == "__main__":
    unittest.main()
