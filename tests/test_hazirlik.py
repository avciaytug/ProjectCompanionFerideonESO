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
sys.path.insert(0, str(ROOT / "tests"))
import yalitim  # noqa: E402,F401 - gerçek ESO klasörüne dokunulmasın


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
        self.launcher = False  # ESO başlatıcısı / oyun süreci (pencere henüz yok)
        self.focused = False   # oyun penceresi önde mi
        self.app = FerideApp(settings, client_factory=FakeClient, game_running_fn=lambda: self.running,
                             eso_process_fn=lambda: self.launcher, game_focused_fn=lambda: self.focused)
        self.fake = FakeServers()
        self.app.servers = self.fake
        self.exits: list[str] = []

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

    def test_falls_back_to_smaller_model_when_memory_is_short(self):
        from feride_yoldas import models

        self.app.settings.update({"modeller": {"ceviri_modeli": "gemma-4-26B-A4B-it-Q8_0",
                                               "ceviri_yedek": "gemma-4-12b-it-Q8_0"}})
        self.fake.find = lambda name: {"ad": name, "yol": f"C:/m/{name}.gguf", "boyut": 1}
        self.short = {"26B"}

        def check(path):
            if any(s in path for s in self.short):
                raise models.MemoryShort("dolu")

        self.fake.check_memory = check
        real_start = self.fake.start

        def start(path, port=None, timeout=300):  # gerçek sunucu gibi: takma ad dosya adından
            srv = real_start(path, port, timeout)
            srv["alias"] = Path(path).stem
            return srv

        self.fake.start = start
        self.assertEqual(self.app.ensure_models("oyun"), ["gemma-4-12b-it-Q8_0"])  # büyük sığmadı: küçüğü
        self.assertEqual(self.fake.started, [("C:/m/gemma-4-12b-it-Q8_0.gguf", self.port)])
        prof = self.app.settings.profile("ceviri")  # aynı portta açılan modelin adı profile yazılır
        self.assertEqual(prof["model"], "gemma-4-12b-it-Q8_0")
        self.assertEqual(prof["ad"], f"gemma-4-12b-it-Q8_0 ({self.port})")
        self.assertIn("hazır", self.app.notice["metin"])
        self.app.stop_auto_models()
        self.short = {"26B", "12b"}  # ikisi de sığmıyor: bellek uyarısı, model açılmaz
        self.assertEqual(self.app.ensure_models("oyun"), [])
        self.assertIn("belleği dolu", self.app.notice["metin"])
        self.short = set()
        self.assertEqual(self.app.ensure_models("tekrar"), ["gemma-4-26B-A4B-it-Q8_0"])  # bellek boşalınca büyüğü
        self.assertEqual(self.app.settings.profile("ceviri")["model"], "gemma-4-26B-A4B-it-Q8_0")

    def test_running_translation_model_is_left_alone(self):
        FakeClient.up.add(f"http://127.0.0.1:{self.port}/v1")
        self.assertEqual(self.app.ensure_models("oyun"), [])
        self.assertEqual(self.fake.started, [])
        self.assertIn("hazır", self.app.notice["metin"])

    # ------------------------------------------------ "oyunla" kipi (masaüstü kısayolları)
    def _game_mode(self, grace=0.2, wait_limit=30.0):
        self.app.exit_with_game = True
        self.app.exit_grace = grace
        self.app.game_wait_limit = wait_limit
        self.app.close_settle = 0.05
        self.app.on_exit = lambda: self.exits.append(self.app.exit_reason)
        self.bulk = 0  # oyun sonrası bitirilecek toplu çeviri
        self.app.translator.bulk_left = lambda: self.bulk

    def _run_loop(self):
        threading.Thread(target=self.app._game_loop, kwargs={"interval": 0.02}, daemon=True).start()

    def test_game_mode_exits_after_game_closes_and_stops_own_model(self):
        self.app.settings.update({"modeller": {"kapat_dk": 0}})  # model yalnız Feride kapanırken dursun
        self._game_mode()
        self._run_loop()
        self.running = True
        self.assertTrue(wait_for(lambda: self.app.auto_started == [4242]))
        time.sleep(0.4)
        self.assertEqual(self.exits, [])  # oyun açıkken kapanmaz
        self.assertEqual(self.fake.stopped, [])
        self.running = False
        self.assertTrue(wait_for(lambda: self.exits))
        self.assertEqual(self.exits, ["oyun kapandı"])
        self.assertEqual(self.fake.stopped, [4242])  # GPU belleği boşalır
        self.assertEqual(self.app.auto_started, [])

    def _play_and_close(self):
        self.running = True
        self.assertTrue(wait_for(lambda: self.app.game_seen))
        time.sleep(0.1)
        self.running = False

    def test_after_game_finishes_bulk_translation_then_exits(self):
        self.app.settings.update({"modeller": {"kapat_dk": 0}})
        self._game_mode()
        self.bulk = 3
        self._run_loop()
        self.running = True
        self.assertTrue(wait_for(lambda: self.app.auto_started == [4242]))
        self.running = False
        time.sleep(0.5)
        self.assertEqual(self.exits, [])  # bekleyen toplu çeviri var: oyun kapalıyken (ekran kartı boşken) biter
        self.assertIsNotNone(self.app.after_game_at)
        self.assertEqual(self.fake.stopped, [])  # model çeviri için açık kalır
        self.bulk = 0
        self.assertTrue(wait_for(lambda: self.exits))
        self.assertEqual(self.exits, ["oyun kapandı"])
        self.assertEqual(self.fake.stopped, [4242])

    def test_after_game_translation_has_a_time_limit(self):
        self.app.settings.update({"ceviri": {"oyun_sonrasi_dk": 0.005}})  # 0,3 sn
        self._game_mode()
        self.bulk = 50
        self._run_loop()
        self._play_and_close()
        self.assertTrue(wait_for(lambda: self.exits))
        self.assertEqual(self.exits, ["oyun kapandı"])

    def test_after_game_ends_at_once_if_translation_model_is_down(self):
        self._game_mode()
        self.bulk = 50
        self._run_loop()
        self._play_and_close()
        time.sleep(0.3)
        self.assertEqual(self.exits, [])
        self.app.health = {"ceviri": {"ok": False}}
        self.assertTrue(wait_for(lambda: self.exits))

    def test_game_reopened_without_feride_closes_feride(self):
        self._game_mode()
        self.bulk = 50
        self._run_loop()
        self._play_and_close()
        self.launcher = True  # oyun kapanırken ESO süreçleri bir süre daha açık kalabilir
        time.sleep(0.4)
        self.assertEqual(self.exits, [])
        self.launcher = False  # hepsi bitti; bekleyen çeviri sürüyor
        time.sleep(0.2)
        self.assertEqual(self.exits, [])
        self.launcher = True  # oyun Steam'den (Feride'siz) yeniden açılıyor
        self.assertTrue(wait_for(lambda: self.exits))
        self.assertEqual(self.exits, ["oyun Feride'siz yeniden açıldı"])

    def test_new_game_window_does_not_pull_feride_back(self):
        self._game_mode()
        self.bulk = 50
        self._run_loop()
        self._play_and_close()
        time.sleep(0.3)
        started = len(self.fake.started)
        self.running = True  # yeni oyun penceresi
        self.assertTrue(wait_for(lambda: self.exits))
        self.assertEqual(self.exits, ["oyun Feride'siz yeniden açıldı"])
        time.sleep(0.1)
        self.assertEqual(len(self.fake.started), started)  # yeni oyun için model başlatılmadı

    def test_reattach_follows_the_next_game(self):
        self._game_mode()
        self.bulk = 50
        self._run_loop()
        self._play_and_close()
        time.sleep(0.3)
        self.app.reattach()  # "ESO + Feride" yeniden tıklandı (Feride hâlâ çeviri bitiriyordu)
        self.launcher = True
        time.sleep(0.3)
        self.running = True
        time.sleep(0.3)
        self.assertEqual(self.exits, [])
        self.assertTrue(self.app.game_seen)
        self.running = self.launcher = False
        self.bulk = 0
        self.assertTrue(wait_for(lambda: self.exits))
        self.assertEqual(self.exits, ["oyun kapandı"])

    def test_catch_up_starts_model_translates_then_exits(self):
        self._game_mode()
        self.bulk = 4
        self._run_loop()
        self.app.begin_catch_up()  # oyun kapalıyken: bekleyen çeviriyi bitir
        self.assertTrue(wait_for(lambda: self.app.auto_started == [4242]))  # model kendisi açtı
        time.sleep(0.3)
        self.assertEqual(self.exits, [])
        self.bulk = 0
        self.assertTrue(wait_for(lambda: self.exits))
        self.assertEqual(self.exits, ["bekleyen çeviriler bitti"])
        self.assertEqual(self.fake.stopped, [4242])

    def test_catch_up_gives_way_to_the_game(self):
        self._game_mode()
        self.bulk = 4
        self._run_loop()
        self.app.begin_catch_up()
        self.assertTrue(wait_for(lambda: self.app.auto_started == [4242]))
        time.sleep(0.2)
        self.running = True  # kullanıcı oyunu (Feride'siz) açtı
        self.assertTrue(wait_for(lambda: self.exits))
        self.assertEqual(self.exits, ["oyun Feride'siz yeniden açıldı"])
        self.assertEqual(self.fake.stopped, [4242])

    def test_bulk_translation_waits_only_while_game_is_in_front(self):
        self.assertTrue(self.app.bulk_allowed())  # oyun kapalı
        self.app.game_running = True
        self.focused = True
        self.assertFalse(self.app.bulk_allowed())  # oyun önde: model oyunu takmasın
        self.focused = False
        self.assertTrue(self.app.bulk_allowed())  # simge durumunda ya da başka pencere önde
        self.focused = True
        self.app.settings.update({"ceviri": {"oyunda_bekle": False}})
        self.assertTrue(self.app.bulk_allowed())
        self.assertIs(self.app.translator.bulk_gate.__func__, type(self.app).bulk_allowed)

    def test_game_mode_waits_while_launcher_runs(self):
        self._game_mode(grace=0.2, wait_limit=0.1)
        self.launcher = True  # ZOS başlatıcısı yama yapıyor, oyun penceresi henüz yok
        self._run_loop()
        time.sleep(0.5)
        self.assertEqual(self.exits, [])  # bekleme sınırı geçti ama başlatıcı açık
        self.launcher = False  # başlatıcı kapatıldı, oyun hiç açılmadı
        self.assertTrue(wait_for(lambda: self.exits))
        self.assertEqual(self.exits, ["başlatıcı ya da pencere kapandı"])

    def test_game_mode_stays_while_feride_window_is_open(self):
        self._game_mode(grace=0.2, wait_limit=0.1)
        sub = self.app.hub.subscribe()  # açık Feride penceresi = canlı olay bağlantısı
        self._run_loop()
        time.sleep(0.5)
        self.assertEqual(self.exits, [])
        self.app.hub.unsubscribe(sub)  # pencere kapandı
        self.assertTrue(wait_for(lambda: self.exits))

    def test_game_mode_gives_up_if_game_never_starts(self):
        self._game_mode(grace=5.0, wait_limit=0.2)
        self._run_loop()
        self.assertTrue(wait_for(lambda: self.exits))
        self.assertEqual(self.exits, ["oyun açılmadı"])

    def test_normal_mode_never_exits_by_itself(self):
        self.app.on_exit = lambda: self.exits.append(self.app.exit_reason)
        self.app.exit_grace = self.app.game_wait_limit = 0.05
        self._run_loop()
        self.running = True
        time.sleep(0.2)
        self.running = False
        time.sleep(0.4)
        self.assertEqual(self.exits, [])

    def test_stop_also_stops_own_models(self):
        self.app.ensure_models("oyun")
        self.assertEqual(self.app.auto_started, [4242])
        self.app.stop()
        self.assertEqual(self.fake.stopped, [4242])
        self.assertEqual(self.app.auto_started, [])


class StopEndpointTests(unittest.TestCase):
    def test_kapat_needs_token_and_requests_exit(self):
        import urllib.error
        import urllib.request

        tmp = tempfile.mkdtemp(prefix="feride-kapat-")
        os.environ["FERIDE_YOLDAS_VERI"] = tmp
        try:
            from feride_yoldas.app import FerideApp
            from feride_yoldas.config import Settings
            from feride_yoldas.server import FerideServer

            settings = Settings()
            settings.update({"kopru": {"acik": False}})
            app = FerideApp(settings, client_factory=FakeClient, game_running_fn=lambda: False,
                            eso_process_fn=lambda: False, game_focused_fn=lambda: False)
            exits = []
            app.on_exit = lambda: exits.append(app.exit_reason)
            token = "dogru-anahtar-1234567890"
            server = FerideServer(app, 0, token=token)
            threading.Thread(target=server.serve_forever, daemon=True).start()

            def post(tok):
                req = urllib.request.Request(f"http://127.0.0.1:{server.port}/api/kapat", data=b"{}", method="POST",
                                             headers={"X-Feride-Anahtar": tok, "Content-Type": "application/json"})
                try:
                    with urllib.request.urlopen(req, timeout=5) as r:
                        return r.status
                except urllib.error.HTTPError as e:
                    return e.code

            try:
                self.assertEqual(post("yanlis-anahtar-123456789"), 403)
                time.sleep(0.5)
                self.assertEqual(exits, [])
                self.assertEqual(post(token), 200)
                self.assertTrue(wait_for(lambda: exits))
                self.assertEqual(exits, ["elle"])
                # "ESO + Feride" yeniden tıklanınca çalışan Feride yeni oyunu bekler
                from feride_yoldas.__main__ import reattach_instance

                app.game_seen, app.after_game_at = True, time.time()
                self.assertFalse(reattach_instance(f"http://127.0.0.1:{server.port}/", "yanlis-anahtar-123456789"))
                self.assertTrue(app.game_seen)
                self.assertTrue(reattach_instance(f"http://127.0.0.1:{server.port}/", token))
                self.assertFalse(app.game_seen)
                self.assertIsNone(app.after_game_at)
                self.assertTrue(app.exit_with_game)
            finally:
                server.shutdown()
                server.server_close()
                app.stop()
                app.close()
        finally:
            os.environ.pop("FERIDE_YOLDAS_VERI", None)
            shutil.rmtree(tmp, ignore_errors=True)


class LaunchGameTests(unittest.TestCase):
    class _Settings:
        def __init__(self, launcher=""):
            self.launcher = launcher

        def get(self, key, default=None):
            return self.launcher if key == "oyun.baslatici" else default

    def test_launch_uses_steam_unless_game_is_already_open(self):
        from unittest import mock

        from feride_yoldas import __main__ as cli
        from feride_yoldas import capture

        with mock.patch.object(capture, "find_eso_window", return_value=None), \
                mock.patch.object(cli.os, "startfile", create=True) as start:
            self.assertEqual(cli.launch_game(self._Settings()), cli.ESO_STEAM_URL)
            start.assert_called_once_with(cli.ESO_STEAM_URL)
        with mock.patch.object(capture, "find_eso_window", return_value=1234), \
                mock.patch.object(cli.os, "startfile", create=True) as start:
            self.assertEqual(cli.launch_game(self._Settings()), "zaten açık")
            start.assert_not_called()


class SteamLibraryTests(unittest.TestCase):
    def test_finds_eso_in_extra_steam_library(self):
        from unittest import mock

        from feride_yoldas import shortcuts

        with tempfile.TemporaryDirectory() as d:
            root, lib = Path(d) / "Steam", Path(d) / "OyunDiski"
            (root / "steamapps").mkdir(parents=True)
            vdf = '"libraryfolders"\n{\n\t"0"\n\t{\n\t\t"path"\t\t"%s"\n\t}\n}\n' % str(lib).replace("\\", "\\\\")
            (root / "steamapps" / "libraryfolders.vdf").write_text(vdf, encoding="utf-8")
            self.assertEqual(shortcuts.steam_libraries([root]), [lib, root])
            exe = lib / shortcuts.ESO_REL
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"")
            with mock.patch.object(shortcuts, "steam_roots", return_value=[root]):
                self.assertEqual(shortcuts.find_eso_exe(), exe)


@unittest.skipUnless(sys.platform == "win32", "yalnız Windows")
class ShortcutTests(unittest.TestCase):
    def test_desktop_links_start_feride_with_the_game(self):
        from feride_yoldas import shortcuts, winlink

        with tempfile.TemporaryDirectory() as d:
            folder = Path(d)
            links = shortcuts.create_desktop(ROOT, folder)
            # "Feride Yoldaş.lnk" adı aynen (ANSI kod sayfasından geçip "Yoldas" olmadan) yazılmalı
            self.assertEqual(sorted(p.name for p in folder.iterdir()), sorted([shortcuts.GAME_LINK, shortcuts.APP_LINK]))
            self.assertEqual(sorted(p.name for p in links), sorted([shortcuts.GAME_LINK, shortcuts.APP_LINK]))
            game = winlink.read(folder / shortcuts.GAME_LINK)
            self.assertEqual(Path(game["hedef"]), Path(shortcuts.pythonw_path()))
            self.assertEqual(game["argumanlar"], "-m feride_yoldas baslat --pencere-yok --oyunla --oyunu-ac")
            self.assertEqual(Path(game["klasor"]), ROOT)
            app = winlink.read(folder / shortcuts.APP_LINK)
            self.assertEqual(app["argumanlar"], "-m feride_yoldas baslat --oyunla")
            self.assertEqual(Path(app["simge"]), shortcuts.ICON)
            self.assertIn("Türkçe", app["aciklama"])
            self.assertEqual(shortcuts.remove_desktop(folder), 2)
            self.assertFalse(any(folder.iterdir()))


@unittest.skipUnless(sys.platform == "win32", "yalnız Windows")
class WinLinkTests(unittest.TestCase):
    def test_unicode_names_and_fields_round_trip(self):
        from feride_yoldas import winlink

        with tempfile.TemporaryDirectory() as d:
            # Ω ve ą Türkçe kod sayfasında da yok: WScript.Shell bunları "?" ve "a" yapıp kaydedemiyordu
            link = Path(d) / "Feride Yoldaş Ωą.lnk"
            winlink.create(link, sys.executable, "-m feride_yoldas baslat", d, icon=sys.executable,
                           description="Türkçe açıklama: ğüşıöç İ Ω", show_cmd=winlink.SW_SHOWMINNOACTIVE)
            self.assertEqual([p.name for p in Path(d).iterdir()], [link.name])
            info = winlink.read(link)
            self.assertEqual(Path(info["hedef"]), Path(sys.executable))
            self.assertEqual(info["argumanlar"], "-m feride_yoldas baslat")
            self.assertEqual(Path(info["klasor"]), Path(d))
            self.assertEqual(info["aciklama"], "Türkçe açıklama: ğüşıöç İ Ω")
            self.assertEqual(Path(info["simge"]), Path(sys.executable))
            self.assertEqual(info["pencere"], winlink.SW_SHOWMINNOACTIVE)


@unittest.skipUnless(sys.platform == "win32", "yalnız Windows")
class OverlayWindowStyleTests(unittest.TestCase):
    """Altyazı ve sohbet katmanları: tıklamaları geçiren, odak çalmayan, görev çubuğunda olmayan pencereler.
    (Tk ilk -alpha çağrısında stili sıfırladığı için bu bayraklar bir ara hiç uygulanmıyordu.)"""

    NEED = 0x20 | 0x80 | 0x08000000  # TRANSPARENT | TOOLWINDOW | NOACTIVATE

    def test_overlay_windows_keep_click_through_tool_style(self):
        try:
            import tkinter
            tkinter.Tk().destroy()
        except Exception as e:  # noqa: BLE001
            self.skipTest(f"Tk penceresi açılamadı: {e}")
        from feride_yoldas import overlay

        class FakeSettings:
            def get(self, key, default=None):
                return default

        class FakeApp:
            settings = FakeSettings()
            chat_log: list = []

        ov = overlay.SubtitleOverlay(FakeApp())
        try:
            ov.root.update()
            for win in (ov.root, ov.chat):
                ex = overlay.overlay_style(win)
                self.assertEqual(ex & self.NEED, self.NEED, hex(ex))
                self.assertFalse(ex & 0x40000, hex(ex))  # APPWINDOW yok
            off = (-6000, -6000, 1920, 1080)  # ekran dışında göster: testte ekranda bir şey belirmesin
            ov._apply_fonts(1080)
            ov._show({"who": "Feride", "text": "Merhaba", "opts": ["1. Evet"], "pending": False, "key": None}, off)
            ov._show_chat(off, (100, 100, 400, 300))
            ov.root.update()
            for win in (ov.root, ov.chat):
                ex = overlay.overlay_style(win)
                self.assertEqual(ex & self.NEED, self.NEED, hex(ex))
            ov._hide()
            ov._hide_chat()
            ov.root.update()
            self.assertEqual(overlay.overlay_style(ov.root) & self.NEED, self.NEED)
        finally:
            ov.root.destroy()


@unittest.skipUnless(sys.platform == "win32", "yalnız Windows")
class ProcessListTests(unittest.TestCase):
    def test_process_names_include_this_python(self):
        from feride_yoldas import capture

        names = capture.process_names()
        self.assertIn(Path(sys.executable).name.lower(), names)
        self.assertNotIn("python.exe", capture.ESO_PROCESSES)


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
            link = autostart.enable(ROOT, folder)
            self.assertEqual([p.name for p in folder.iterdir()], [autostart.LINK_NAME])  # "Yoldaş" aynen
            self.assertTrue(link.is_file())
            self.assertTrue(autostart.is_enabled(folder))
            self.assertTrue(autostart.disable(folder))
            self.assertFalse(autostart.is_enabled(folder))
            self.assertFalse(autostart.disable(folder))


if __name__ == "__main__":
    unittest.main()
