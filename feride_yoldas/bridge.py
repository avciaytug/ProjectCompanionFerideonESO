"""Köprü okuyucusu: ekrandan şerit yakalar, çerçeveleri çözer, mesajları iletir."""
from __future__ import annotations

import logging
import threading
import time
import zlib
from typing import Callable

from . import capture, codec

log = logging.getLogger("feride.kopru")

MAX_CELL = 10
REGION_W = codec.COLS * MAX_CELL
REGION_H = codec.ROWS * MAX_CELL


class BridgeStats:
    def __init__(self):
        self.durum = "başlamadı"
        self.yontem = ""
        self.hucre = 0
        self.cerceve = 0
        self.hata = 0
        self.bos = 0
        self.mesaj = 0
        self.son_cerceve = 0.0
        self.yakalama_ms = 0.0
        self.hz = 0.0
        self.son_hata = ""
        self.pencere = False

    def as_dict(self) -> dict:
        age = time.time() - self.son_cerceve if self.son_cerceve else None
        return {
            "durum": self.durum, "yontem": self.yontem, "hucre": self.hucre, "cerceve": self.cerceve,
            "hata": self.hata, "bos": self.bos, "mesaj": self.mesaj, "son_cerceve_sn": None if age is None else round(age, 1),
            "yakalama_ms": round(self.yakalama_ms, 1), "hz": round(self.hz, 1), "son_hata": self.son_hata,
            # şerit boşta gizlenir; eklenti 10 sn'de bir yoklama gönderir
            "pencere": self.pencere, "canli": age is not None and age < 30,
        }


class BridgeReader(threading.Thread):
    """source: (None ya da test için) -> (bgra, w, h, yöntem) döndüren çağrılabilir."""

    def __init__(self, on_message: Callable[[dict], None], hz: float = 12.0, method: str = "otomatik",
                 source: Callable[[], tuple | None] | None = None):
        super().__init__(name="feride-kopru", daemon=True)
        self.on_message = on_message
        self.hz = max(1.0, min(60.0, float(hz)))
        self.method = method
        self.source = source
        self.stop_event = threading.Event()
        self.stats = BridgeStats()
        self.reassembler = codec.Reassembler()
        self.cell: int | None = None
        self.last_crc = None
        self.last_image: tuple[bytes, int, int] | None = None
        self.fail_streak = 0
        self.grabber = capture.Grabber() if capture.IS_WINDOWS and source is None else None
        self._hwnd = None
        self._hwnd_checked = 0.0

    def stop(self):
        self.stop_event.set()

    # ------------------------------------------------------------ yakalama
    def _grab(self):
        if self.source is not None:
            return self.source()
        if not capture.IS_WINDOWS:
            self.stats.durum = "yalnızca Windows'ta çalışır"
            return None
        now = time.monotonic()
        if not self._hwnd or now - self._hwnd_checked > 2.0 or not capture.user32.IsWindow(self._hwnd):
            self._hwnd = capture.find_eso_window()
            self._hwnd_checked = now
        hwnd = self._hwnd
        self.stats.pencere = bool(hwnd)
        if not hwnd:
            self.stats.durum = "oyun penceresi bulunamadı"
            return None
        if capture.is_minimized(hwnd):
            self.stats.durum = "oyun simge durumunda"
            return None
        rect = capture.client_rect(hwnd)
        if not rect:
            self.stats.durum = "pencere boyutu okunamadı"
            return None
        x, y, cw, ch = rect
        w, h = min(REGION_W, cw), min(REGION_H, ch)
        if w < codec.COLS * 2 or h < codec.ROWS * 2:
            self.stats.durum = "oyun penceresi çok küçük"
            return None
        method = self.method
        if method == "otomatik":
            method = "ekran" if capture.region_unobstructed(hwnd, x, y, w, h) else "pencere"
        if method == "ekran":
            buf = self.grabber.grab_screen(x, y, w, h)
        else:
            buf = self.grabber.grab_window(hwnd, w, h)
        self.stats.yakalama_ms = self.grabber.last_ms
        return buf, w, h, method

    # ------------------------------------------------------------ çözme
    def process(self, buf: bytes, w: int, h: int, method: str = "") -> list[dict]:
        """Tek bir yakalanmış görüntüyü işler (testlerde doğrudan çağrılır)."""
        self.stats.yontem = method
        self.last_image = (buf, w, h)
        # Yalnızca şerit bölgesinin sağlaması: çevredeki oyun sahnesi değişse de aynı çerçeve tekrar çözülmez.
        if self.cell and codec.COLS * self.cell <= w and codec.ROWS * self.cell <= h:
            sw = codec.COLS * self.cell * 4
            crc = 0
            for y in range(codec.ROWS * self.cell):
                crc = zlib.crc32(buf[y * w * 4:y * w * 4 + sw], crc)
        else:
            crc = zlib.crc32(buf)
        if crc == self.last_crc:
            return []
        self.last_crc = crc
        frame = None
        if self.cell:
            try:
                frame = codec.decode_image(buf, w, h, self.cell)
            except codec.DecodeError as e:
                self.stats.son_hata = str(e)
        strip_seen = True
        if frame is None:
            cell = codec.detect_cell(buf, w, h)
            if cell:
                self.cell = cell
                try:
                    frame = codec.decode_image(buf, w, h, cell)
                except codec.DecodeError as e:
                    self.stats.son_hata = str(e)
            else:
                strip_seen = False
        self.stats.hucre = self.cell or 0
        if frame is None:
            # şerit hiç yoksa (eklenti boşta gizliyor) hata sayılmaz; şerit var ama çözülemiyorsa hatadır
            if strip_seen:
                self.stats.hata += 1
            else:
                self.stats.bos += 1
            self.fail_streak += 1
            if self.fail_streak > 6:
                if self.stats.son_hata == codec.HDR_HINT:
                    self.stats.durum = codec.HDR_HINT
                elif self.stats.son_cerceve and time.time() - self.stats.son_cerceve < 30:
                    self.stats.durum = "bağlı (şerit boşta gizli)"
                else:
                    self.stats.durum = "şerit görünmüyor (eklenti açık mı? sol üst köşe açık mı?)"
            return []
        self.fail_streak = 0
        self.stats.cerceve += 1
        self.stats.son_cerceve = time.time()
        self.stats.durum = "bağlı"
        msgs = self.reassembler.add(frame)
        self.stats.mesaj += len(msgs)
        for m in msgs:
            try:
                self.on_message(m)
            except Exception:  # noqa: BLE001 - bir mesaj hatası okuyucuyu durdurmasın
                log.exception("mesaj işlenemedi: %s", m.get("t"))
        return msgs

    def run(self):
        period = 1.0 / self.hz
        last = time.monotonic()
        while not self.stop_event.is_set():
            t0 = time.monotonic()
            try:
                got = self._grab()
                if got:
                    self.process(*got)
            except Exception as e:  # noqa: BLE001
                self.stats.hata += 1
                self.stats.son_hata = str(e)
                log.debug("yakalama hatası: %s", e)
            dt = time.monotonic() - t0
            now = time.monotonic()
            self.stats.hz = 0.8 * self.stats.hz + 0.2 * (1.0 / max(1e-3, now - last))
            last = now
            self.stop_event.wait(max(0.005, period - dt))
        if self.grabber:
            self.grabber.close()


def png_bytes(buf: bytes, w: int, h: int, scale: int = 1) -> bytes:
    """BGRA -> PNG (teşhis önizlemesi için; yalnızca standart kütüphane)."""
    import struct

    rows = []
    for y in range(h):
        row = bytearray(b"\x00")
        line = buf[y * w * 4:(y + 1) * w * 4]
        rgb = bytearray(w * 3)
        rgb[0::3] = line[2::4]
        rgb[1::3] = line[1::4]
        rgb[2::3] = line[0::4]
        if scale > 1:
            rgb = bytearray(b"".join(bytes(rgb[i:i + 3]) * scale for i in range(0, len(rgb), 3)))
        row += rgb
        for _ in range(scale):
            rows.append(bytes(row))
    raw = b"".join(rows)

    def chunk(tag, data):
        c = tag + data
        return struct.pack(">I", len(data)) + c + struct.pack(">I", zlib.crc32(c) & 0xFFFFFFFF)

    ihdr = struct.pack(">IIBBBBB", w * scale, h * scale, 8, 2, 0, 0, 0)
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", ihdr) + chunk(b"IDAT", zlib.compress(raw, 6)) + chunk(b"IEND", b"")
