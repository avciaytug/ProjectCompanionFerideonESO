"""Otomatik hazırlık: Windows açılışında başlama, oyun açılınca çeviri modelini başlatma, tek örnek."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def wait_for(cond, timeout=5.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cond():
            return True
        time.sleep(0.02)
    return False


class FakeClient:
    """Sağlık durumu dışarıdan ayarlanan sahte model istemcisi."""
    up: set = set()

    def __init__(self, profile, timeout=5, **kw):
        self.base = (profile.get("base_url") or "").rstrip("/")

    def health(self):
        return {"ok": self.base in FakeClient.up}


class FakeServers:
    def __init__(self):
        self.started, self.stopped = [], []

    def find(self, name):
        return {"ad": "gemma-4-12b-it-Q8_0", "yol": "C:/m/gemma-4-12b-it-Q8_0.gguf", "boyut": 1} if "gemma" in name else None

    def start(self, path, port=None, timeout=300):
        base = f"http://127.0.0.1:{port or 8090}/v1"
        FakeClient.up.add(base)
        self.started.append((path, port))
        return {"pid": 4242, "yol": path, "port": port or 8090, "alias": "gemma", "base_url": base}

    def stop(self, pid):
        self.stopped.append(pid)
        FakeClient.up.clear()
        return True

    def listing(self):
        return {"modeller": [], "calisan": []}


class GameReadinessTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp(prefix="feride-hazir-")
        os.environ["FERIDE_YOLDAS_VERI"] = self.tmp
        from feride_yoldas.app import FerideApp
        from feride_yoldas.config import Settings

        import socket

        with socket.socket() as s:  # bu makinede boş bir port (8082 gerçek bir sunucuda kullanılıyor olabilir)
            s.bind(("127.0.0.1", 0))
            self.port = s.getsockname()[1]
        FakeClient.up = {"http://127.0.0.1:8080/v1"}  # sohbet modeli açık, çeviri kapalı
        settings = Settings()
        profiles = settings.get("llm.profiller")
        profiles[1]["base_url"] = f"http://127.0.0.1:{self.port}/v1"
        settings.update({"kopru": {"acik": False}, "katman": {"acik": False},
                         "modeller": {"ceviri_modeli": "gemma-4-12b", "kapat_dk": 0.002},
                         "llm": {"ceviri_profili": 1, "profiller": profiles}})
        self.running = False
        self.app = FerideApp(settings, client_factory=FakeClient, game_running_fn=lambda: self.running)
        self.fake = FakeServers()
        self.app.servers = self.fake

    def tearDown(self):
        self.app.stop()
        self.app.close()
        os.environ.pop("FERIDE_YOLDAS_VERI", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_game_start_starts_translation_model_and_game_exit_stops_it(self):
        t = threading.Thread(target=self.app._game_loop, kwargs={"interval": 0.02}, daemon=True)
        t.start()
        time.sleep(0.1)
        self.assertEqual(self.fake.started, [])  # oyun yokken model başlatılmaz
        self.running = True
        self.assertTrue(wait_for(lambda: self.fake.started))
        # çeviri profilinin kendi portunda başlatıldı: profil aynen kullanılabilir
        self.assertEqual(self.fake.started[0], ("C:/m/gemma-4-12b-it-Q8_0.gguf", self.port))
        self.assertTrue(wait_for(lambda: self.app.notice and "hazır" in self.app.notice["metin"]))
        self.assertEqual(self.app.settings.get("llm.ceviri_profili"), 1)
        self.running = False  # oyun kapandı: kapat_dk sonra kendi başlattığımız model kapanır
        self.assertTrue(wait_for(lambda: self.fake.stopped == [4242]))
        self.assertEqual(self.app.auto_started, [])

    def test_running_translation_model_is_left_alone(self):
        FakeClient.up.add(f"http://127.0.0.1:{self.port}/v1")
        self.assertEqual(self.app.ensure_models("oyun"), [])
        self.assertEqual(self.fake.started, [])
        self.assertIn("hazır", self.app.notice["metin"])


class SingleInstanceTests(unittest.TestCase):
    def test_find_instance_requires_same_token(self):
        tmp = tempfile.mkdtemp(prefix="feride-tek-")
        os.environ["FERIDE_YOLDAS_VERI"] = tmp
        try:
            from feride_yoldas.__main__ import find_instance
            from feride_yoldas.app import FerideApp
            from feride_yoldas.config import Settings
            from feride_yoldas.server import FerideServer

            settings = Settings()
            settings.update({"kopru": {"acik": False}})
            app = FerideApp(settings, client_factory=FakeClient, game_running_fn=lambda: False)
            server = FerideServer(app, 0, token="dogru-anahtar-1234567890")
            threading.Thread(target=server.serve_forever, daemon=True).start()
            try:
                self.assertEqual(find_instance(server.port, "dogru-anahtar-1234567890"), f"http://127.0.0.1:{server.port}/")
                self.assertIsNone(find_instance(server.port, "yanlis-anahtar-123456789"))
            finally:
                server.shutdown()
                server.server_close()
                app.stop()
                app.close()
            self.assertIsNone(find_instance(server.port, "dogru-anahtar-1234567890"))  # kapalıyken
        finally:
            os.environ.pop("FERIDE_YOLDAS_VERI", None)
            shutil.rmtree(tmp, ignore_errors=True)


@unittest.skipUnless(sys.platform == "win32", "yalnız Windows")
class AutostartTests(unittest.TestCase):
    def test_enable_disable_in_temp_startup_folder(self):
        from feride_yoldas import autostart

        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            self.assertFalse(autostart.is_enabled(folder))
            try:
                link = autostart.enable(ROOT, folder)
            except RuntimeError as e:
                if os.environ.get("GITHUB_ACTIONS"):
                    # CI hizmet oturumunda WScript.Shell kısayolu yazılamayabiliyor; masaüstünde doğrulandı
                    self.skipTest(f"CI oturumunda kısayol oluşturulamadı: {e}")
                raise
            self.assertTrue(link.is_file())
            self.assertTrue(autostart.is_enabled(folder))
            self.assertTrue(autostart.disable(folder))
            self.assertFalse(autostart.is_enabled(folder))
            self.assertFalse(autostart.disable(folder))


if __name__ == "__main__":
    unittest.main()
