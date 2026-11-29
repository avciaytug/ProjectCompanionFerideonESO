"""Piksel köprüsü çözücüsü (eklentideki src/Codec.lua ile birebir aynı yerleşim).

Çerçeve = COLS x ROWS hücre, her hücre S x S fiziksel piksel, oyun penceresinin sol üst köşesinde.
İlk 16 hücre bulucu + kalibrasyon; ardından 14 baytlık başlık ve yük gelir.
"""
from __future__ import annotations

import json
import time
from dataclasses import dataclass, field

COLS = 96
ROWS = 12
CELLS = COLS * ROWS
SYNC_CELLS = 16
DATA_CELLS = CELLS - SYNC_CELLS
HEADER_LEN = 14
MAGIC = 70
VERSION = 1

_W, _K = (3, 3, 3), (0, 0, 0)
_MARK2, _MARK1 = (3, 0, 3), (0, 3, 3)
SYNC = [_W, _K, _W, _K, _W, _K, _MARK2, _K,
        (0, 0, 0), (1, 1, 1), (2, 2, 2), (3, 3, 3), (0, 0, 0), (1, 1, 1), (2, 2, 2), (3, 3, 3)]


def capacity(mode: int) -> int:
    bits_per_cell = 3 if mode == 1 else 6
    return DATA_CELLS * bits_per_cell // 8 - HEADER_LEN


def adler32(data: bytes) -> int:
    a, b = 1, 0
    for x in data:
        a = (a + x) % 65521
        b = (b + a) % 65521
    return (b << 16) | a


def sync_levels(k: int, mode: int) -> tuple[int, int, int]:
    if k == 6:
        return _MARK1 if mode == 1 else _MARK2
    return SYNC[k]


# ---------------------------------------------------------------- kodlama (testler ve teşhis için)

def build_frame_bytes(seq: int, mode: int, msg_id: int, idx: int, count: int, payload: bytes) -> bytes:
    head = bytes([MAGIC, VERSION, seq % 256, mode]) + (msg_id % 65536).to_bytes(2, "big") + \
        bytes([idx % 256, count % 256]) + len(payload).to_bytes(2, "big")
    return head + adler32(head + payload).to_bytes(4, "big") + payload


def bytes_to_codes(data: bytes, mode: int) -> list[int]:
    data = data + b"\0" * ((3 - len(data) % 3) % 3)
    codes: list[int] = []
    for i in range(0, len(data), 3):
        v = (data[i] << 16) | (data[i + 1] << 8) | data[i + 2]
        if mode == 1:
            codes.extend((v >> s) & 7 for s in range(21, -1, -3))
        else:
            codes.extend((v >> s) & 63 for s in (18, 12, 6, 0))
    return codes


def code_levels(code: int, mode: int) -> tuple[int, int, int]:
    if mode == 1:
        return ((code >> 2) & 1) * 3, ((code >> 1) & 1) * 3, (code & 1) * 3
    return (code >> 4) & 3, (code >> 2) & 3, code & 3


def frame_levels(frame: bytes, mode: int) -> list[tuple[int, int, int]]:
    """Bir çerçevenin tüm hücre seviyeleri (eklentinin Paint() çıktısıyla aynı)."""
    codes = bytes_to_codes(frame, mode)
    out = [sync_levels(k, mode) for k in range(SYNC_CELLS)]
    for k in range(SYNC_CELLS, CELLS):
        i = k - SYNC_CELLS
        out.append(code_levels(codes[i] if i < len(codes) else 0, mode))
    return out


def render_bgra(levels: list[tuple[int, int, int]], cell: int) -> tuple[bytes, int, int]:
    """Hücre seviyelerinden BGRA görüntü üretir (GDI yakalamasıyla aynı biçim)."""
    w, h = COLS * cell, ROWS * cell
    buf = bytearray(w * h * 4)
    for k, (r, g, b) in enumerate(levels):
        col, row = k % COLS, k // COLS
        px = bytes((round(b * 85), round(g * 85), round(r * 85), 255))
        for y in range(row * cell, row * cell + cell):
            start = (y * w + col * cell) * 4
            buf[start:start + cell * 4] = px * cell
    return bytes(buf), w, h


# ---------------------------------------------------------------- çözme

@dataclass
class Frame:
    seq: int
    mode: int
    msg_id: int
    idx: int
    count: int
    payload: bytes


class DecodeError(Exception):
    pass


def _pixel(buf: bytes, stride: int, x: int, y: int) -> tuple[int, int, int]:
    o = y * stride + x * 4
    return buf[o + 2], buf[o + 1], buf[o]


def sample_cells(buf: bytes, width: int, height: int, cell: int, count: int = CELLS) -> list[tuple[int, int, int]]:
    """Her hücrenin ortasındaki 2x2 pikselin ortalaması (kenar yuvarlamalarına dayanıklı)."""
    stride = width * 4
    out = []
    lo = max(0, (cell - 1) // 2)
    hi = min(cell - 1, cell // 2)
    for k in range(count):
        col, row = k % COLS, k // COLS
        x0, y0 = col * cell + lo, row * cell + lo
        x1, y1 = col * cell + hi, row * cell + hi
        if x1 >= width or y1 >= height:
            raise DecodeError("görüntü çerçeveden küçük")
        p = [_pixel(buf, stride, x, y) for x in {x0, x1} for y in {y0, y1}]
        n = len(p)
        out.append((sum(c[0] for c in p) // n, sum(c[1] for c in p) // n, sum(c[2] for c in p) // n))
    return out


def detect_cell(buf: bytes, width: int, height: int, candidates=range(2, 11)) -> int | None:
    """Bulucu deseninden hücre boyunu bulur (beyaz/siyah sırası + kip işareti)."""
    for cell in candidates:
        if COLS * cell > width or ROWS * cell > height:
            continue
        try:
            c = sample_cells(buf, width, height, cell, count=8)
        except DecodeError:
            continue
        bright = [sum(c[i]) / 3 for i in (0, 2, 4)]
        dark = [sum(c[i]) / 3 for i in (1, 3, 5, 7)]
        if min(bright) - max(dark) < 80:
            continue
        r, g, b = c[6]
        hi_, lo_ = min(bright), max(dark)
        mid = (hi_ + lo_) / 2
        mark = (r > mid, g > mid, b > mid)
        if mark in ((True, False, True), (False, True, True)):
            # bir sonraki hücre boyu da eşleşiyorsa (ör. 4 ile 8), daha küçük olanı doğrula
            return cell
    return None


HDR_HINT = "renk seviyeleri ayırt edilemiyor (HDR/parlaklık) — oyunda /feride kip 1 yazın"


def _thresholds(cells, mode):
    """Kalibrasyon hücrelerinden kanal başına eşikler.

    Kip 1 yalnızca siyah ile beyazı ayırır: HDR/parlaklık eğrisi ara grileri kırpsa bile çalışır
    (canlı oyunda HDR açıkken gri 85 -> 223, 170 ve 255 -> 255 ölçüldü).
    """
    th = []
    for ch in range(3):
        lv = [(cells[8 + i][ch] + cells[12 + i][ch]) / 2 for i in range(4)]
        if lv[3] - lv[0] < 60:
            raise DecodeError("kalibrasyon: siyah ile beyaz ayırt edilemiyor")
        if mode == 1:
            th.append(((lv[0] + lv[3]) / 2,))
        else:
            if not (lv[0] < lv[1] < lv[2] < lv[3]) or min(lv[1] - lv[0], lv[2] - lv[1], lv[3] - lv[2]) < 12:
                raise DecodeError(HDR_HINT)
            th.append(((lv[0] + lv[1]) / 2, (lv[1] + lv[2]) / 2, (lv[2] + lv[3]) / 2))
    return th


def _quant(v, t):
    if len(t) == 1:
        return 1 if v > t[0] else 0
    if v < t[0]:
        return 0
    if v < t[1]:
        return 1
    if v < t[2]:
        return 2
    return 3


def decode_cells(cells: list[tuple[int, int, int]]) -> Frame:
    bright = [sum(cells[i]) / 3 for i in (0, 2, 4)]
    dark = [sum(cells[i]) / 3 for i in (1, 3, 5, 7)]
    if min(bright) - max(dark) < 80:
        raise DecodeError("bulucu deseni yok")
    mid = (min(bright) + max(dark)) / 2
    r, g, b = cells[6]
    mark = (r > mid, g > mid, b > mid)
    if mark == (True, False, True):
        mode = 2
    elif mark == (False, True, True):
        mode = 1
    else:
        raise DecodeError("kip işareti okunamadı")
    th = _thresholds(cells, mode)
    data = bytearray()
    acc = 0
    nbits = 0
    for k in range(SYNC_CELLS, CELLS):
        cr, cg, cb = cells[k]
        qr, qg, qb = _quant(cr, th[0]), _quant(cg, th[1]), _quant(cb, th[2])
        if mode == 1:
            acc = (acc << 3) | (qr << 2) | (qg << 1) | qb
            nbits += 3
        else:
            acc = (acc << 6) | (qr << 4) | (qg << 2) | qb
            nbits += 6
        while nbits >= 8:
            nbits -= 8
            data.append((acc >> nbits) & 0xFF)
        acc &= (1 << nbits) - 1 if nbits else 0
    if len(data) < HEADER_LEN:
        raise DecodeError("kısa çerçeve")
    if data[0] != MAGIC or data[1] != VERSION:
        raise DecodeError("başlık imzası yanlış")
    if data[3] != mode:
        raise DecodeError("kip uyuşmuyor")
    length = int.from_bytes(data[8:10], "big")
    if length > capacity(mode):
        raise DecodeError("yük uzunluğu geçersiz")
    payload = bytes(data[HEADER_LEN:HEADER_LEN + length])
    want = int.from_bytes(data[10:14], "big")
    if adler32(bytes(data[:10]) + payload) != want:
        raise DecodeError("sağlama toplamı tutmuyor")
    count = data[7]
    idx = data[6]
    if count == 0 or idx >= count:
        raise DecodeError("parça numarası geçersiz")
    return Frame(seq=data[2], mode=mode, msg_id=int.from_bytes(data[4:6], "big"), idx=idx, count=count, payload=payload)


def decode_image(buf: bytes, width: int, height: int, cell: int) -> Frame:
    return decode_cells(sample_cells(buf, width, height, cell))


# ---------------------------------------------------------------- birleştirme

@dataclass
class _Partial:
    count: int
    parts: dict = field(default_factory=dict)
    started: float = field(default_factory=time.monotonic)


class Reassembler:
    """Parçaları mesaj numarasına göre birleştirir; tekrar eden çerçeveleri yok sayar."""

    def __init__(self, timeout: float = 60.0):
        self.timeout = timeout
        self.partial: dict[int, _Partial] = {}
        self.done: dict[int, float] = {}
        self.last_key = None
        self.frames_ok = 0
        self.messages = 0
        self.bad_json = 0

    def add(self, frame: Frame, now: float | None = None) -> list[dict]:
        now = time.monotonic() if now is None else now
        key = (frame.seq, frame.msg_id, frame.idx)
        if key == self.last_key:
            return []
        self.last_key = key
        self.frames_ok += 1
        out: list[dict] = []
        for mid in [m for m, p in self.partial.items() if now - p.started > self.timeout]:
            del self.partial[mid]
        for mid in [m for m, t in self.done.items() if now - t > 5.0]:
            del self.done[mid]
        # Az önce tamamlanan bir mesajın geç gelen kopyası: yok say.
        if frame.msg_id in self.done:
            return []
        p = self.partial.get(frame.msg_id)
        if p is None or p.count != frame.count:
            p = _Partial(count=frame.count, started=now)
            self.partial[frame.msg_id] = p
        p.parts[frame.idx] = frame.payload
        if len(p.parts) == p.count:
            del self.partial[frame.msg_id]
            self.done[frame.msg_id] = now
            raw = b"".join(p.parts[i] for i in range(p.count))
            try:
                msg = json.loads(raw.decode("utf-8", errors="replace"), strict=False)
            except ValueError:
                self.bad_json += 1
                return out
            if isinstance(msg, dict):
                self.messages += 1
                out.append(msg)
        return out
