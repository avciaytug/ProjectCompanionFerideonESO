"""Çeviri servisi: öncelikli kuyruk, kalıcı önbellek, sözlük ve oyuna dönen veri dosyası."""
from __future__ import annotations

import heapq
import itertools
import json
import logging
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Callable

from . import persona
from .hashing import lua_hash
from .llm import LlmClient, LlmError, ServerLocks
from .luagen import write_veri

log = logging.getLogger("feride.ceviri")

DEFAULT_GLOSSARY = {
    "Wayshrine": "yol tapınağı",
    "Skyshard": "gök parçası (skyshard)",
    "Dark Anchor": "Kara Çapa",
    "Delve": "zindan (delve)",
    "Public Dungeon": "açık zindan",
    "World Boss": "dünya canavarı",
    "Daedric Prince": "Daedra Prensi",
    "Mages Guild": "Büyücüler Loncası",
    "Fighters Guild": "Savaşçılar Loncası",
    "Thieves Guild": "Hırsızlar Loncası",
    "Dark Brotherhood": "Kara Kardeşlik",
    "Daggerfall Covenant": "Daggerfall Antlaşması",
    "Aldmeri Dominion": "Aldmeri Hâkimiyeti",
    "Ebonheart Pact": "Ebonheart Paktı",
    "Soul Shriven": "Soul Shriven (ruhu çalınmış)",
    "Vestige": "Vestige",
    "Undaunted": "Undaunted",
    "Persuade": "İkna",
    "Intimidate": "Gözdağı",
    "Lockpick": "maymuncuk",
}

_NUMBERED = re.compile(r"^\s*(\d+)\s*[\).:\-]\s*(.*)$")


def _needs_translation(text: str) -> bool:
    t = (text or "").strip()
    return len(t) >= 2 and any(c.isalpha() for c in t)


class TranslationCache:
    def __init__(self, path: str | Path):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.execute("CREATE TABLE IF NOT EXISTS ceviri (anahtar TEXT PRIMARY KEY, kaynak TEXT, tr TEXT, "
                        "model TEXT, tur TEXT, zaman INTEGER)")
        self.db.execute("CREATE TABLE IF NOT EXISTS ipucu (anahtar TEXT PRIMARY KEY, gorev TEXT, adim TEXT, "
                        "metin TEXT, zaman INTEGER)")
        self.db.commit()
        self.version = 0

    def get(self, text: str) -> str | None:
        if not text:
            return None
        with self.lock:
            row = self.db.execute("SELECT tr FROM ceviri WHERE anahtar=?", (lua_hash(text),)).fetchone()
        return row[0] if row else None

    def put(self, text: str, tr: str, model: str = "", kind: str = ""):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO ceviri VALUES (?,?,?,?,?,?)",
                            (lua_hash(text), text, tr, model, kind, int(time.time())))
            self.db.commit()
            self.version += 1

    def tip(self, quest_name: str, step: str) -> str | None:
        with self.lock:
            row = self.db.execute("SELECT metin, adim FROM ipucu WHERE anahtar=?", (lua_hash(quest_name),)).fetchone()
        if row and row[1] == step:
            return row[0]
        return None

    def put_tip(self, quest_name: str, step: str, text: str):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO ipucu VALUES (?,?,?,?,?)",
                            (lua_hash(quest_name), quest_name, step, text, int(time.time())))
            self.db.commit()
            self.version += 1

    def export(self, limit: int = 6000) -> tuple[dict[str, str], dict[str, str]]:
        with self.lock:
            rows = self.db.execute("SELECT kaynak, tr FROM ceviri ORDER BY zaman DESC LIMIT ?", (limit,)).fetchall()
            tips = self.db.execute("SELECT gorev, metin FROM ipucu ORDER BY zaman DESC LIMIT 200").fetchall()
        return {k: v for k, v in rows}, {k: v for k, v in tips}

    def count(self) -> int:
        with self.lock:
            return self.db.execute("SELECT COUNT(*) FROM ceviri").fetchone()[0]

    def close(self):
        with self.lock:
            self.db.close()


def load_glossary(path: Path) -> dict[str, str]:
    if not path.is_file():
        path.write_text(json.dumps(DEFAULT_GLOSSARY, ensure_ascii=False, indent=2), encoding="utf-8")
        return dict(DEFAULT_GLOSSARY)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in data.items()} if isinstance(data, dict) else dict(DEFAULT_GLOSSARY)
    except (OSError, ValueError):
        return dict(DEFAULT_GLOSSARY)


class Translator(threading.Thread):
    """Arka planda çeviren işçi. on_event({...}) arayüze ilerleme/sonuç bildirir."""

    def __init__(self, settings, cache: TranslationCache, locks: ServerLocks, glossary: dict[str, str],
                 on_event: Callable[[dict], None] | None = None, addon_dir_fn: Callable[[], Path | None] | None = None,
                 client_factory=LlmClient):
        super().__init__(name="feride-ceviri", daemon=True)
        self.settings = settings
        self.cache = cache
        self.locks = locks
        self.glossary = glossary
        self.on_event = on_event or (lambda e: None)
        self.addon_dir_fn = addon_dir_fn or (lambda: None)
        self.client_factory = client_factory
        self.heap: list = []
        self.counter = itertools.count()
        self.cv = threading.Condition()
        self.pending: set[str] = set()
        self.stop_event = threading.Event()
        self.chat_active = threading.Event()
        self.cancel_current = threading.Event()
        self.current: dict | None = None
        self.last_error = ""
        self.done_count = 0
        self._veri_due = 0.0
        self._veri_written_version = -1
        self.veri_path: str = ""

    # ------------------------------------------------------------ istek
    def tr(self, text: str) -> str | None:
        return self.cache.get(text)

    def _push(self, prio: float, job: dict):
        with self.cv:
            heapq.heappush(self.heap, (prio, next(self.counter), job))
            self.cv.notify()

    def request(self, text: str, kind: str = "konusma", prio: float = 5, stream: bool = False) -> str | None:
        """Önbellekte varsa çeviriyi hemen döndürür; yoksa kuyruğa ekler ve None döner."""
        text = (text or "").strip()
        if not _needs_translation(text):
            return None
        cached = self.cache.get(text)
        if cached:
            return cached
        key = lua_hash(text)
        with self.cv:
            if key in self.pending:
                return None
            self.pending.add(key)
        self._push(prio, {"type": "one", "text": text, "kind": kind, "key": key, "stream": stream})
        return None

    def request_batch(self, texts: list[str], kind: str = "gorev", prio: float = 20):
        todo = []
        with self.cv:
            for t in dict.fromkeys(x.strip() for x in texts if x):
                if not _needs_translation(t) or self.cache.get(t):
                    continue
                k = lua_hash(t)
                if k in self.pending:
                    continue
                self.pending.add(k)
                todo.append(t)
        for i in range(0, len(todo), 12):
            chunk = todo[i:i + 12]
            self._push(prio, {"type": "batch", "texts": chunk, "kind": kind})

    def request_tip(self, quest: dict, prio: float = 40):
        name, step = quest.get("name", ""), quest.get("step", "")
        if not name or not step or self.cache.tip(name, step):
            return
        key = "ipucu:" + lua_hash(name + "\n" + step)
        with self.cv:
            if key in self.pending:
                return
            self.pending.add(key)
        self._push(prio, {"type": "tip", "quest": quest, "key": key})

    def queue_size(self) -> int:
        with self.cv:
            return len(self.heap)

    def stop(self):
        self.stop_event.set()
        with self.cv:
            self.cv.notify_all()

    # ------------------------------------------------------------ çalışma
    def _client(self, job: dict | None = None) -> LlmClient:
        # Çeviri sunucusu (ör. hızlı model) kapalıysa iş sohbet modeline düşer, kaybolmaz.
        which = "sohbet" if job and job.get("yedek") else "ceviri"
        return self.client_factory(self.settings.profile(which), timeout=float(self.settings.get("llm.zaman_asimi", 900)))

    def _wait_for_chat(self, client: LlmClient):
        chat_base = self.settings.profile("sohbet").get("base_url", "").rstrip("/")
        while self.chat_active.is_set() and chat_base == client.base and not self.stop_event.is_set():
            time.sleep(0.2)

    def _llm(self, client: LlmClient, messages, max_tokens: int, on_piece=None) -> str | None:
        self._wait_for_chat(client)
        self.cancel_current.clear()
        temp = float(self.settings.get("llm.ceviri_sicaklik", 0.2))
        out = []
        with self.locks.get(client.base):
            for piece in client.stream_chat(messages, temperature=temp, max_tokens=max_tokens,
                                            cancel=self.cancel_current):
                out.append(piece)
                if on_piece:
                    on_piece("".join(out))
        if self.cancel_current.is_set():
            return None
        return "".join(out).strip()

    def _do_one(self, client: LlmClient, job: dict):
        text = job["text"]
        max_tokens = max(96, min(1600, int(len(text) * 0.9) + 64))
        msgs = persona.translation_messages(text, self.glossary, job["kind"])

        def piece(partial):
            if job.get("stream"):
                self.on_event({"tur": "ceviri_parca", "anahtar": job["key"], "metin": partial})

        tr = self._llm(client, msgs, max_tokens, piece)
        if tr is None:
            return False
        tr = tr.strip().strip("<>").strip()
        if tr:
            self.cache.put(text, tr, client.model, job["kind"])
            self.on_event({"tur": "ceviri", "anahtar": job["key"], "kaynak": text, "metin": tr, "kind": job["kind"]})
        return True

    def _do_batch(self, client: LlmClient, job: dict):
        texts = job["texts"]
        if len(texts) == 1:
            return self._do_one(client, {"text": texts[0], "kind": job["kind"], "key": lua_hash(texts[0])})
        msgs = persona.batch_translation_messages(texts, self.glossary)
        max_tokens = max(128, min(2400, int(sum(len(t) for t in texts) * 0.9) + 40 * len(texts)))
        out = self._llm(client, msgs, max_tokens)
        if out is None:
            return False
        found: dict[int, str] = {}
        for line in out.splitlines():
            m = _NUMBERED.match(line)
            if m:
                found[int(m.group(1))] = m.group(2).strip()
        if len(found) < len(texts):
            # numaralar tutmadı: tek tek çevir
            for t in texts:
                if not self._do_one(client, {"text": t, "kind": job["kind"], "key": lua_hash(t)}):
                    return False
            return True
        for i, t in enumerate(texts, 1):
            tr = found.get(i, "").strip()
            if tr:
                self.cache.put(t, tr, client.model, job["kind"])
                self.on_event({"tur": "ceviri", "anahtar": lua_hash(t), "kaynak": t, "metin": tr, "kind": job["kind"]})
        return True

    def _do_tip(self, client: LlmClient, job: dict):
        q = job["quest"]
        guide = None
        kb = getattr(self, "kb", None)
        if kb is not None:
            try:
                guide = kb.quest_guide(q)
            except Exception:  # noqa: BLE001
                guide = None
        out = self._llm(client, persona.tip_messages(q, self.tr, guide), 90)
        if out is None:
            return False
        tip = out.strip().strip('"').strip()
        if tip:
            self.cache.put_tip(q.get("name", ""), q.get("step", ""), tip)
            self.on_event({"tur": "ipucu", "gorev": q.get("name"), "metin": tip})
        return True

    def _finish(self, job: dict):
        with self.cv:
            if job["type"] == "batch":
                for t in job["texts"]:
                    self.pending.discard(lua_hash(t))
            else:
                self.pending.discard(job["key"])

    def maybe_write_veri(self, force: bool = False) -> str | None:
        """Çeviriler değiştiyse eklenti klasöründeki FerideYoldas_Veri.lua dosyasını yeniler."""
        if not self.settings.get("ceviri.oyuna_yaz", True) and not force:
            return None
        if not force and self.cache.version == self._veri_written_version:
            return None
        addon_dir = self.addon_dir_fn()
        if not addon_dir or not Path(addon_dir).is_dir():
            return None
        translations, tips = self.cache.export()
        path = write_veri(addon_dir, translations, tips, created=time.strftime("%Y-%m-%d %H:%M"))
        self._veri_written_version = self.cache.version
        self.veri_path = str(path)
        self.on_event({"tur": "veri_yazildi", "yol": str(path), "adet": len(translations)})
        return str(path)

    def run(self):
        while not self.stop_event.is_set():
            with self.cv:
                if not self.heap:
                    self.cv.wait(timeout=1.0)
            if self.cache.version != self._veri_written_version and time.monotonic() >= self._veri_due:
                try:
                    self.maybe_write_veri()
                except OSError as e:
                    self.last_error = f"veri dosyası yazılamadı: {e}"
                self._veri_due = time.monotonic() + 3.0
            with self.cv:
                if not self.heap:
                    continue
                prio, _, job = heapq.heappop(self.heap)
            self.current = job
            client = None
            try:
                client = self._client(job)
                ok = {"one": self._do_one, "batch": self._do_batch, "tip": self._do_tip}[job["type"]](client, job)
                if ok:
                    self.done_count += 1
                    self.last_error = ""
                    self._finish(job)
                else:
                    self._push(prio, job)  # sohbet için kesildi: sonra tekrar
            except LlmError as e:
                chat_base = self.settings.profile("sohbet").get("base_url", "").rstrip("/")
                if "ulaşılamadı" in str(e) and not job.get("yedek") and client is not None and client.base != chat_base:
                    job["yedek"] = True
                    self.last_error = f"çeviri sunucusu kapalı, sohbet modeline düşüldü: {e}"
                    self._push(prio, job)
                    continue
                self.last_error = str(e)
                self._finish(job)
                self.on_event({"tur": "ceviri_hata", "hata": str(e)})
                self.stop_event.wait(3.0)
            except Exception as e:  # noqa: BLE001
                log.exception("çeviri işi başarısız")
                self.last_error = str(e)
                self._finish(job)
            finally:
                self.current = None
