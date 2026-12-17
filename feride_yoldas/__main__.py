"""Komut satırı:  python -m feride_yoldas [baslat|kur|durum|kopru-testi]"""
from __future__ import annotations

import argparse
import ctypes
import logging
import os
import shutil
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

from . import __version__, install
from .config import Settings, data_dir


def _edge_path() -> str | None:
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles"), os.environ.get("LOCALAPPDATA")):
        if base:
            p = Path(base) / "Microsoft" / "Edge" / "Application" / "msedge.exe"
            if p.is_file():
                return str(p)
    return shutil.which("msedge")


def open_window(url: str, mode: str = "edge") -> str:
    """Ayrı bir uygulama penceresi açar (Edge --app); olmazsa varsayılan tarayıcı."""
    edge = _edge_path() if mode == "edge" else None
    if edge:
        try:
            sw = ctypes.windll.user32.GetSystemMetrics(0) if sys.platform == "win32" else 1600
            sh = ctypes.windll.user32.GetSystemMetrics(1) if sys.platform == "win32" else 1000
        except OSError:
            sw, sh = 1600, 1000
        w, h = 560, max(600, min(1100, sh - 120))
        profile = data_dir() / "pencere-profili"
        subprocess.Popen([edge, f"--app={url}", f"--user-data-dir={profile}", "--no-first-run",
                          "--no-default-browser-check", f"--window-size={w},{h}",
                          f"--window-position={max(0, sw - w - 30)},40"],
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        return "edge"
    webbrowser.open(url)
    return "tarayici"


ESO_STEAM_URL = "steam://rungameid/306130"


def launch_game(settings) -> str:
    """Oyunu başlatır (varsayılan: Steam). Oyun zaten açıksa dokunmaz."""
    from . import capture

    if capture.find_eso_window():
        return "zaten açık"
    target = (settings.get("oyun.baslatici", "") or ESO_STEAM_URL).strip()
    if target.lower().startswith(("steam://", "http://", "https://")) or not Path(target).suffix:
        os.startfile(target)  # noqa: S606 - kullanıcının oyun başlatıcısı
    else:
        subprocess.Popen([target], cwd=str(Path(target).parent))
    return target


def run_until_stopped(app, settings) -> None:
    """Ana iş parçacığı: altyazı katmanı açıksa onun döngüsü, değilse bekleme (Ctrl+C ya da app.request_exit)."""
    stop = threading.Event()
    if settings.get("katman.acik", True) or settings.get("katman.sohbet", True):
        try:
            from .overlay import SubtitleOverlay
            overlay = SubtitleOverlay(app)
        except Exception as e:  # noqa: BLE001 - tkinter yoksa uygulama yine çalışır
            print(f"Altyazı katmanı açılamadı: {e}")
        else:
            app.on_exit = overlay.stop
            print("Türkçe altyazı katmanı hazır (oyunda NPC konuşurken ekranın altında görünür).")
            overlay.run()
            return
    app.on_exit = stop.set
    try:
        while not stop.wait(1):
            pass
    except KeyboardInterrupt:
        pass


def find_instance(port: int, token: str) -> str | None:
    """Bu bilgisayarda zaten çalışan Feride (aynı anahtarla yanıt veren yerel sunucu) varsa adresi."""
    import urllib.request

    url = f"http://127.0.0.1:{port}/"
    try:
        req = urllib.request.Request(url + "api/durum", headers={"X-Feride-Anahtar": token})
        with urllib.request.urlopen(req, timeout=2) as r:
            return url if r.status == 200 else None
    except OSError:
        return None


def reattach_instance(url: str, token: str) -> bool:
    """Oyun kapandıktan sonra hâlâ (görünmeden çeviri bitiren) çalışan Feride'ye yeni oyunu beklemesini söyler;
    yoksa oyun açılınca "Feride'siz açıldı" diye kapanırdı."""
    import urllib.request

    try:
        req = urllib.request.Request(url + "api/oyunla", data=b"{}", method="POST",
                                     headers={"X-Feride-Anahtar": token, "Content-Type": "application/json"})
        with urllib.request.urlopen(req, timeout=3) as r:
            return r.status == 200
    except OSError:
        return False


def cmd_start(args) -> int:
    from .app import FerideApp
    from .server import FerideServer, load_token, pick_port

    settings = Settings()
    token = load_token(data_dir() / "anahtar.txt")
    preferred = args.port or int(settings.get("arayuz.port", 8777))
    running = find_instance(preferred, token)
    catch_up = bool(getattr(args, "bekleyenler", False))
    if catch_up:
        from . import capture

        if running:
            print("Feride zaten çalışıyor; bekleyen çevirileri o bitirir.")
            return 0
        if capture.find_eso_window():
            print("Oyun açık: bekleyen çeviriler oyun kapanınca yapılır.")
            return 1
    if running and getattr(args, "oyunla", False):
        reattach_instance(running, token)  # oyun açılmadan önce: yeni oyuna bağlansın
    if getattr(args, "oyunu_ac", False):
        try:
            print(f"Oyun başlatılıyor: {launch_game(settings)}")
        except OSError as e:  # Steam yoksa ya da başlatıcı yolu yanlışsa Feride yine açılır
            logging.getLogger("feride").warning("Oyun başlatılamadı: %s", e)
            print(f"Oyun başlatılamadı: {e} (Ayarlar: oyun.baslatici)")
    if running:
        # Tek örnek: zaten çalışan Feride'nin penceresini aç (ikinci kopya başlatma)
        print(f"Feride zaten çalışıyor: {running}")
        if not args.pencere_yok:
            open_window(running, settings.get("arayuz.tarayici", "edge"))
        return 0
    app = FerideApp(settings)
    app.exit_with_game = bool(getattr(args, "oyunla", False))
    port = pick_port(preferred)
    server = FerideServer(app, port, token=token)
    app.start()
    if catch_up:
        app.begin_catch_up()
        print("Bekleyen çeviriler yapılıyor; bitince (ya da oyun açılınca) Feride kapanır.")
    url = server.url
    print(f"Feride Yoldaş {__version__} çalışıyor: {url}")
    live = app.live_dir()
    print(f"ESO klasörü: {live or 'bulunamadı'}")
    if live and not install.installed_version(live):
        print("Uyarı: eklenti kurulu değil. Kurmak için:  python -m feride_yoldas kur")
    threading.Thread(target=server.serve_forever, name="feride-sunucu", daemon=True).start()
    if not args.pencere_yok:
        how = open_window(url, settings.get("arayuz.tarayici", "edge"))
        print("Pencere açıldı." if how == "edge" else "Tarayıcıda açıldı.")
    print("Oyunla birlikte çalışıyor; oyun ve Feride penceresi kapanınca Feride de kapanır." if app.exit_with_game
          else "Kapatmak için bu pencerede Ctrl+C (ya da Feride penceresinde Ayarlar > Feride'yi kapat).")
    try:
        run_until_stopped(app, settings)
        print(f"Kapatılıyor... {app.exit_reason}".strip())
    finally:
        server.shutdown()
        app.stop()
    return 0


def cmd_demo(args) -> int:
    """Oyun olmadan dene: örnek kayıt + örnek NPC konuşması, gerçek yerel modelle (ayrı veri klasörü)."""
    from .config import ROOT

    base = data_dir()
    os.environ["FERIDE_YOLDAS_VERI"] = str(base / "demo")
    from .app import FerideApp
    from .server import FerideServer, pick_port

    settings = Settings()
    main_llm = Settings(base / "ayarlar.json").get("llm")  # asıl ayarlardaki model seçimi kullanılır
    settings.update({"kopru": {"acik": False}, "ceviri": {"oyuna_yaz": False}, "llm": main_llm})
    sample = ROOT / "tests" / "fixtures" / "FerideYoldas_ornek.lua"
    app = FerideApp(settings)
    app.watcher.path_fn = lambda: sample
    server = FerideServer(app, pick_port(args.port or 0))
    app.start()
    threading.Thread(target=server.serve_forever, daemon=True).start()

    def live_dialog():
        time.sleep(3)
        app.on_bridge_message({"t": "dialog", "kind": "conversation", "npc": "Captain Rolston", "zaman": int(time.time()),
                               "text": "Lieutenant Gaston has been seen near the old crypt at night. Follow him, "
                                       "but do not let him see you.",
                               "opts": [{"t": "I'll follow him."}, {"t": "Why do you trust me with this?"}]})

    threading.Thread(target=live_dialog, daemon=True).start()
    print(f"Feride Yoldaş DEMO: {server.url}  (örnek veri; oyun gerekmez)")
    if not args.pencere_yok:
        open_window(server.url, settings.get("arayuz.tarayici", "edge"))
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        pass
    finally:
        server.shutdown()
        app.stop()
    return 0


def cmd_install(args) -> int:
    settings = Settings()
    live = install.find_live_dir(settings.get("eso.live_klasoru", ""))
    if not live:
        print("ESO klasörü bulunamadı. Ayarlar'da 'eso.live_klasoru' alanını doldurun "
              "(ör. C:\\Users\\<ad>\\Documents\\Elder Scrolls Online\\live).")
        return 2
    target = install.addon_target(live)
    print(f"Hedef: {target}")
    if install.installed_version(live):
        print(f"Kurulu sürüm: {install.installed_version(live)} (yedeği veri/yedek altına alınacak)")
    if install.eso_running():
        if install.installed_version(live):
            print("Not: oyun açık. Güncelleme için oyunda /reloadui yapmanız yeterli.")
        else:
            print("Not: oyun açık. İlk kurulumda yeni eklenti görünsün diye oyunu kapatıp açın.")
    if not args.evet:
        ans = input("Eklenti kurulsun mu? [e/H] ").strip().lower()
        if ans not in ("e", "evet", "y", "yes"):
            print("Vazgeçildi.")
            return 1
    install.install(live)
    print(f"Kuruldu: {target}")
    if args.eskiyi_tasi:
        moved = install.move_old_addon(live)
        if moved:
            print(f"Eski FerIDEAssistant eklentisi silinmeden şuraya taşındı: {moved}")
    return 0


def cmd_status(args) -> int:
    from .llm import LlmClient, LlmError

    settings = Settings()
    live = install.find_live_dir(settings.get("eso.live_klasoru", ""))
    print(f"Feride Yoldaş {__version__}")
    print(f"Veri klasörü : {data_dir()}")
    print(f"ESO klasörü  : {live or 'bulunamadı'}")
    if live:
        print(f"Eklenti      : {install.installed_version(live) or 'kurulu değil'}")
        sv = install.savedvars_file(live)
        print(f"Kayıt dosyası: {'var' if sv.is_file() else 'yok (oyunda /reloadui sonrası oluşur)'}")
        if (live / "AddOns" / install.OLD_ADDON_NAME).is_dir():
            print("Eski eklenti : FerIDEAssistant hâlâ kurulu (oyunda hata verebilir)")
    for which in ("sohbet", "ceviri"):
        prof = settings.profile(which)
        try:
            h = LlmClient(prof, timeout=5).health()
        except LlmError as e:
            h = {"ok": False, "hata": str(e)}
        print(f"Model ({which}): {prof.get('ad')} -> {'hazır ' + str(h.get('modeller')) if h.get('ok') else h.get('hata')}")
    from . import capture
    print(f"Oyun penceresi: {'açık' if capture.find_eso_window() else 'kapalı'}")
    return 0


def cmd_kb(args) -> int:
    """UESP'nin resmi XML dökümünü indirip yerel bilgi tabanını kurar."""
    from . import bilgi

    base = data_dir() / "bilgi"
    dump = bilgi.download_dump(base / "indirilen", lambda s: print(s, flush=True))
    bilgi.build_from_dump(dump, base / "uesp.sqlite", lambda s: print(s, flush=True))
    print("Kaynak: UESP wiki (uesp.net), CC BY-SA 2.5")
    return 0


def cmd_model_start(args) -> int:
    """Kurulu bir GGUF modelini (FerIDE ya da Feride klasörlerinden) yerel llama-server ile başlatır."""
    from . import models

    settings = Settings()
    mgr = models.ServerManager(data_dir(), settings)
    m = mgr.find(args.model)
    if not m:
        print(f"Model bulunamadı: {args.model}. Kurulu modeller:")
        for x in models.installed_models():
            print(f"  {x['ad']}  ({x['boyut_gb']} GB)")
        return 2
    print(f"Başlatılıyor: {m['ad']} ({m['boyut_gb']} GB)…")
    srv = mgr.start(m["yol"], port=args.port or None)
    print(f"Hazır: {srv['base_url']}  (konsol penceresi kapatılınca durur)")
    return 0


def cmd_env(args) -> int:
    """Kurulum betiği için makine okunur ortam raporu (anahtar=değer satırları)."""
    from . import models

    settings = Settings()
    live = install.find_live_dir(settings.get("eso.live_klasoru", ""))
    print(f"live={live or ''}")
    print(f"llama={models.llama_server_path() or ''}")
    for m in models.installed_models():
        print(f"model={m['ad']}")
    return 0


def cmd_autostart(args) -> int:
    from . import autostart
    from .config import ROOT

    if args.islem == "ac":
        link = autostart.enable(ROOT)
        print(f"Windows açılışında arka planda başlayacak: {link}")
    elif args.islem == "kapat":
        print("Kaldırıldı." if autostart.disable() else "Zaten kapalıydı.")
    else:
        print("açık" if autostart.is_enabled() else "kapalı")
    return 0


def cmd_stop(args) -> int:
    """Çalışan Feride'yi kapatır."""
    import urllib.request

    from .server import load_token

    settings = Settings()
    port = int(settings.get("arayuz.port", 8777))
    token = load_token(data_dir() / "anahtar.txt")
    if not find_instance(port, token):
        print("Çalışan Feride yok.")
        return 0
    req = urllib.request.Request(f"http://127.0.0.1:{port}/api/kapat", data=b"{}", method="POST",
                                 headers={"X-Feride-Anahtar": token, "Content-Type": "application/json"})
    try:
        urllib.request.urlopen(req, timeout=5).read()
    except OSError as e:  # eski sürüm (uç nokta yok) ya da bağlantı koptu
        print(f"Feride kapatılamadı: {e}. Görev Yöneticisi'nden pythonw.exe (feride_yoldas) sürecini kapatın.")
        return 1
    print("Feride kapatılıyor.")
    return 0


def cmd_shortcuts(args) -> int:
    """Masaüstüne 'ESO + Feride' ve 'Feride Yoldaş' kısayollarını koyar."""
    from . import shortcuts
    from .config import ROOT

    for link in shortcuts.create_desktop(ROOT):
        print(f"Kısayol: {link}")
    return 0


def cmd_set(args) -> int:
    """Ayar yaz:  ayarla modeller.otomatik gemma-4-12b   |   ayarla llm.ceviri_profili 0"""
    import json as _json

    try:
        value = _json.loads(args.deger)
    except ValueError:
        value = args.deger
    patch: dict = {}
    cur = patch
    parts = args.anahtar.split(".")
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
    cur[parts[-1]] = value
    Settings().update(patch)
    print(f"{args.anahtar} = {value!r}")
    return 0


def cmd_bridge_test(args) -> int:
    from .bridge import BridgeReader

    got = []
    reader = BridgeReader(got.append, hz=15)
    deadline = time.time() + args.sure
    print(f"{args.sure} sn boyunca şerit okunuyor (oyunda '/feride test' yazabilirsiniz)...")
    while time.time() < deadline:
        try:
            g = reader._grab()
            if g:
                reader.process(*g)
        except Exception as e:  # noqa: BLE001
            reader.stats.son_hata = str(e)
        time.sleep(1 / 15)
    s = reader.stats.as_dict()
    print(f"Durum: {s['durum']} | yöntem: {s['yontem']} | hücre: {s['hucre']} px | çerçeve: {s['cerceve']} | "
          f"hata: {s['hata']} | yakalama: {s['yakalama_ms']} ms")
    if s["son_hata"]:
        print(f"Son hata: {s['son_hata']}")
    for m in got:
        print(" ", m.get("t"), (m.get("text") or m.get("name") or m.get("zone") or "")[:80])
    return 0 if got else 1


def main(argv=None) -> int:
    level = logging.INFO if os.environ.get("FERIDE_YOLDAS_LOG") else logging.WARNING
    fmt = "%(asctime)s %(name)s %(levelname)s %(message)s"
    if sys.stdout is None or sys.stderr is None:
        # pythonw (Windows açılışında konsolsuz başlatma): çıktılar ve günlük dosyaya
        from logging.handlers import RotatingFileHandler

        log_file = data_dir() / "feride.log"
        sys.stdout = sys.stderr = open(log_file, "a", encoding="utf-8", buffering=1)
        handler = RotatingFileHandler(log_file.with_suffix(".hata.log"), maxBytes=1_000_000, backupCount=2,
                                      encoding="utf-8")
        logging.basicConfig(level=level, format=fmt, handlers=[handler])
    else:
        logging.basicConfig(level=level, format=fmt)
    try:
        sys.stdout.reconfigure(encoding="utf-8")
    except (AttributeError, ValueError):
        pass
    ap = argparse.ArgumentParser(prog="feride_yoldas", description="Feride Yoldaş — ESO için Türkçe yol arkadaşı")
    sub = ap.add_subparsers(dest="komut")
    p = sub.add_parser("baslat", help="uygulamayı başlat (varsayılan)")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--pencere-yok", action="store_true", help="pencere açma, yalnız sunucu")
    p.add_argument("--oyunla", action="store_true",
                   help="oyun kapanınca Feride de kapansın (önce bekleyen toplu çeviriyi görünmeden bitirir)")
    p.add_argument("--bekleyenler", action="store_true",
                   help="oyun kapalıyken bekleyen yetenek/eşya/set/CP çevirilerini bitir ve kapan")
    p.add_argument("--oyunu-ac", action="store_true", help="oyunu da başlat (varsayılan: Steam)")
    p = sub.add_parser("kur", help="eklentiyi ESO AddOns klasörüne kur")
    p.add_argument("--evet", action="store_true", help="onay sormadan kur")
    p.add_argument("--eskiyi-tasi", action="store_true", help="eski FerIDEAssistant eklentisini yedeğe taşı")
    sub.add_parser("durum", help="kurulum ve bağlantı durumunu göster")
    sub.add_parser("bilgi-indir", help="UESP dökümünü indirip yerel ESO bilgi tabanını kur")
    p = sub.add_parser("model-baslat", help="kurulu bir modeli yerel llama-server ile başlat")
    p.add_argument("model", help="model adı (parçası) ya da .gguf yolu")
    p.add_argument("--port", type=int, default=0)
    sub.add_parser("ortam", help="kurulum için ortam raporu")
    p = sub.add_parser("baslangic", help="Windows açılışında arka planda başlatma: ac | kapat | durum")
    p.add_argument("islem", choices=["ac", "kapat", "durum"])
    sub.add_parser("kisayollar", help="masaüstüne 'ESO + Feride' ve 'Feride Yoldaş' kısayollarını koy")
    sub.add_parser("kapat", help="çalışan Feride'yi kapat")
    p = sub.add_parser("ayarla", help="ayar yaz (ör. modeller.otomatik gemma-4-12b)")
    p.add_argument("anahtar")
    p.add_argument("deger")
    p = sub.add_parser("demo", help="oyun olmadan örnek veriyle dene")
    p.add_argument("--port", type=int, default=0)
    p.add_argument("--pencere-yok", action="store_true")
    p = sub.add_parser("kopru-testi", help="veri şeridini birkaç saniye okuyup sonucu yaz")
    p.add_argument("--sure", type=float, default=10.0)
    args = ap.parse_args(argv)
    if args.komut in (None, "baslat"):
        if args.komut is None:
            args.port, args.pencere_yok, args.oyunla, args.oyunu_ac = 0, False, False, False
        return cmd_start(args)
    return {"kur": cmd_install, "durum": cmd_status, "kopru-testi": cmd_bridge_test,
            "demo": cmd_demo, "bilgi-indir": cmd_kb, "model-baslat": cmd_model_start,
            "ayarla": cmd_set, "ortam": cmd_env, "baslangic": cmd_autostart, "kisayollar": cmd_shortcuts,
            "kapat": cmd_stop}[args.komut](args)


if __name__ == "__main__":
    sys.exit(main())
