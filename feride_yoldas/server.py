"""Yerel arayüz sunucusu (yalnızca 127.0.0.1): sohbet penceresi + JSON API + olay akışı (SSE)."""
from __future__ import annotations

import json
import logging
import mimetypes
import queue
import secrets
import socket
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from . import __version__, install

log = logging.getLogger("feride.sunucu")
WEB = Path(__file__).with_name("web")

ALLOWED_SETTINGS = {"llm", "ceviri", "ses", "kopru", "persona", "eso", "katman", "oyun", "modeller"}


def load_token(path: Path) -> str:
    """Çalıştırmalar arasında aynı anahtar: uygulama yeniden başlayınca açık pencere bağlı kalır."""
    try:
        tok = path.read_text(encoding="utf-8").strip()
        if len(tok) >= 16:
            return tok
    except OSError:
        pass
    tok = secrets.token_urlsafe(18)
    try:
        path.write_text(tok, encoding="utf-8")
    except OSError:
        pass
    return tok


class FerideServer(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False

    def __init__(self, app, port: int, token: str | None = None):
        self.app = app
        self.token = token or secrets.token_urlsafe(18)
        super().__init__(("127.0.0.1", port), Handler)
        self.port = self.server_address[1]

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.port}/"


def pick_port(preferred: int) -> int:
    for port in (preferred, 0):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return s.getsockname()[1]
            except OSError:
                continue
    return 0


class Handler(BaseHTTPRequestHandler):
    server: FerideServer
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt, *args):  # sessiz
        log.debug("%s - %s", self.address_string(), fmt % args)

    # ------------------------------------------------------------ yardımcılar
    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").lower()
        return host in (f"127.0.0.1:{self.server.port}", f"localhost:{self.server.port}")

    def _token_ok(self, query) -> bool:
        tok = self.headers.get("X-Feride-Anahtar") or (query.get("anahtar") or [""])[0]
        return secrets.compare_digest(tok, self.server.token)

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8", extra: dict | None = None):
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in (extra or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _json(self, obj, code: int = 200):
        self._send(code, json.dumps(obj, ensure_ascii=False, default=str).encode("utf-8"))

    def _body(self) -> dict:
        n = int(self.headers.get("Content-Length") or 0)
        if n <= 0 or n > 2_000_000:
            return {}
        try:
            data = json.loads(self.rfile.read(n).decode("utf-8"))
            return data if isinstance(data, dict) else {}
        except ValueError:
            return {}

    # ------------------------------------------------------------ GET
    def do_GET(self):
        if not self._host_ok():
            return self._send(403, b'{"hata":"izin yok"}')
        url = urlparse(self.path)
        q = parse_qs(url.query)
        path = url.path
        if path in ("/", "/index.html"):
            html = (WEB / "index.html").read_text(encoding="utf-8")
            html = html.replace("__ANAHTAR__", self.server.token).replace("__SURUM__", __version__)
            return self._send(200, html.encode("utf-8"), "text/html; charset=utf-8",
                              {"Content-Security-Policy": "default-src 'self'; img-src 'self' data:; media-src 'self'; "
                                                          "style-src 'self'; script-src 'self'; connect-src 'self'"})
        if path in ("/app.js", "/style.css", "/feride.svg"):
            f = WEB / path.lstrip("/")
            ctype = mimetypes.guess_type(f.name)[0] or "application/octet-stream"
            if f.suffix == ".js":
                ctype = "text/javascript"
            return self._send(200, f.read_bytes(), ctype + ("; charset=utf-8" if "text" in ctype else ""))
        if path.startswith("/ses/"):
            name = Path(path).name
            f = self.server.app.data / "ses" / name
            if not name.startswith("ses-") or not f.is_file():
                return self._send(404, b'{"hata":"yok"}')
            return self._send(200, f.read_bytes(), "audio/wav")
        if not path.startswith("/api/"):
            return self._send(404, b'{"hata":"yok"}')
        if not self._token_ok(q):
            return self._send(403, b'{"hata":"anahtar"}')
        app = self.server.app
        if path == "/api/durum":
            return self._json(app.status())
        if path == "/api/ayarlar":
            return self._json(app.settings.snapshot())
        if path == "/api/olaylar":
            return self._sse()
        if path == "/api/kopru/onizleme.png":
            png = app.bridge_preview()
            if not png:
                return self._send(404, b'{"hata":"goruntu yok"}')
            return self._send(200, png, "image/png")
        if path == "/api/saglik":
            return self._json(app.check_health())
        if path == "/api/modeller":
            return self._json(app.models_listing())
        if path == "/api/bilgi":
            return self._json(app.kb_status())
        if path == "/api/bilgi/ara":
            return self._json(app.kb.search((q.get("q") or [""])[0], 5))
        return self._send(404, b'{"hata":"yok"}')

    def _sse(self):
        app = self.server.app
        sub = app.hub.subscribe()
        try:
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            self.wfile.write(b": merhaba\n\n")
            self.wfile.flush()
            while True:
                try:
                    ev = sub.get(timeout=15)
                    data = json.dumps(ev, ensure_ascii=False)
                    self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
                except queue.Empty:
                    self.wfile.write(b": canli\n\n")
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
            pass
        finally:
            app.hub.unsubscribe(sub)
            self.close_connection = True

    # ------------------------------------------------------------ POST
    def do_POST(self):
        if not self._host_ok():
            return self._send(403, b'{"hata":"izin yok"}')
        url = urlparse(self.path)
        if not self._token_ok(parse_qs(url.query)):
            return self._send(403, b'{"hata":"anahtar"}')
        app = self.server.app
        body = self._body()
        path = url.path
        try:
            if path == "/api/sohbet":
                cid = app.chat(body.get("metin", ""), body.get("eylem") or None, "pencere")
                return self._json({"id": cid})
            if path == "/api/durdur":
                app.cancel_chat()
                return self._json({"ok": True})
            if path == "/api/sohbet/temizle":
                app.clear_history()
                return self._json({"ok": True})
            if path == "/api/cevir":
                return self._json(app.translate_now(body.get("metin", "")))
            if path == "/api/ses/oku":
                p = app.speak(body.get("metin", ""))
                return self._json({"url": f"/ses/{p.name}"})
            if path == "/api/oyuna-yaz":
                written = app.translator.maybe_write_veri(force=True)
                if not written:
                    return self._json({"ok": False, "hata": "Eklenti klasörü bulunamadı (önce eklentiyi kurun)."}, 400)
                return self._json({"ok": True, "yol": written})
            if path == "/api/modeller/sec":
                return self._json(app.select_model(body.get("yol") or None, body.get("base_url") or None,
                                                   "ceviri" if body.get("hedef") == "ceviri" else "sohbet"))
            if path == "/api/bilgi/guncelle":
                return self._json(app.kb_update())
            if path == "/api/baslangic":
                from . import autostart
                from .config import ROOT
                if body.get("acik"):
                    autostart.enable(ROOT)
                else:
                    autostart.disable()
                return self._json({"acik": autostart.is_enabled()})
            if path == "/api/kisayollar":
                from . import shortcuts
                from .config import ROOT
                links = shortcuts.create_desktop(ROOT)
                return self._json({"ok": True, "kisayollar": [str(p) for p in links]})
            if path == "/api/kapat":
                threading.Timer(0.3, app.request_exit, args=("elle",)).start()  # önce yanıt gitsin
                return self._json({"ok": True})
            if path == "/api/oyunla":
                return self._json(app.reattach())
            if path == "/api/modeller/hazirla":
                threading.Thread(target=app.ensure_models, args=("elle",), daemon=True).start()
                return self._json({"ok": True})
            if path == "/api/modeller/durdur":
                app.servers.stop(int(body.get("pid") or 0))
                return self._json({"ok": True})
            if path == "/api/kopru":
                if body.get("acik"):
                    app.settings.update({"kopru": {"acik": True}})
                    app.start_bridge()
                else:
                    app.settings.update({"kopru": {"acik": False}})
                    app.stop_bridge()
                return self._json({"ok": True})
            if path == "/api/ayarlar":
                patch = {k: v for k, v in body.items() if k in ALLOWED_SETTINGS}
                app.settings.update(patch)
                if "kopru" in patch and app.bridge:
                    app.stop_bridge()
                    if app.settings.get("kopru.acik", True):
                        app.start_bridge()
                app._live_cache = (0.0, None)
                threading.Thread(target=app.check_health, daemon=True).start()
                return self._json(app.settings.snapshot())
            if path == "/api/kur":
                live = app.live_dir()
                if not live:
                    return self._json({"ok": False, "hata": "ESO klasörü bulunamadı."}, 400)
                if body.get("onay") is not True:
                    return self._json({"ok": False, "hata": "Onay gerekli."}, 400)
                target = install.install(live)
                app.translator.maybe_write_veri(force=True)
                return self._json({"ok": True, "yol": str(target), "oyun_acik": install.eso_running()})
        except ValueError as e:
            return self._json({"hata": str(e)}, 400)
        except Exception as e:  # noqa: BLE001
            log.exception("istek hatası")
            return self._json({"hata": str(e)}, 500)
        return self._send(404, b'{"hata":"yok"}')
