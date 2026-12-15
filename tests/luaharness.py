"""Eklentiyi gerçek Lua 5.1 (lupa) içinde, ESO API taklidiyle çalıştıran test düzeneği."""
from __future__ import annotations

import json
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADDON = ROOT / "addon" / "FerideYoldas"
FIXTURES = ROOT / "tests" / "fixtures"

try:
    from lupa import lua51  # type: ignore
except ImportError:  # pragma: no cover - lupa yoksa Lua testleri atlanır
    lua51 = None

import sys

sys.path.insert(0, str(ROOT))
from feride_yoldas import codec  # noqa: E402

_DUMP = r"""
function MOCK.DumpStrip()
    local cells = FerideYoldas.Bridge.cells
    local out = {}
    local k = 0
    while cells[k] ~= nil do
        local c = cells[k].color
        out[#out + 1] = string.format("%02x%02x%02x", math.floor(c[1] * 255 + 0.5), math.floor(c[2] * 255 + 0.5), math.floor(c[3] * 255 + 0.5))
        k = k + 1
    end
    return table.concat(out)
end
function MOCK.StripGeometry()
    local cells = FerideYoldas.Bridge.cells
    local out = {}
    local k = 0
    while cells[k] ~= nil do
        local a = cells[k].anchors[1]
        out[#out + 1] = string.format("%.6f,%.6f,%.6f,%.6f", a.x, a.y, cells[k].w, cells[k].h)
        k = k + 1
    end
    return table.concat(out, ";")
end
"""


def load_fixture() -> dict:
    return json.loads((FIXTURES / "oyun_verisi.json").read_text(encoding="utf-8"))


def manifest_files() -> list[str]:
    files = []
    for line in (ADDON / "FerideYoldas.txt").read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            files.append(line)
    return files


class AddonHarness:
    def __init__(self, fixture: dict | None = None, ui_scale: float = 1.0, strict: bool = True,
                 extra_lua: str | None = None, saved_variables: dict | None = None, skip_files: tuple = ()):
        if lua51 is None:
            raise RuntimeError("lupa yok")
        self.lua = lua51.LuaRuntime(unpack_returned_tuples=True)
        self.lua.execute((ROOT / "tests" / "lua" / "esomock.lua").read_text(encoding="utf-8"))
        self.G = self.lua.globals()
        self.mock = self.G.MOCK
        self.mock.uiScale = ui_scale
        self.fixture = fixture or load_fixture()
        self.apply_fixture(self.fixture)
        self.lua.execute(_DUMP)
        if saved_variables is not None:
            self.G.FerideYoldasSV = self.to_lua(saved_variables)
        if strict:
            self.mock.Strict()
        for name in manifest_files():
            if name in skip_files:
                continue
            path = ADDON / name
            if name.lower().endswith(".lua"):
                src = path.read_text(encoding="utf-8")
                if name == "FerideYoldas_Veri.lua" and extra_lua is not None:
                    src = extra_lua
                self.lua.execute(src)
        self.reassembler = codec.Reassembler()
        self.messages: list[dict] = []
        self.decode_failures = 0
        self.frames_seen = 0

    # ------------------------------------------------------------ yardımcılar
    def to_lua(self, obj):
        if isinstance(obj, dict):
            t = self.lua.table()
            for k, v in obj.items():
                key = int(k) if isinstance(k, str) and k.isdigit() else k
                t[key] = self.to_lua(v)
            return t
        if isinstance(obj, (list, tuple)):
            t = self.lua.table()
            for i, v in enumerate(obj, 1):
                t[i] = self.to_lua(v)
            return t
        return obj

    def to_py(self, obj):
        if obj is None or isinstance(obj, (bool, int, float, str)):
            return obj
        try:
            keys = list(obj.keys())
        except AttributeError:
            return obj
        d = {k: self.to_py(obj[k]) for k in keys}
        if d and all(isinstance(k, int) for k in d) and sorted(d) == list(range(1, len(d) + 1)):
            return [d[i] for i in range(1, len(d) + 1)]
        return d

    def apply_fixture(self, fx: dict):
        m = self.mock
        m.player = self.to_lua(fx["player"])
        m.zone = self.to_lua(fx["zone"])
        quests = self.lua.table()
        for k, q in fx["quests"].items():
            q = dict(q)
            steps = []
            for st in q.get("steps", []):
                st = dict(st)
                st["conds"] = st.get("conds", [])
                steps.append(st)
            q["steps"] = steps
            quests[int(k)] = self.to_lua(q)
        m.quests = quests

    def fire(self, event: str, *args):
        return self.mock.Fire(event, *args)

    def advance(self, ms: int, step: int = 10):
        self.mock.Advance(ms, step)

    def slash(self, text: str):
        self.G.SLASH_COMMANDS["/feride"](text)

    @property
    def FY(self):
        return self.G.FerideYoldas

    def printed(self) -> list[str]:
        return list(self.to_py(self.mock.printed) or [])

    # ------------------------------------------------------------ şerit -> görüntü -> çözücü
    def strip_image(self, distort=None, margin: int = 24):
        """Şeridi eklentinin yerleşimi ve UI ölçeğiyle piksele çevirir (ESO'nun piksel yuvarlaması gibi)."""
        scale = float(self.mock.uiScale)
        colors = bytes.fromhex(self.mock.DumpStrip())
        geo = [tuple(float(v) for v in g.split(",")) for g in self.mock.StripGeometry().split(";")]
        right = max(round((x + w) * scale) for x, _, w, _ in geo)
        bottom = max(round((y + h) * scale) for _, y, _, h in geo)
        width, height = right + margin, bottom + margin
        buf = bytearray([37, 61, 23, 255] * (width * height))  # "oyun sahnesi" rengi
        for k, (x, y, w, h) in enumerate(geo):
            r, g, b = colors[k * 3], colors[k * 3 + 1], colors[k * 3 + 2]
            if distort:
                r, g, b = distort(r, g, b, k)
            x0, x1 = round(x * scale), round((x + w) * scale)
            y0, y1 = round(y * scale), round((y + h) * scale)
            px = bytes((b, g, r, 255))
            for yy in range(y0, y1):
                start = (yy * width + x0) * 4
                buf[start:start + (x1 - x0) * 4] = px * (x1 - x0)
        return bytes(buf), width, height

    def strip_visible(self) -> bool:
        tlw = self.FY.Bridge.tlw
        return tlw is not None and not tlw.hidden

    def capture(self, distort=None, cell: int | None = None) -> list[dict]:
        if not self.strip_visible():  # boşta gizli şerit: çerçeve yok, hata da değil
            self.hidden_captures = getattr(self, "hidden_captures", 0) + 1
            return []
        buf, w, h = self.strip_image(distort)
        cell = cell or codec.detect_cell(buf, w, h)
        if cell is None:
            self.decode_failures += 1
            return []
        try:
            frame = codec.decode_image(buf, w, h, cell)
        except codec.DecodeError:
            self.decode_failures += 1
            return []
        self.frames_seen += 1
        msgs = self.reassembler.add(frame)
        self.messages.extend(msgs)
        return msgs

    def run_bridge(self, ms: int, distort=None) -> list[dict]:
        """Zamanı çerçeve süresi adımlarıyla ilerletir, her adımda ekranı 'yakalar'."""
        hold = int(self.FY.Bridge.HoldMs())
        got = []
        for _ in range(max(1, ms // hold)):
            self.advance(hold)
            got.extend(self.capture(distort))
        return got

    def bindings_handlers(self) -> list[str]:
        root = ET.parse(ADDON / "Bindings.xml").getroot()
        names = []
        for down in root.iter("Down"):
            text = (down.text or "").strip()
            names.append(text.split("(")[0])
        return names
