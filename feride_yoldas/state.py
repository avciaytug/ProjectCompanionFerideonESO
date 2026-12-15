"""Oyun durumu: köprüden ve SavedVariables'tan gelen bilgilerin tek yeri."""
from __future__ import annotations

import re
import threading
import time
from collections import deque

_COLOR = re.compile(r"\|c[0-9a-fA-F]{6}|\|r|\|t[^|]*\|t")


def clean_text(s) -> str:
    """ESO renk/ikon kodlarını (|cRRGGBB ... |r, |t...|t) ve fazla boşlukları temizler."""
    if not isinstance(s, str):
        return "" if s is None else str(s)
    return _COLOR.sub("", s).strip()


def _as_list(v):
    if isinstance(v, list):
        return v
    if isinstance(v, dict):
        return [v[k] for k in sorted(v, key=lambda x: (not isinstance(x, int), x))]
    return []


TEMPLATE_KINDS = ("yetenek", "esya")


def template_request(msg: dict) -> dict:
    """Köprüden gelen {t="tr"} mesajındaki yetenek/eşya kalıpları (eklenti FY.Template ile hazırlar)."""
    out = {k: [x for x in _as_list(msg.get(k)) if isinstance(x, str) and x.strip()] for k in TEMPLATE_KINDS}
    out["acil"] = bool(msg.get("h"))
    return out


def pending_templates(root: dict) -> dict | None:
    """SavedVariables'taki FerideYoldasSV.cevrilecek: Türkçesi beklenen kalıplar (anahtar -> {k, t})."""
    pend = root.get("cevrilecek") if isinstance(root, dict) else None
    if not isinstance(pend, dict) or not pend:
        return None
    out: dict = {k: [] for k in TEMPLATE_KINDS}
    for e in pend.values():
        if isinstance(e, dict) and e.get("k") in out and isinstance(e.get("t"), str) and e["t"].strip():
            out[e["k"]].append(e["t"])
    if not any(out.values()):
        return None
    out["acil"] = False
    out["kayit"] = True
    return out


class GameState:
    def __init__(self, journal=None):
        self.lock = threading.RLock()
        self.journal = journal
        self.version = 0
        self.hello: dict = {}
        self.player: dict = {}
        self.zone: dict = {}
        self.quests: dict[int, dict] = {}
        self.focus = 0
        self.dialogs: deque = deque(maxlen=60)
        self.dialog_open = False
        self.dialog_opened_at = 0.0
        self.panel: dict = {}
        self.books: deque = deque(maxlen=10)
        self.npc: deque = deque(maxlen=40)
        self.events: deque = deque(maxlen=120)
        self.asks_seen: set = set()
        self.char_id = ""
        self.source = ""
        self.last_bridge = 0.0
        self.sv_loaded = 0.0
        self.last_test: dict | None = None

    # ------------------------------------------------------------ yardımcılar
    def _bump(self):
        self.version += 1

    def _switch_char(self, char_id: str):
        if char_id and char_id != self.char_id:
            if self.char_id:
                self.quests.clear()
                self.dialogs.clear()
                self.books.clear()
                self.npc.clear()
                self.events.clear()
                self.focus = 0
            self.char_id = char_id

    @staticmethod
    def _dialog_key(d: dict):
        # Eklenti her konuşmaya sıra no (n) ve zaman verir; tekrar yayınlar aynı (n, zaman) ile gelir.
        # Aynı NPC aynı sözü yeni bir konuşmada söylerse yeni (n, zaman) olur, yeni konuşma sayılır.
        if d.get("n") is not None and d.get("zaman") is not None:
            return ("n", d.get("n"), d.get("zaman"), d.get("text"))
        return (d.get("kind"), d.get("npc"), d.get("text"))

    def _add_dialog(self, d: dict) -> bool:
        d = dict(d)
        d.pop("r", None)
        d["text"] = clean_text(d.get("text"))
        d["npc"] = clean_text(d.get("npc"))
        d["opts"] = [dict(o, t=clean_text(o.get("t"))) for o in _as_list(d.get("opts")) if isinstance(o, dict)]
        key = self._dialog_key(d)
        for old in list(self.dialogs)[-30:]:
            if self._dialog_key(old) == key:
                return False
        d.setdefault("zaman", int(time.time()))
        self.dialogs.append(d)
        if self.journal:
            self.journal.add_dialog(self.char_id, d)
        return True

    def _add_unique(self, store: deque, item: dict, keys: tuple, journal_fn=None) -> bool:
        k = tuple(item.get(x) for x in keys)
        for old in list(store)[-20:]:
            if tuple(old.get(x) for x in keys) == k:
                return False
        store.append(item)
        if journal_fn:
            journal_fn(self.char_id, item)
        return True

    # ------------------------------------------------------------ köprü mesajları
    def apply(self, msg: dict, source: str = "köprü") -> list[tuple]:
        """Mesajı uygular; olan değişiklikleri (tür, veri) listesi olarak döndürür."""
        t = msg.get("t")
        changes: list[tuple] = []
        with self.lock:
            if source == "köprü":
                self.last_bridge = time.time()
            self.source = source
            if t == "hello":
                self._switch_char(str(msg.get("char") or ""))
                self.hello = msg
                changes.append(("hello", msg))
            elif t == "player":
                self.player = msg
                changes.append(("player", msg))
            elif t == "zone":
                if (self.zone.get("zone"), self.zone.get("sub")) != (msg.get("zone"), msg.get("sub")):
                    changes.append(("zone", msg))
                self.zone = msg
            elif t == "quests":
                ids = {int(q["i"]) for q in _as_list(msg.get("list")) if isinstance(q, dict) and "i" in q}
                for i in list(self.quests):
                    if i not in ids:
                        del self.quests[i]
                self.focus = int(msg.get("focus") or 0)
                for q in self.quests.values():
                    q["focus"] = q.get("i") == self.focus
                changes.append(("quests", msg))
            elif t == "quest":
                i = int(msg.get("i") or 0)
                old = self.quests.get(i)
                self.quests[i] = msg
                if msg.get("focus"):
                    self.focus = i
                    for q in self.quests.values():
                        q["focus"] = q.get("i") == i
                if old is None or old.get("step") != msg.get("step") or old.get("steps") != msg.get("steps"):
                    changes.append(("quest", msg))
            elif t == "dialog":
                # Yalnızca YENİ konuşma "açık" sayılır; tekrar yayınlar (r=true ya da aynı n/zaman) altyazıyı
                # yeniden açmaz (NPC'den uzaklaşınca eski konuşmanın tekrar belirmesi hatası).
                if self._add_dialog(msg):
                    if not msg.get("r"):
                        self.dialog_open = True
                        self.dialog_opened_at = time.time()
                    changes.append(("dialog", self.dialogs[-1]))
            elif t == "dialog_end":
                self.dialog_open = False
                changes.append(("dialog_end", msg))
            elif t == "panel":
                self.panel = dict(msg, alindi=time.time())
                changes.append(("panel", msg))
            elif t == "book":
                b = dict(msg, title=clean_text(msg.get("title")), body=clean_text(msg.get("body")))
                if self._add_unique(self.books, b, ("title", "id"), self.journal and self.journal.add_book):
                    changes.append(("book", b))
            elif t == "npc":
                line = dict(msg, text=clean_text(msg.get("text")), **{"from": clean_text(msg.get("from"))})
                if self._add_unique(self.npc, line, ("ch", "from", "text")):
                    changes.append(("npc", line))
            elif t == "event":
                if self._add_unique(self.events, msg, ("e", "name", "zaman", "i"),
                                    self.journal and self.journal.add_event):
                    changes.append(("event", msg))
            elif t == "ask":
                key = (msg.get("n"), msg.get("zaman"), msg.get("text"))
                if key not in self.asks_seen:
                    self.asks_seen.add(key)
                    changes.append(("ask", msg))
            elif t == "test":
                self.last_test = dict(msg, alindi=time.time())
                changes.append(("test", msg))
            elif t == "tr":
                req = template_request(msg)
                if any(req[k] for k in TEMPLATE_KINDS):
                    changes.append(("tr", req))
                return changes  # oyun durumu değişmedi
            if changes or t in ("hb",):
                self._bump()
        return changes

    # ------------------------------------------------------------ SavedVariables
    def apply_savedvars(self, root: dict) -> list[tuple]:
        changes: list[tuple] = []
        req = pending_templates(root)
        if req:
            changes.append(("tr", req))
        chars = root.get("karakterler") if isinstance(root, dict) else None
        if not isinstance(chars, dict) or not chars:
            return changes
        cid = str(root.get("sonKarakter") or next(iter(chars)))
        c = chars.get(cid)
        if not isinstance(c, dict):
            return changes
        with self.lock:
            self._switch_char(cid)
            self.source = "kayıt"
            self.sv_loaded = time.time()
            if isinstance(c.get("oyuncu"), dict):
                self.player = c["oyuncu"]
            if isinstance(c.get("bolge"), dict):
                self.zone = c["bolge"]
            quests = {}
            for q in _as_list(c.get("gorevler")):
                if isinstance(q, dict) and "i" in q:
                    q = dict(q)
                    q["steps"] = [dict(st, c=_as_list(st.get("c"))) for st in _as_list(q.get("steps"))
                                  if isinstance(st, dict)]
                    quests[int(q["i"])] = q
            if quests or c.get("gorevler") is not None:
                self.quests = quests
                self.focus = int(c.get("odak") or 0)
                changes.append(("quests", {"list": list(quests)}))
            for d in _as_list(c.get("konusmalar")):
                if isinstance(d, dict) and self._add_dialog(d):
                    changes.append(("dialog_old", self.dialogs[-1]))
            for b in _as_list(c.get("kitaplar")):
                if isinstance(b, dict):
                    self._add_unique(self.books, b, ("title", "id"), self.journal and self.journal.add_book)
            for n in _as_list(c.get("npc")):
                if isinstance(n, dict):
                    self._add_unique(self.npc, n, ("ch", "from", "text"))
            for e in _as_list(c.get("olaylar")):
                if isinstance(e, dict):
                    self._add_unique(self.events, e, ("e", "name", "zaman", "i"),
                                     self.journal and self.journal.add_event)
            self._bump()
        return changes

    # ------------------------------------------------------------ okuma
    def focused_quest(self) -> dict | None:
        with self.lock:
            q = self.quests.get(self.focus)
            if q:
                return q
            for q in self.quests.values():
                if q.get("focus"):
                    return q
            return None

    def last_dialog(self) -> dict | None:
        with self.lock:
            return self.dialogs[-1] if self.dialogs else None

    def bridge_alive(self, within: float = 30.0) -> bool:
        return self.last_bridge > 0 and time.time() - self.last_bridge < within

    def to_dict(self) -> dict:
        with self.lock:
            return {
                "surum": self.version,
                "kaynak": self.source,
                "kopru_canli": self.bridge_alive(),
                "eklenti": self.hello,
                "oyuncu": self.player,
                "bolge": self.zone,
                "odak": self.focus,
                "gorevler": sorted(self.quests.values(), key=lambda q: (not q.get("focus"), q.get("i", 0))),
                "konusmalar": list(self.dialogs)[-15:],
                "konusma_acik": self.dialog_open,
                "panel": self.panel,
                "kitaplar": list(self.books)[-5:],
                "npc": list(self.npc)[-15:],
                "olaylar": list(self.events)[-25:],
                "kayit_yuklendi": self.sv_loaded,
                "son_test": self.last_test,
            }
