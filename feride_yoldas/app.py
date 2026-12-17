"""Feride Yoldaş uygulama çekirdeği: köprü + kayıt + çeviri + sohbet + ses bir arada."""
from __future__ import annotations

import copy
import json
import logging
import queue
import threading
import time
import uuid
from pathlib import Path

from . import autostart, bilgi, clipboard, install, models, persona
from .bridge import BridgeReader, png_bytes
from .config import Settings, data_dir
from .journal import Journal
from .llm import LlmClient, LlmError, ServerLocks
from .savedvars import SavedVarsWatcher
from .state import GameState
from .translate import TranslationCache, Translator, load_glossary
from . import tts

log = logging.getLogger("feride")

ACTION_LABELS = {
    "ne_yapmali": "Ne yapmalıyım?",
    "gorev_anlat": "Görevi anlat",
    "konusma": "Son konuşmayı yorumla",
    "hikaye": "Hikâyeyi özetle",
    "bolge": "Bu bölgeyi anlat",
    "gorevlerim": "Görevlerim: nerede kaldım?",
}


IDE_SERVER_MSG = ("Bu model sunucusu FerIDE'nin; Feride onu kullanmaz (FerIDE'nin işini yavaşlatır). "
                  "Feride kendi modelini kullanır.")


def _local_port(url: str) -> int | None:
    """127.0.0.1 / localhost adresinin portu (başka adreslerde None)."""
    from urllib.parse import urlparse
    try:
        u = urlparse(url or "")
        if (u.hostname or "") in ("127.0.0.1", "localhost", "::1"):
            return u.port
    except ValueError:
        pass
    return None


class EventHub:
    """Sunucu-gönderimli olaylar (SSE) için yayın kanalı."""

    def __init__(self):
        self.subs: list[queue.Queue] = []
        self.lock = threading.Lock()

    def subscribe(self) -> queue.Queue:
        q: queue.Queue = queue.Queue(maxsize=500)
        with self.lock:
            self.subs.append(q)
        return q

    def unsubscribe(self, q):
        with self.lock:
            if q in self.subs:
                self.subs.remove(q)

    def publish(self, event: dict):
        with self.lock:
            subs = list(self.subs)
        for q in subs:
            try:
                q.put_nowait(event)
            except queue.Full:
                pass


class FerideApp:
    def __init__(self, settings: Settings | None = None, bridge_source=None, client_factory=LlmClient,
                 clipboard_fn=clipboard.set_text, game_running_fn=None, eso_process_fn=None, game_focused_fn=None):
        self.settings = settings or Settings()
        self.clipboard_fn = clipboard_fn
        if game_running_fn is None:
            from . import capture
            game_running_fn = lambda: capture.find_eso_window() is not None  # noqa: E731
        if eso_process_fn is None:
            from . import capture
            eso_process_fn = capture.eso_processes_running
        if game_focused_fn is None:
            from . import capture
            game_focused_fn = capture.eso_in_foreground
        self.game_running_fn = game_running_fn
        self.eso_process_fn = eso_process_fn
        self.game_focused_fn = game_focused_fn
        self.game_running = False
        self.game_seen = False
        # "oyunla" kipi (masaüstü kısayolları): oyun penceresi açılana dek ESO başlatıcısı (yama, giriş) sürerken
        # bekler; hiç açılmazsa game_wait_limit, başlatıcı kapanınca exit_grace sonra kapanır. Oyun bir kez
        # açıldıysa oyun kapanınca kapanır: başlatıcı Feride'yi tutmaz, oyun Feride'siz yeniden açılırsa Feride
        # ona bağlanmaz. Yalnızca bekleyen toplu çeviri varsa oyun kapalıyken (ekran kartı boşken) bitirmek için
        # en çok "ceviri.oyun_sonrasi_dk" kalır, görünmeden çalışır.
        self.exit_with_game = False
        self.exit_grace = 90.0
        self.game_wait_limit = 15 * 60.0
        self.close_settle = 12.0          # oyun kapandıktan sonra kayıt dosyasının (SV) okunması için bekleme
        self.after_game_at: float | None = None
        self._eso_gone_after_game = False  # oyun kapandıktan sonra ESO süreçleri bir kez tamamen bitti mi
        self.catch_up = False              # yalnızca oyun kapalıyken bekleyen çeviriyi bitirmek için açıldı
        self.alive_at: float | None = None
        self.on_exit = None              # ana döngüyü bitiren çağrı (__main__ verir)
        self.exit_reason = ""
        self.started_at = time.time()
        self.auto_started: list[int] = []
        self._auto_lock = threading.Lock()
        self.notice: dict | None = None
        self._ensure_lock = threading.Lock()
        self.data = data_dir()
        # FerIDE'nin model sunucusu için istemci hiç üretilmez (sohbet de çeviri de): FerIDE'nin önbelleği
        # boşalırsa FerIDE'nin her adımı dakikalarca uzar.
        self.client_factory = self._guarded(client_factory)
        self.journal = Journal(self.data / "gunluk.sqlite")
        self.state = GameState(self.journal)
        self.cache = TranslationCache(self.data / "ceviri.sqlite")
        self.glossary = load_glossary(self.data / "sozluk.json")
        self.locks = ServerLocks()
        self.hub = EventHub()
        self.translator = Translator(self.settings, self.cache, self.locks, self.glossary,
                                     on_event=self._on_translation_event, addon_dir_fn=self.addon_dir,
                                     client_factory=self.client_factory)
        self.translator.bulk_gate = self.bulk_allowed
        self.bridge_source = bridge_source
        self.bridge: BridgeReader | None = None
        self.servers = models.ServerManager(self.data, self.settings)
        self.model_loading: dict | None = None
        self.kb = bilgi.KnowledgeBase(self.data / "bilgi" / "uesp.sqlite")
        self.translator.kb = self.kb
        self.kb_job: dict | None = None
        self.watcher = SavedVarsWatcher(self.sv_path, self._on_savedvars)
        self.history: list[dict] = []
        self.chat_log: list[dict] = []
        self.partial_by_key: dict[str, str] = {}  # akan (yarım) çeviriler: altyazı katmanı için
        self.template_new = 0          # oyuna yazılmayı bekleyen yeni yetenek/eşya çevirisi
        self.template_written = 0      # oyuna yazılmış ama henüz duyurulmamış
        self.template_notice_at = 0.0
        self.template_urgent: set[str] = set()  # bilgi kutusu açıkken istenen kalıplar (anahtar)
        self.template_urgent_ready = 0          # bunlardan çevrilip henüz duyurulmayanlar
        self.model_retry_s = 60.0               # oyun sürerken kapalı çeviri modelini yeniden deneme aralığı
        self._model_retry_at = 0.0
        self._short_notice_at = 0.0
        self.chat_lock = threading.Lock()
        self.chat_cancel = threading.Event()
        self.chat_busy = False
        self.health: dict = {}
        self.speaker: tts.Speaker | None = None
        self._live_cache: tuple[float, Path | None] = (0.0, None)
        self._stop = threading.Event()
        self._started = False

    # ------------------------------------------------------------ yollar
    def live_dir(self) -> Path | None:
        t, p = self._live_cache
        if time.monotonic() - t > 30 or p is None:
            p = install.find_live_dir(self.settings.get("eso.live_klasoru", ""))
            self._live_cache = (time.monotonic(), p)
        return p

    def addon_dir(self) -> Path | None:
        live = self.live_dir()
        if not live:
            return None
        target = install.addon_target(live)
        return target if target.is_dir() else None

    def sv_path(self) -> Path | None:
        live = self.live_dir()
        return install.savedvars_file(live) if live else None

    # ------------------------------------------------------------ yaşam döngüsü
    def _guarded(self, factory):
        def make(profile, *args, **kwargs):
            if self.is_ide_server((profile or {}).get("base_url") or ""):
                raise LlmError(IDE_SERVER_MSG, unavailable=True)
            return factory(profile, *args, **kwargs)

        make.inner = factory
        return make

    def is_ide_server(self, base_url: str) -> bool:
        """Adres FerIDE'nin model sunucusu mu (FerIDE'nin llama-server'ı, Feride başlatmadı)."""
        port = _local_port(base_url)
        fn = getattr(getattr(self, "servers", None), "foreign_ports", None)
        if not port or fn is None:
            return False
        try:
            return port in fn()
        except Exception:  # noqa: BLE001
            return False

    def _avoid_ide_server(self):
        """Sohbet profili FerIDE'nin sunucusunu gösteriyorsa ve sohbet için ayrı model seçilmemişse sohbet de
        Feride'nin çeviri modelini kullanır."""
        if self.settings.get("modeller.otomatik", "") or "":
            return  # sohbet modeli ayrıca seçilmiş: ensure_models / _autostart_model kendi sunucusunu açar
        if not self.is_ide_server(self.settings.profile("sohbet").get("base_url") or ""):
            return
        if self.is_ide_server(self.settings.profile("ceviri").get("base_url") or ""):
            return
        self.settings.update({"llm": {"sohbet_profili": self.settings.get("llm.ceviri_profili", 0)}})

    def start(self):
        if self._started:
            return
        self._started = True
        try:
            self.translator.retry_untranslated()  # eski sürümün İngilizce bıraktığı adlar yeniden çevrilsin
        except Exception:  # noqa: BLE001
            log.exception("çevrilmemiş kalıplar yeniden sıraya konamadı")
        self.translator.start()
        self.watcher.start()
        if self.settings.get("kopru.acik", True):
            self.start_bridge()
        scan = getattr(self.servers, "foreign_ports", None)
        if scan is not None:  # FerIDE sunucusu taraması önceden yapılsın: ilk çeviri/sohbet beklemesin
            threading.Thread(target=scan, name="feride-ide-tarama", daemon=True).start()
        threading.Thread(target=self._health_loop, name="feride-saglik", daemon=True).start()
        threading.Thread(target=self._autostart_model, name="feride-model-oto", daemon=True).start()
        threading.Thread(target=self._game_loop, name="feride-oyun", daemon=True).start()

    # ------------------------------------------------------------ oyun izleyici: oyun açılınca hazırlan
    def set_notice(self, text: str, seconds: float = 6.0):
        self.notice = {"metin": text, "bitis": time.time() + seconds}
        self.hub.publish({"tur": "bildirim", "metin": text})

    def request_exit(self, reason: str = ""):
        """Feride'yi kapatır (oyun kapandı / elle). Kendi başlattığı model sunucularını da kapatır
        (GPU belleği boşalsın); ana döngü on_exit ile biter."""
        self.exit_reason = reason
        if self.auto_started:
            self.stop_auto_models()
        if self.on_exit:
            try:
                self.on_exit()
            except Exception:  # noqa: BLE001
                log.exception("kapanış çağrısı başarısız")

    def _game_loop(self, interval: float = 3.0):
        """ESO açılınca çeviri (ve gerekirse sohbet) modelini hazırlar; oyun kapanınca kendi açtıklarını kapatır.
        "Oyunla" kipinde oyun, başlatıcı ve Feride penceresi kapandıktan kısa süre sonra Feride de kapanır."""
        closed_at = None
        while not self._stop.is_set():
            try:
                running = bool(self.game_running_fn())
            except Exception:  # noqa: BLE001
                running = False
            # önce: oyun Feride'siz yeniden açıldıysa onun için model başlatılmasın
            if self.exit_with_game and self._should_exit(running):
                if not self.exit_reason:
                    self.exit_reason = ("oyun kapandı" if self.game_seen else
                                        ("başlatıcı ya da pencere kapandı" if self.alive_at else "oyun açılmadı"))
                self.request_exit(self.exit_reason)
                return
            if running and not self.game_running:
                closed_at = None
                self.game_seen = True
                self.hub.publish({"tur": "oyun_acildi"})
                self._model_retry_at = time.time() + self.model_retry_s
                threading.Thread(target=self.ensure_models, args=("oyun",), name="feride-hazirla", daemon=True).start()
            elif running and time.time() >= self._model_retry_at and not self._ensure_lock.locked():
                # çeviri modeli açılamadıysa (ör. bellek doluydu) ya da sonradan kapandıysa: bellek boşalınca açılır
                self._model_retry_at = time.time() + self.model_retry_s
                threading.Thread(target=self.ensure_models, args=("tekrar",), name="feride-hazirla", daemon=True).start()
            elif not running and self.game_running:
                closed_at = time.time()
                self.hub.publish({"tur": "oyun_kapandi"})
            self.game_running = running
            wait_min = float(self.settings.get("modeller.kapat_dk", 3) or 0)
            # "oyunla" kipinde model Feride kapanırken durur (oyun sonrası toplu çeviri modeli kullanır)
            if closed_at and wait_min > 0 and not self.exit_with_game and time.time() - closed_at > wait_min * 60:
                closed_at = None
                self.stop_auto_models()
            self._stop.wait(interval)

    def _eso_processes(self) -> bool:
        try:
            return bool(self.eso_process_fn())
        except Exception:  # noqa: BLE001
            return False

    def _should_exit(self, game_running: bool) -> bool:
        """Oyunla kipi: oyun penceresi ya da açık bir Feride penceresi (canlı olay bağlantısı) varsa sürer.
        Oyun henüz açılmadıysa ESO başlatıcısı da bekletir. Oyun kapandıysa bekleyen toplu çeviri bitene dek
        (en çok ceviri.oyun_sonrasi_dk) sürer; bu sırada oyun yeniden açılırsa (Feride'siz) hemen kapanır."""
        now = time.time()
        with self.hub.lock:
            window_open = bool(self.hub.subs)
        if window_open:  # Feride penceresi açık: kullanıcı Feride'yi kullanıyor (yeni oyuna da bağlanır)
            self.alive_at = now
            if game_running:
                self.after_game_at = None
            return False
        if self.after_game_at is not None and now - self.after_game_at >= self.close_settle and game_running:
            # oyun kapandıktan sonra yeniden açıldı ama "ESO + Feride" ile değil (o önce /api/oyunla çağırır)
            self.exit_reason = "oyun Feride'siz yeniden açıldı"
            return True
        if game_running:
            self.alive_at = now
            self.after_game_at = None
            return False
        if not self.game_seen:
            if self._eso_processes():
                self.alive_at = now
                return False
            if self.alive_at is None:
                return now - self.started_at > self.game_wait_limit
            return now - self.alive_at > self.exit_grace
        if self.after_game_at is None:
            self.after_game_at = now
            self._eso_gone_after_game = False
        waited = now - self.after_game_at
        if waited < self.close_settle:
            return False  # oyun yeni kapandı: kayıt dosyası okunsun, başlatıcı kapansın
        if not self._eso_processes():
            self._eso_gone_after_game = True
        elif self._eso_gone_after_game:
            # ESO süreçleri bitmişti, yeniden başladı: oyun Feride'siz açılıyor
            self.exit_reason = "oyun Feride'siz yeniden açıldı"
            return True
        health = (self.health or {}).get("ceviri")
        if isinstance(health, dict) and health.get("ok") is False and not self._ensure_lock.locked():
            return True  # çeviri modeli kapalı (açılmıyor da): bekleyecek bir iş yok
        limit = float(self.settings.get("ceviri.oyun_sonrasi_dk", 60) or 0) * 60
        done = not (waited < limit and self.translator.bulk_left() > 0)
        if done and self.catch_up:
            self.exit_reason = "bekleyen çeviriler bitti" if waited < limit else "süre doldu"
        return done

    def begin_catch_up(self):
        """Oyun kapalıyken (ör. yeni sürüm kurulunca) bekleyen toplu çeviriyi bitirir, sonra kapanır. Oyun açılırsa
        hemen kapanır (oyunla yarışmaz). Çeviri modelini kendisi açar, kapanırken kapatır."""
        self.catch_up = True
        self.exit_with_game = True
        self.game_seen = True
        self.after_game_at = time.time()
        self._eso_gone_after_game = False
        threading.Thread(target=self.ensure_models, args=("elle",), name="feride-hazirla", daemon=True).start()

    def reattach(self):
        """Oyunla kipinde (ör. "ESO + Feride" yeniden tıklandı) oyun kapalıyken çalışan Feride yeni oyunu bekler."""
        now = time.time()
        self.exit_with_game = True
        self.game_seen = False
        self.after_game_at = None
        self._eso_gone_after_game = False
        self.exit_reason = ""
        self.alive_at = now
        self.started_at = now
        return {"ok": True}

    def bulk_allowed(self) -> bool:
        """Toplu çeviri (karakterin tüm yetenek/eşya/set/CP metinleri) oyun önde açıkken bekler: model oyunla aynı
        ekran kartını ve belleği kullanır, oyunu takar. Oyun kapalı, simge durumunda ya da arkadaysa çalışır."""
        if not self.settings.get("ceviri.oyunda_bekle", True) or not self.game_running:
            return True
        try:
            return not self.game_focused_fn()
        except Exception:  # noqa: BLE001
            return True

    @staticmethod
    def _free_local_port(url: str) -> int | None:
        """Profilin adresi 127.0.0.1:<port> ve port boşsa o port (profil aynen çalışsın diye)."""
        import socket
        from urllib.parse import urlparse

        u = urlparse(url or "")
        if (u.hostname or "") not in ("127.0.0.1", "localhost") or not u.port:
            return None
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", u.port))
                return u.port
            except OSError:
                return None

    def ensure_models(self, reason: str = "") -> list[str]:
        """Çeviri ve sohbet profilleri kapalıysa ayarlardaki modelleri başlatır. Başlatılanların adlarını döndürür.
        reason "tekrar": oyun sürerken dakikada bir sessiz deneme (başarı ve seyrek bellek uyarısı dışında sessiz)."""
        quiet = reason == "tekrar"
        started: list[str] = []
        short = False
        with self._ensure_lock:
            for target, key in (("ceviri", "modeller.ceviri_modeli"), ("sohbet", "modeller.otomatik")):
                name = self.settings.get(key, "") or ""
                if not name:
                    continue
                prof = self.settings.profile(target)
                try:
                    if self.client_factory(prof, timeout=5).health().get("ok"):
                        continue
                except LlmError:
                    pass
                names = [name]
                backup = (self.settings.get("modeller.ceviri_yedek", "") or "") if target == "ceviri" else ""
                if backup and backup != name:
                    names.append(backup)  # ana model belleğe sığmazsa (ör. FerIDE büyük bir model açtıysa) küçüğü
                found = [m for m in (self.servers.find(n) for n in names) if m]
                if not found:
                    if not quiet:
                        self.set_notice(f"Model bulunamadı: {name}", 8)
                    continue
                label = "Çeviri" if target == "ceviri" else "Sohbet"
                srv = None
                for i, m in enumerate(found):
                    last = i == len(found) - 1
                    try:
                        check = getattr(self.servers, "check_memory", None)
                        if check:
                            check(m["yol"])  # bellek yoksa "hazırlanıyor" demeden vazgeç
                        self.set_notice(f"{label} modeli hazırlanıyor: {m['ad']}…", 60)
                        srv = self.servers.start(m["yol"], port=self._free_local_port(prof.get("base_url", "")))
                        break
                    except models.MemoryShort:
                        if last:
                            short = True
                            self._memory_notice(label, quiet)
                    except Exception as e:  # noqa: BLE001
                        if last:
                            self._model_retry_at = time.time() + 600  # bozuk kurulumu dakikada bir yüklemeye çalışma
                            if not quiet or time.time() - self._short_notice_at >= 600:
                                self._short_notice_at = time.time()
                                self.set_notice(f"{label} modeli başlatılamadı: {e}", 10)
                if srv is None:
                    continue
                with self._auto_lock:
                    if srv.get("pid") and srv["pid"] not in self.auto_started:
                        self.auto_started.append(srv["pid"])
                if srv["base_url"].rstrip("/") != (prof.get("base_url") or "").rstrip("/"):
                    idx = self._ensure_profile(srv)
                    self.settings.update({"llm": {f"{target}_profili": idx}})
                else:
                    self._refresh_profile(target, srv)  # aynı port, başka model (ör. yedek ya da yeni seçilen)
                started.append(m["ad"])
            self._avoid_ide_server()
            self.check_health()
        if started:
            self.set_notice("Feride hazır: Türkçe çeviri açık.", 6)
        elif reason == "oyun" and not short:
            ok = (self.health.get("ceviri") or {}).get("ok") or (self.health.get("sohbet") or {}).get("ok")
            self.set_notice("Feride hazır." if ok else "Feride: çeviri modeli kapalı (Ayarlar > Model).", 6)
        return started

    def _memory_notice(self, label: str, quiet: bool):
        """Bellek dolu uyarısı: ilk denemede hemen, sessiz denemelerde en sık 10 dakikada bir."""
        now = time.time()
        if quiet and now - self._short_notice_at < 600:
            return
        self._short_notice_at = now
        self.set_notice(f"{label} modeli şimdilik açılamadı: bilgisayarın belleği dolu (başka bir model açık olabilir). "
                        "Bellek boşalınca Feride kendisi yeniden dener.", 12)

    def stop_auto_models(self):
        """Yalnızca Feride'nin oyun için kendi başlattığı model sunucularını kapatır."""
        with self._auto_lock:
            pids, self.auto_started = list(self.auto_started), []
        for pid in pids:
            try:
                self.servers.stop(pid)
            except Exception:  # noqa: BLE001
                pass
        if pids and not self._stop.is_set():
            self.check_health()

    def _autostart_model(self):
        """Sohbet modeli kapalıysa ve kurulumda varsayılan model seçildiyse onu başlatır (sıfırdan kurulum)."""
        default = self.settings.get("modeller.otomatik", "") or ""
        if not default:
            return
        prof = self.settings.profile("sohbet")
        try:
            if self.client_factory(prof, timeout=5).health().get("ok"):
                return
        except LlmError:
            pass
        m = self.servers.find(default)
        if m:
            try:
                self.select_model(path=m["yol"])
            except ValueError:
                pass

    def start_bridge(self):
        if self.bridge and self.bridge.is_alive():
            return
        self.bridge = BridgeReader(self.on_bridge_message, hz=float(self.settings.get("kopru.yakalama_hz", 12)),
                                   method=self.settings.get("kopru.yontem", "otomatik"), source=self.bridge_source)
        self.bridge.start()

    def stop_bridge(self):
        if self.bridge:
            self.bridge.stop()
            self.bridge = None

    def stop(self, join_timeout: float = 10.0):
        """Arka plan iş parçacıklarını durdurur ve bitmelerini bekler (veritabanları sonra kapatılabilsin)."""
        self._stop.set()
        bridge = self.bridge
        self.stop_bridge()
        self.translator.stop()
        self.translator.cancel_current.set()
        self.watcher.stop()
        self.chat_cancel.set()
        for t in (bridge, self.translator, self.watcher):
            if t is not None and t.is_alive():
                t.join(join_timeout)
        with self.chat_lock:  # süren sohbet yanıtı bitsin
            pass
        if self.speaker:
            self.speaker.close()
        self.stop_auto_models()  # Feride kapanırken oyun için başlattığı modeli de kapatır

    def close(self):
        """stop() sonrası: veritabanlarını kilit altında kapatır."""
        self.journal.close()
        self.cache.close()
        if self.kb.db is not None:
            with self.kb.lock:
                self.kb.db.close()
                self.kb.db = None

    def _health_loop(self):
        while not self._stop.is_set():
            self.check_health()
            self._stop.wait(15)

    def check_health(self) -> dict:
        out = {}
        for which in ("sohbet", "ceviri"):
            prof = self.settings.profile(which)
            try:
                out[which] = dict(self.client_factory(prof, timeout=5).health(), ad=prof.get("ad"),
                                  base_url=prof.get("base_url"))
            except LlmError as e:
                out[which] = {"ok": False, "hata": str(e), "ad": prof.get("ad"), "base_url": prof.get("base_url")}
        self.health = out
        return out

    # ------------------------------------------------------------ gelen veri
    def on_bridge_message(self, msg: dict):
        changes = self.state.apply(msg, "köprü")
        self._react(changes, live=True)
        shown = [c[0] for c in changes if c[0] != "tr"]  # kalıp istekleri ekranda bir şey değiştirmez
        if shown:
            self.hub.publish({"tur": "durum", "surum": self.state.version, "degisen": shown})

    def _on_savedvars(self, root: dict):
        changes = self.state.apply_savedvars(root)
        self._react(changes, live=False)
        self.hub.publish({"tur": "durum", "surum": self.state.version, "degisen": ["kayit"]})

    def _quest_texts(self, q: dict) -> list[str]:
        texts = [q.get("name", ""), q.get("step", ""), q.get("bg", "")]
        for st in q.get("steps") or []:
            texts.append(st.get("text", ""))
            texts.append(st.get("over", ""))
            texts += [c.get("t", "") for c in st.get("c") or []]
        return [t for t in texts if t]

    def _react(self, changes: list[tuple], live: bool):
        auto_dialog = self.settings.get("ceviri.otomatik_konusma", True)
        auto_quest = self.settings.get("ceviri.otomatik_gorev", True)
        last_old = None
        for kind, data in changes:
            if kind == "dialog" and auto_dialog:
                self.translator.request(data.get("text", ""), "konusma", prio=1, stream=True)
                self.translator.request_batch([o.get("t", "") for o in data.get("opts") or []], "secenek", prio=2)
            elif kind == "dialog_old":
                last_old = data
            elif kind == "quest" and auto_quest:
                prio = 8 if data.get("focus") else 15
                self.translator.request_batch(self._quest_texts(data), "gorev", prio=prio)
                if data.get("focus") and self.settings.get("ceviri.ipucu", True):
                    self.translator.request_tip(data)
            elif kind == "quests" and auto_quest:
                for q in list(self.state.quests.values()):
                    self.translator.request_batch(self._quest_texts(q), "gorev", prio=8 if q.get("focus") else 18)
                fq = self.state.focused_quest()
                if fq and self.settings.get("ceviri.ipucu", True):
                    self.translator.request_tip(fq)
            elif kind == "book" and self.settings.get("ceviri.kitaplar", False):
                self.translator.request(data.get("body", ""), "kitap", prio=30)
            elif kind == "ask" and live:
                self.chat(data.get("text", ""), origin="oyun")
            elif kind == "test":
                self.hub.publish({"tur": "kopru_test", "metin": data.get("text", ""), "n": data.get("n")})
            elif kind == "tr" and self.settings.get("ceviri.yetenek_esya", True):
                # bilgi kutusu açıkken gelen istek hemen; toplu tarama ve kayıttakiler ipuçlarından sonra
                prio = 3 if data.get("acil") else (46 if data.get("kayit") else 45)
                for k in ("yetenek", "esya"):
                    if data.get(k):
                        self.translator.request_templates(data[k], k, prio=prio)
                        if data.get("acil") and len(self.template_urgent) < 500:
                            from .hashing import lua_hash
                            self.template_urgent.update(lua_hash(t) for t in data[k] if t)
        if last_old is not None and auto_dialog:
            self.translator.request(last_old.get("text", ""), "konusma", prio=12)

    def partial(self, text: str) -> str | None:
        """Bu metnin şu an akmakta olan yarım çevirisi (yoksa None)."""
        from .hashing import lua_hash
        return self.partial_by_key.get(lua_hash((text or "").strip()))

    def _on_translation_event(self, ev: dict):
        if ev.get("tur") == "ceviri_parca":
            self.partial_by_key[ev["anahtar"]] = ev.get("metin", "")
            if len(self.partial_by_key) > 50:
                self.partial_by_key.pop(next(iter(self.partial_by_key)))
        elif ev.get("tur") == "ceviri":
            self.partial_by_key.pop(ev.get("anahtar"), None)
        elif ev.get("tur") == "kalip":
            self.template_new += 1
            if ev.get("anahtar") in self.template_urgent:
                self.template_urgent.discard(ev.get("anahtar"))
                self.template_urgent_ready += 1
            return  # tek tek arayüze gönderilmez (toplu çeviride binlerce olur)
        elif ev.get("tur") == "veri_yazildi":
            self._template_notice()
        self.hub.publish(ev)
        if ev.get("tur") == "ceviri" and ev.get("kind") == "konusma":
            last = self.state.last_dialog()
            ses = self.settings.get("ses", {})
            if last and last.get("text") == ev.get("kaynak") and ses.get("acik") and ses.get("otomatik_oku"):
                threading.Thread(target=self._speak_event, args=(ev["metin"],), daemon=True).start()

    def _template_notice(self, now: float | None = None):
        """Yeni yetenek/eşya çevirileri oyun dosyasına yazılınca oyuncuya /reloadui hatırlatması.
        Bilgi kutusunda baktığı şeyin çevirisi hazırsa en sık 2 dakikada bir; toplu çeviride kuyruk bitince
        ya da 15 dakikada bir (en sık 10 dakikada bir)."""
        now = time.time() if now is None else now
        self.template_written += self.template_new
        self.template_new = 0
        n = self.template_written
        if not n:
            return
        gap = now - self.template_notice_at
        if self.template_urgent_ready and gap >= 120:
            text = "Baktığın eşya ve yeteneklerin Türkçesi hazır. Görmek için oyunda sohbete /reloadui yaz."
        elif gap >= 600 and (not self.translator.template_queue() or (n >= 100 and gap >= 900)):
            text = f"Yetenek ve eşya çevirileri hazır ({n} yeni). Oyunda görmek için sohbete /reloadui yaz."
        else:
            return
        self.template_written = 0
        self.template_urgent_ready = 0
        self.template_notice_at = now
        self.set_notice(text, 12)

    # ------------------------------------------------------------ sohbet
    def chat(self, text: str, action: str | None = None, origin: str = "pencere") -> str:
        question = persona.ACTIONS.get(action or "", "") or (text or "").strip()
        if not question:
            raise ValueError("boş soru")
        shown = ACTION_LABELS.get(action or "", "") or question
        chat_id = uuid.uuid4().hex[:10]
        self.chat_cancel.set()  # önceki yanıt sürüyorsa kes
        threading.Thread(target=self._chat_worker, args=(chat_id, question, shown, action, origin),
                         name="feride-sohbet", daemon=True).start()
        return chat_id

    def cancel_chat(self):
        self.chat_cancel.set()

    def _chat_worker(self, chat_id, question, shown, action, origin):
        with self.chat_lock:
            self.chat_cancel.clear()
            self.chat_busy = True
            profiles = [self.settings.profile("sohbet")]
            alt = self.settings.profile("ceviri")  # sohbet modeli kapalıysa çeviri modeli yanıtlar
            if (alt.get("base_url") or "").rstrip("/") != (profiles[0].get("base_url") or "").rstrip("/"):
                profiles.append(alt)
            entry = {"id": chat_id, "soru": shown, "kaynak": origin, "yanit": "", "zaman": time.time(), "bitti": False}
            self.chat_log.append(entry)
            self.chat_log[:] = self.chat_log[-40:]
            self.hub.publish({"tur": "sohbet_basla", "id": chat_id, "soru": shown, "kaynak": origin})
            self.translator.chat_active.set()
            try:
                ctx = persona.game_context(self.state, tr=self.cache.get, journal=self.journal,
                                           story=(action == "hikaye"), question=question,
                                           all_quests=(action == "gorevlerim"), kb=self.kb,
                                           zone_info=(action == "bolge"))
                messages = persona.build_messages(self.history, question, ctx, self.settings.get("persona.ek", ""))
                answer = []
                thinking = [False]

                def on_reasoning(_):
                    if not thinking[0]:
                        thinking[0] = True
                        self.hub.publish({"tur": "sohbet_dusunuyor", "id": chat_id})

                for i, prof in enumerate(profiles):
                    try:
                        # FerIDE'nin sunucusuysa istemci hiç üretilmez (LlmError): sıradaki modele geçilir
                        client = self.client_factory(prof, timeout=float(self.settings.get("llm.zaman_asimi", 900)))
                        self.translator.chat_base = client.base
                        tcur = self.translator.current
                        if tcur is not None and \
                                self.settings.profile("ceviri").get("base_url", "").rstrip("/") == client.base:
                            self.translator.cancel_current.set()
                        with self.locks.get(client.base):
                            for piece in client.stream_chat(messages,
                                                            temperature=float(self.settings.get("llm.sicaklik", 0.6)),
                                                            max_tokens=int(self.settings.get("llm.max_tokens", 700)),
                                                            cancel=self.chat_cancel, on_reasoning=on_reasoning):
                                answer.append(piece)
                                entry["yanit"] = "".join(answer)
                                self.hub.publish({"tur": "sohbet_parca", "id": chat_id, "metin": piece})
                        break
                    except LlmError as e:
                        if answer or i == len(profiles) - 1 or not (e.unavailable or "ulaşılamadı" in str(e)):
                            raise
                text = "".join(answer).strip()
                cancelled = self.chat_cancel.is_set()
                entry.update(yanit=text, bitti=True, kesildi=cancelled)
                if text:
                    self.history += [{"role": "user", "content": question}, {"role": "assistant", "content": text}]
                    self.history[:] = self.history[-16:]
                    self._append_log(entry)
                self.hub.publish({"tur": "sohbet_bitti", "id": chat_id, "metin": text, "kesildi": cancelled})
                if text and origin == "oyun" and not cancelled and self.settings.get("oyun.panoya", True):
                    if self.clipboard_fn(clipboard.for_game(text)):
                        self.hub.publish({"tur": "panoya_kopyalandi", "id": chat_id})
                ses = self.settings.get("ses", {})
                if text and ses.get("acik") and not cancelled and (
                        ses.get("otomatik_oku") or (origin == "oyun" and ses.get("oyundan_soru_oku", True))):
                    self._speak_event(text, chat_id)
            except LlmError as e:
                entry.update(hata=str(e), bitti=True)
                self.hub.publish({"tur": "sohbet_hata", "id": chat_id, "hata": str(e)})
            except Exception as e:  # noqa: BLE001
                log.exception("sohbet hatası")
                entry.update(hata=str(e), bitti=True)
                self.hub.publish({"tur": "sohbet_hata", "id": chat_id, "hata": f"Beklenmeyen hata: {e}"})
            finally:
                self.translator.chat_active.clear()
                self.translator.chat_base = ""
                self.chat_busy = False

    def _append_log(self, entry: dict):
        try:
            with open(self.data / "sohbet.jsonl", "a", encoding="utf-8") as f:
                f.write(json.dumps({k: entry.get(k) for k in ("zaman", "kaynak", "soru", "yanit")}, ensure_ascii=False) + "\n")
        except OSError:
            pass

    def clear_history(self):
        self.history.clear()
        self.chat_log.clear()

    # ------------------------------------------------------------ model seçimi (FerIDE modelleri)
    def _refresh_profile(self, target: str, server: dict):
        """Profilin portunda başka bir model açıldıysa profilin adı ve model alanı ona göre güncellenir
        (istekler doğru model adıyla gitsin, pencerede doğru ad görünsün)."""
        llm = self.settings.get("llm")
        profiles = llm["profiller"]
        idx = int(llm.get(f"{target}_profili", 0) or 0)
        if not 0 <= idx < len(profiles):
            return
        fresh = models.profile_for(server)
        p = profiles[idx]
        if p.get("model") != fresh["model"] or p.get("ad") != fresh["ad"]:
            p.update({"ad": fresh["ad"], "model": fresh["model"]})
            self.settings.update({"llm": {"profiller": profiles}})

    def _ensure_profile(self, server: dict) -> int:
        llm = self.settings.get("llm")
        profiles = llm["profiller"]
        base = server["base_url"].rstrip("/")
        for i, p in enumerate(profiles):
            if (p.get("base_url") or "").rstrip("/") == base:
                return i
        profiles.append(models.profile_for(server))
        self.settings.update({"llm": {"profiller": profiles}})
        return len(profiles) - 1

    def select_model(self, path: str | None = None, base_url: str | None = None, target: str = "sohbet") -> dict:
        """Sohbet (ya da çeviri) modelini seçer; model çalışmıyorsa FerIDE'nin llama-server'ıyla başlatır."""
        key = "ceviri_profili" if target == "ceviri" else "sohbet_profili"
        if base_url:
            if self.is_ide_server(base_url):
                raise ValueError(IDE_SERVER_MSG)
            prof_idx = None
            for i, p in enumerate(self.settings.get("llm.profiller") or []):
                if (p.get("base_url") or "").rstrip("/") == base_url.rstrip("/"):
                    prof_idx = i
            if prof_idx is None:
                srv = next((s for s in models.running_servers(0) if s["base_url"] == base_url.rstrip("/")), None)
                if not srv:
                    raise ValueError("Bu sunucu çalışmıyor.")
                prof_idx = self._ensure_profile(srv)
            self.settings.update({"llm": {key: prof_idx}})
            threading.Thread(target=self.check_health, daemon=True).start()
            return {"hazir": True, "profil": prof_idx}
        if not path:
            raise ValueError("model seçilmedi")
        if self.model_loading:
            raise ValueError("Başka bir model yükleniyor, lütfen bekleyin.")
        name = Path(path).stem
        self.model_loading = {"ad": name, "hedef": target, "basladi": time.time()}
        self.hub.publish({"tur": "model_yukleniyor", "ad": name})

        def work():
            try:
                srv = self.servers.start(path)
                idx = self._ensure_profile(srv)
                self.settings.update({"llm": {key: idx}})
                health = self.check_health()
                if target == "sohbet" and not (health.get("ceviri") or {}).get("ok"):
                    self.settings.update({"llm": {"ceviri_profili": idx}})  # çeviri sunucusu yoksa aynı model
                    self.check_health()
                self.hub.publish({"tur": "model_hazir", "ad": name, "profil": idx})
            except Exception as e:  # noqa: BLE001
                self.hub.publish({"tur": "model_hata", "ad": name, "hata": str(e)})
            finally:
                self.model_loading = None

        threading.Thread(target=work, name="feride-model", daemon=True).start()
        return {"hazir": False, "ad": name}

    def models_listing(self) -> dict:
        out = self.servers.listing()
        out["profiller"] = self.settings.get("llm.profiller")
        out["sohbet_profili"] = self.settings.get("llm.sohbet_profili")
        out["ceviri_profili"] = self.settings.get("llm.ceviri_profili")
        out["yukleniyor"] = self.model_loading
        return out

    # ------------------------------------------------------------ yerel ESO bilgi tabanı (UESP)
    def kb_status(self) -> dict:
        st = self.kb.stats()
        st["is"] = self.kb_job
        return st

    def kb_update(self) -> dict:
        """En güncel UESP dökümünü indirir (yoksa) ve bilgi tabanını yeniden kurar (arka planda)."""
        if self.kb_job:
            raise ValueError("Bilgi tabanı zaten güncelleniyor.")
        self.kb_job = {"durum": "başladı", "zaman": time.time()}

        def progress(msg: str):
            self.kb_job = {"durum": msg, "zaman": time.time()}
            self.hub.publish({"tur": "bilgi_ilerleme", "metin": msg})

        def work():
            try:
                base = self.data / "bilgi"
                dump = bilgi.download_dump(base / "indirilen", progress)
                for old in (base / "indirilen").glob("uespwiki-*-current.xml.bz2"):
                    if old != dump:
                        old.unlink()  # yalnızca bizim indirdiğimiz eski dökümler
                bilgi.build_from_dump(dump, base / "uesp.sqlite", progress)
                self.hub.publish({"tur": "bilgi_hazir", **self.kb.stats()})
            except Exception as e:  # noqa: BLE001
                self.hub.publish({"tur": "bilgi_hata", "hata": str(e)})
            finally:
                self.kb_job = None

        threading.Thread(target=work, name="feride-bilgi", daemon=True).start()
        return {"basladi": True}

    # ------------------------------------------------------------ çeviri ve ses
    def translate_now(self, text: str) -> dict:
        cached = self.cache.get(text)
        if cached:
            return {"hazir": True, "metin": cached}
        self.translator.request(text, "metin", prio=0, stream=True)
        from .hashing import lua_hash
        return {"hazir": False, "anahtar": lua_hash(text.strip())}

    def speak(self, text: str) -> Path:
        cfg = dict(self.settings.get("ses", {}))
        if self.speaker is None:
            self.speaker = tts.Speaker(self.data / "ses", cfg)
        self.speaker.cfg = cfg
        return self.speaker.say(text, float(cfg.get("hiz", 1.0)))

    def _speak_event(self, text: str, chat_id: str | None = None):
        try:
            path = self.speak(text)
            self.hub.publish({"tur": "ses", "url": f"/ses/{path.name}", "id": chat_id})
        except Exception as e:  # noqa: BLE001
            self.hub.publish({"tur": "ses_hata", "hata": str(e)})

    # ------------------------------------------------------------ durum
    def bridge_preview(self) -> bytes | None:
        if not self.bridge or not self.bridge.last_image:
            return None
        buf, w, h = self.bridge.last_image
        return png_bytes(buf, w, h)

    def status(self) -> dict:
        live = self.live_dir()
        with self.state.lock:
            st = copy.deepcopy(self.state.to_dict())  # çeviri alanları durumun kendisine yazılmasın
        tr = self.cache.get

        def tr_quest(q):
            q = dict(q)
            q["tr"] = {"name": tr(q.get("name", "")), "step": tr(q.get("step", "")), "bg": tr(q.get("bg", ""))}
            for s in q.get("steps") or []:
                for c in s.get("c") or []:
                    c["tr"] = tr(c.get("t", ""))
            return q

        st["gorevler"] = [tr_quest(q) for q in st["gorevler"]]
        for d in st["konusmalar"]:
            d["tr"] = tr(d.get("text", ""))
            for o in d.get("opts") or []:
                o["tr"] = tr(o.get("t", ""))
        fq = self.state.focused_quest()
        st["ipucu"] = self.cache.tip(fq.get("name", ""), fq.get("step", "")) if fq else None
        return {
            "oyun": st,
            "kopru": self.bridge.stats.as_dict() if self.bridge else {"durum": "kapalı", "canli": False},
            "model": self.health,
            "ceviri": {"kuyruk": self.translator.queue_size(), "calisiyor": self.translator.current is not None,
                       "toplu_bekliyor": self.translator.bulk_paused, "toplu_kalan": self.translator.bulk_left(),
                       "oyun_sonrasi": self.after_game_at is not None,
                       "hata": self.translator.last_error, "adet": self.cache.count(),
                       "veri_dosyasi": self.translator.veri_path,
                       "kalip": {"adet": self.cache.count_templates(), "kuyruk": self.translator.template_queue()}},
            "kayit": {"yol": self.watcher.last_path, "zaman": self.watcher.loaded_at, "hata": self.watcher.last_error},
            "eso": {"live": str(live) if live else "", "eklenti": install.installed_version(live) if live else None,
                    "eski_eklenti": bool(live and (live / "AddOns" / install.OLD_ADDON_NAME).is_dir())},
            "sohbet": {"mesgul": self.chat_busy, "gecmis": self.chat_log[-20:]},
            "ses": {"acik": self.settings.get("ses.acik", False), **tts.available(self.settings.get("ses", {}))},
            "bilgi": self.kb_status(),
            "oyun_acik": self.game_running,
            "baslangic": autostart.is_enabled(),
            "bildirim": self.notice if self.notice and time.time() < self.notice.get("bitis", 0) else None,
        }
