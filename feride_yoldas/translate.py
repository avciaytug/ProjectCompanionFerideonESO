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
from .hashing import lua_hash, placeholders_ok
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

# Yetenek ve eşya metinleri için oyun terimleri (kullanıcının sozluk.json'u bunları ezebilir).
GAME_TERMS = {
    "Health": "Can",
    "Maximum Health": "Maksimum Can",
    "Max Health": "Maksimum Can",
    "Magicka": "Magicka",
    "Stamina": "Stamina",
    "Ultimate": "Ultimate",
    "Spell Damage": "Büyü Hasarı",
    "Weapon Damage": "Silah Hasarı",
    "Weapon and Spell Damage": "Silah ve Büyü Hasarı",
    "Critical Chance": "Kritik Şansı",
    "Critical Damage": "Kritik Hasar",
    "Critical": "Kritik",
    "Penetration": "Delme",
    "Physical Resistance": "Fiziksel Direnç",
    "Spell Resistance": "Büyü Direnci",
    "Resistance": "Direnç",
    "Flame Damage": "Ateş Hasarı",
    "Frost Damage": "Buz Hasarı",
    "Shock Damage": "Şok Hasarı",
    "Poison Damage": "Zehir Hasarı",
    "Disease Damage": "Hastalık Hasarı",
    "Magic Damage": "Büyüsel Hasar",
    "Physical Damage": "Fiziksel Hasar",
    "Bleed Damage": "Kanama Hasarı",
    "Damage Shield": "Hasar Kalkanı",
    "Healing": "İyileştirme",
    "Recovery": "Yenilenme",
    "Off Balance": "Dengesiz",
    "Snare": "Yavaşlatma",
    "Stun": "Sersemletme",
    "Taunt": "Kışkırtma",
    "Synergy": "Sinerji",
    "Cooldown": "Bekleme süresi",
    "Cost": "Maliyet",
    "seconds": "saniye",
    "meters": "metre",
    "({1} items)": "({1} parça)",
    "({1} item)": "({1} parça)",
    "While slotted": "Yetenek çubuğundayken",
    "Movement Speed": "Hareket Hızı",
    "Maximum Magicka": "Maksimum Magicka",
    "Maximum Stamina": "Maksimum Stamina",
    "Max Magicka": "Maksimum Magicka",
    "Max Stamina": "Maksimum Stamina",
    "Status effect": "durum etkisi",
    "Bash": "Darbe",
    "Block": "Blok",
    "Interrupt": "Kesme",
    "One Hand and Shield": "Tek El ve Kalkan",
    "Dual Wield": "Çift Silah",
    "Two Handed": "İki Elli Silah",
    "Destruction Staff": "Yıkım Asası",
    "Restoration Staff": "Şifa Asası",
    "Light Armor": "Hafif Zırh",
    "Medium Armor": "Orta Zırh",
    "Heavy Armor": "Ağır Zırh",
    "Mages Guild": "Büyücüler Loncası",
    "Fighters Guild": "Savaşçılar Loncası",
    "Psijic Order": "Psijic Tarikatı",
    "Soul Magic": "Ruh Büyüsü",
    "Alliance War": "İttifak Savaşı",
    "Werewolf": "Kurt Adam",
    "Vampire": "Vampir",
    "Hireling": "Yardımcı",
    "Champion Points": "Şampiyon Puanı",
    "Blacksmithing": "Demircilik",
    "Clothing": "Terzilik",
    "Woodworking": "Ağaç İşçiliği",
    "Jewelry Crafting": "Kuyumculuk",
    "Alchemy": "Simya",
    "Enchanting": "Efsunculuk",
    "Provisioning": "Aşçılık",
}

TEMPLATE_KINDS = ("yetenek", "esya")
TEMPLATE_BATCH = 10          # toplu çeviride en fazla metin
TEMPLATE_BATCH_CHARS = 2400  # toplu çeviride en fazla karakter
TEMPLATE_SINGLE_CHARS = 500  # bundan uzun ya da çok satırlı metinler tek tek çevrilir

_NUMBERED = re.compile(r"^\s*(\d+)\s*[\).:\-]\s*(.*)$")


def _clean_output(text: str) -> str:
    """Modelin tek metin yanıtından <<< >>> sarmalını ve tırnakları ayıklar."""
    t = (text or "").strip()
    if t.startswith("<<<"):
        t = t[3:]
    if t.endswith(">>>"):
        t = t[:-3]
    return t.strip().strip('"').strip()


_NON_WORD = re.compile(r"[^\w{}]+")
# Öncelik bu değer ve üstündeyse iş "toplu"dur (karakterin tüm yetenek/eşya/set/CP metinleri): oyun öndeyken
# bekler, çünkü model oyunla aynı ekran kartını ve belleği kullanır (oyun takılır). Daha küçük öncelikler (konuşma,
# görev, bakılan bilgi kutusu, sohbet) hemen çevrilir.
BULK_PRIO = 40
MAX_TEMPLATE_FAILURES = 3  # bu kadar oturumda yer tutucuları bozulan kalıp bir daha denenmez (boşa GPU harcanmasın)
SAME_MARK = "|ayni"  # kalip.model sonunda: ikinci denemede de aynı kaldı (özel ad), yeniden çevrilmez


def _same_text(src: str, tr: str) -> bool:
    """Çeviri kaynağın aynısı mı (model İngilizce bırakmış)."""
    a = _NON_WORD.sub(" ", (src or "").lower()).split()
    return bool(a) and a == _NON_WORD.sub(" ", (tr or "").lower()).split()


def _all_caps(text: str) -> bool:
    letters = [c for c in text if c.isalpha()]
    return len(letters) >= 4 and all(c.isupper() for c in letters)


def _sentence_case(text: str) -> str:
    low = text.lower()
    for i, c in enumerate(low):
        if c.isalpha():
            return low[:i] + c.upper() + low[i + 1:]
    return low


def _tr_upper(text: str) -> str:
    return text.replace("i", "İ").upper()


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
        # yetenek ve eşya kalıpları (sayılar {1}, {2}...): anahtar = lua_hash(kalıp)
        self.db.execute("CREATE TABLE IF NOT EXISTS kalip (anahtar TEXT PRIMARY KEY, kaynak TEXT, tr TEXT, "
                        "model TEXT, tur TEXT, zaman INTEGER)")
        # çevirisi bozuk çıkan (yer tutucuları korunmayan) kalıplar: oturumlar arası deneme sayısı
        self.db.execute("CREATE TABLE IF NOT EXISTS basarisiz (anahtar TEXT PRIMARY KEY, kaynak TEXT, tur TEXT, "
                        "deneme INTEGER, zaman INTEGER)")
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

    # ------------------------------------------------------------ yetenek ve eşya kalıpları
    def get_template(self, tpl: str) -> str | None:
        if not tpl:
            return None
        with self.lock:
            row = self.db.execute("SELECT tr FROM kalip WHERE anahtar=?", (lua_hash(tpl),)).fetchone()
        return row[0] if row else None

    def put_template(self, tpl: str, tr: str, model: str = "", kind: str = ""):
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO kalip VALUES (?,?,?,?,?,?)",
                            (lua_hash(tpl), tpl, tr, model, kind, int(time.time())))
            self.db.commit()
            self.version += 1

    def note_failure(self, tpl: str, kind: str = "") -> int:
        """Kalıbın çevirisi bir kez daha tutmadı; toplam deneme sayısını döndürür."""
        key = lua_hash(tpl)
        with self.lock:
            self.db.execute("INSERT INTO basarisiz VALUES (?,?,?,1,?) ON CONFLICT(anahtar) DO UPDATE SET "
                            "deneme = deneme + 1, zaman = excluded.zaman", (key, tpl, kind, int(time.time())))
            self.db.commit()
            row = self.db.execute("SELECT deneme FROM basarisiz WHERE anahtar=?", (key,)).fetchone()
        return int(row[0]) if row else 0

    def failures(self, tpl: str) -> int:
        with self.lock:
            row = self.db.execute("SELECT deneme FROM basarisiz WHERE anahtar=?", (lua_hash(tpl),)).fetchone()
        return int(row[0]) if row else 0

    def drop_untranslated_templates(self) -> list[tuple[str, str]]:
        """Modelin çevirmeden bıraktığı (kaynağın aynısı) kalıpları siler ki yeniden çevrilsinler. İkinci denemede
        de aynı kalanlar (özel ad; model sütunu SAME_MARK ile biter) silinmez. Dönüş: (kalıp, tür) listesi."""
        with self.lock:
            rows = self.db.execute("SELECT anahtar, kaynak, tr, model, tur FROM kalip").fetchall()
            drop = [(a, k, tur) for a, k, tr, model, tur in rows
                    if _same_text(k, tr) and not (model or "").endswith(SAME_MARK)]
            for a, _, _ in drop:
                self.db.execute("DELETE FROM kalip WHERE anahtar=?", (a,))
            if drop:
                self.db.commit()
                self.version += 1
        return [(k, tur or "") for _, k, tur in drop]

    def export_templates(self, limit: int = 40000) -> dict[str, str]:
        with self.lock:
            rows = self.db.execute("SELECT kaynak, tr FROM kalip ORDER BY zaman DESC LIMIT ?", (limit,)).fetchall()
        return {k: v for k, v in rows}

    def count_templates(self) -> dict[str, int]:
        with self.lock:
            rows = self.db.execute("SELECT tur, COUNT(*) FROM kalip GROUP BY tur").fetchall()
        return {k or "": n for k, n in rows}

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
        self.pending_prio: dict[str, float] = {}  # sıradaki anahtarın en acil önceliği
        self.failed: set[str] = set()  # bu oturumda yer tutucuları tutmayan kalıplar (yeniden denenmez)
        self.templates_done = 0
        self.stop_event = threading.Event()
        self.chat_active = threading.Event()
        self.chat_base = ""             # sohbetin şu an kullandığı sunucu (sohbet modeli kapalıysa çeviri sunucusu)
        self.retry_wait = 15.0          # hiçbir model açık değilken işler bu aralıkla yeniden denenir
        self.cancel_current = threading.Event()
        # toplu işler (öncelik >= BULK_PRIO) yalnızca bu True dönerken çalışır (oyun öndeyken bekler); None: hep
        self.bulk_gate: Callable[[], bool] | None = None
        self.bulk_paused = False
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

    def _claim(self, key: str, prio: float) -> bool:
        """Anahtar bu öncelikle sıraya girmeli mi (self.cv tutulurken çağrılır). Sırada değilse girer. Zaten
        sıradaysa ama bu istek daha acilse (ör. oyuncu, toplu taramayla sıraya girmiş eşyanın bilgi kutusuna
        baktı; toplu iş oyun öndeyken beklediği için Türkçesi gecikirdi) öne alınarak yeniden girer; eski iş
        sırası gelince çevrilmiş olanları atlar."""
        if key in self.pending and self.pending_prio.get(key, prio) <= prio:
            return False
        self.pending.add(key)
        self.pending_prio[key] = prio
        return True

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
            if not self._claim(key, prio):
                return None
        self._push(prio, {"type": "one", "text": text, "kind": kind, "key": key, "stream": stream})
        return None

    def request_batch(self, texts: list[str], kind: str = "gorev", prio: float = 20):
        todo = []
        with self.cv:
            for t in dict.fromkeys(x.strip() for x in texts if x):
                if not _needs_translation(t) or self.cache.get(t):
                    continue
                if self._claim(lua_hash(t), prio):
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
            if not self._claim(key, prio):
                return
        self._push(prio, {"type": "tip", "quest": quest, "key": key})

    def request_templates(self, templates: list[str], kind: str, prio: float = 45) -> int:
        """Yetenek/eşya kalıplarını (sayılar {n} yapılmış) kuyruğa ekler; eklenen metin sayısını döndürür."""
        if kind not in TEMPLATE_KINDS:
            return 0
        todo = []
        with self.cv:
            for t in dict.fromkeys(x.strip() for x in templates or [] if isinstance(x, str)):
                if not _needs_translation(t) or self.cache.get_template(t):
                    continue
                k = "kalip:" + lua_hash(t)
                if k in self.failed or (k in self.pending and self.pending_prio.get(k, prio) <= prio):
                    continue  # bozuk ya da zaten (aynı ya da daha önde) sırada
                if self.cache.failures(t) >= MAX_TEMPLATE_FAILURES:
                    self.failed.add(k)  # önceki oturumlarda da hep bozuk çıktı: model bir daha uğraşmasın
                    continue
                self._claim(k, prio)  # yeni ya da öne alınan (bilgi kutusunda bakılan) kalıp
                todo.append(t)
        batch: list[str] = []
        size = 0
        for t in todo:
            if "\n" in t or len(t) > TEMPLATE_SINGLE_CHARS:
                self._push(prio, {"type": "kalip", "texts": [t], "kind": kind})
                continue
            if batch and (len(batch) >= TEMPLATE_BATCH or size + len(t) > TEMPLATE_BATCH_CHARS):
                self._push(prio, {"type": "kalip", "texts": batch, "kind": kind})
                batch, size = [], 0
            batch.append(t)
            size += len(t)
        if batch:
            self._push(prio, {"type": "kalip", "texts": batch, "kind": kind})
        return len(todo)

    def retry_untranslated(self) -> int:
        """Eski sürümün İngilizce bıraktığı yetenek/eşya kalıplarını yeniden çeviri sırasına koyar."""
        by_kind: dict[str, list[str]] = {}
        for text, kind in self.cache.drop_untranslated_templates():
            by_kind.setdefault(kind if kind in TEMPLATE_KINDS else "yetenek", []).append(text)
        return sum(self.request_templates(texts, kind, prio=47) for kind, texts in by_kind.items())

    def bulk_left(self) -> int:
        """Sırada bekleyen toplu iş sayısı (şu an çevrilen toplu iş dahil)."""
        with self.cv:
            n = sum(1 for prio, _, _ in self.heap if prio >= BULK_PRIO)
        cur = self.current
        return n + (1 if cur is not None and cur.get("_prio", 0) >= BULK_PRIO else 0)

    def _bulk_blocked(self) -> bool:
        gate = self.bulk_gate
        if gate is None:
            return False
        try:
            return not gate()
        except Exception:  # noqa: BLE001 - kapı hatası çeviriyi durdurmasın
            return False

    def template_queue(self) -> int:
        """Çevrilmeyi bekleyen yetenek/eşya metni sayısı."""
        with self.cv:
            return sum(1 for k in self.pending if k.startswith("kalip:"))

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
        while self.chat_active.is_set() and not self.stop_event.is_set() and client.base == (
                self.chat_base or self.settings.profile("sohbet").get("base_url", "").rstrip("/")):
            time.sleep(0.2)

    def _llm(self, client: LlmClient, messages, max_tokens: int, on_piece=None) -> str | None:
        self._wait_for_chat(client)
        self.cancel_current.clear()
        temp = float(self.settings.get("llm.ceviri_sicaklik", 0.2))
        out = []
        # toplu iş sürerken oyun öne gelirse saniyede bir bakılır: iş bırakılır (sıraya geri döner), ekran kartı
        # oyuna kalır
        bulk = (self.current or {}).get("_prio", 0) >= BULK_PRIO and self.bulk_gate is not None
        next_check = time.monotonic() + 1.0
        with self.locks.get(client.base):
            for piece in client.stream_chat(messages, temperature=temp, max_tokens=max_tokens,
                                            cancel=self.cancel_current):
                out.append(piece)
                if on_piece:
                    on_piece("".join(out))
                if bulk and time.monotonic() >= next_check:
                    next_check = time.monotonic() + 1.0
                    if self._bulk_blocked():
                        self.bulk_paused = True
                        self.cancel_current.set()
        if self.cancel_current.is_set():
            return None
        return "".join(out).strip()

    def _do_one(self, client: LlmClient, job: dict):
        text = job["text"]
        if self.cache.get(text):
            return True  # öne alınan kopyası çevirdi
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
        texts = [t for t in job["texts"] if not self.cache.get(t)]  # öne alınan kopyası çevirmiş olabilir
        if not texts:
            return True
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

    def _glossary_for_templates(self) -> dict[str, str]:
        return {**GAME_TERMS, **self.glossary}

    def _store_template(self, client: LlmClient, text: str, tr: str, kind: str, same: bool = False):
        self.cache.put_template(text, tr, (client.model or "") + (SAME_MARK if same else ""), kind)
        self.templates_done += 1
        self.on_event({"tur": "kalip", "anahtar": lua_hash(text), "kaynak": text, "metin": tr, "kind": kind})

    def _template_one(self, client: LlmClient, text: str, kind: str, strict: bool = False) -> bool:
        # BÜYÜK HARFLİ başlıklar model için zor: cümle gibi çevrilir, sonra Türkçe kurala göre büyütülür
        caps = _all_caps(text)
        src = _sentence_case(text) if caps else text
        msgs = persona.template_messages(src, self._glossary_for_templates(), kind, strict=strict)
        out = self._llm(client, msgs, max(96, min(1800, int(len(text) * 1.1) + 64)))
        if out is None:
            return False
        tr = _clean_output(out)
        if caps:
            tr = _tr_upper(tr)
        if tr and placeholders_ok(text, tr):
            same = _same_text(text, tr)
            if same and not strict:
                return self._template_one(client, text, kind, strict=True)  # İngilizce bıraktı: açıkça bir kez daha
            self._store_template(client, text, tr, kind, same=same)
        else:
            # sayı yerleri tutmadı: bu oturumda yeniden denenmez (oyunda İngilizcesi kalır); deneme sayısı saklanır,
            # MAX_TEMPLATE_FAILURES oturumdan sonra hiç denenmez
            with self.cv:
                self.failed.add("kalip:" + lua_hash(text))
            try:
                self.cache.note_failure(text, kind)
            except sqlite3.Error:
                log.exception("başarısız kalıp kaydedilemedi")
            log.info("kalıp çevirisi yer tutucuları korumadı: %r -> %r", text[:80], tr[:80])
        return True

    def _do_templates(self, client: LlmClient, job: dict):
        kind = job["kind"]
        # kesilip yeniden gelen ya da öne alınmış kopyası çevrilmiş (ya da bozuk çıkmış) iş
        texts = [t for t in job["texts"] if not self.cache.get_template(t)
                 and "kalip:" + lua_hash(t) not in self.failed]
        if not texts:
            return True
        for t in [t for t in texts if _all_caps(t)]:  # büyük harfli başlıklar tek tek
            if not self._template_one(client, t, kind):
                return False
        texts = [t for t in texts if not _all_caps(t)]
        if not texts:
            return True
        if len(texts) == 1:
            return self._template_one(client, texts[0], kind)
        msgs = persona.template_batch_messages(texts, self._glossary_for_templates(), kind)
        out = self._llm(client, msgs, max(160, min(3000, int(sum(len(t) for t in texts) * 1.1) + 40 * len(texts))))
        if out is None:
            return False
        found: dict[int, str] = {}
        for line in out.splitlines():
            m = _NUMBERED.match(line)
            if m:
                found[int(m.group(1))] = m.group(2).strip()
        for i, t in enumerate(texts, 1):
            tr = found.get(i, "").strip()
            if tr and placeholders_ok(t, tr) and not _same_text(t, tr):
                self._store_template(client, t, tr, kind)
            elif not self._template_one(client, t, kind, strict=bool(tr) and _same_text(t, tr)):
                return False  # eksik, bozuk ya da İngilizce kalmış satır: tek başına bir kez daha
        return True

    def _do_tip(self, client: LlmClient, job: dict):
        q = job["quest"]
        if self.cache.tip(q.get("name", ""), q.get("step", "")):
            return True  # öne alınan kopyası yazdı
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
        if job["type"] == "kalip":
            keys = ["kalip:" + lua_hash(t) for t in job["texts"]]
        elif job["type"] == "batch":
            keys = [lua_hash(t) for t in job["texts"]]
        else:
            keys = [job["key"]]
        with self.cv:
            for k in keys:
                self.pending.discard(k)
                self.pending_prio.pop(k, None)

    def maybe_write_veri(self, force: bool = False) -> str | None:
        """Çeviriler değiştiyse eklenti klasöründeki FerideYoldas_Veri.lua dosyasını yeniler."""
        if not self.settings.get("ceviri.oyuna_yaz", True) and not force:
            return None
        if not force and self.cache.version == self._veri_written_version:
            return None
        addon_dir = self.addon_dir_fn()
        if not addon_dir or not Path(addon_dir).is_dir():
            return None
        version = self.cache.version
        translations, tips = self.cache.export()
        templates = self.cache.export_templates()
        path = write_veri(addon_dir, translations, tips, created=time.strftime("%Y-%m-%d %H:%M"),
                          templates=templates)
        self._veri_written_version = version
        self.veri_path = str(path)
        self.on_event({"tur": "veri_yazildi", "yol": str(path), "adet": len(translations), "kalip": len(templates)})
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
                top = self.heap[0][0]
            if top >= BULK_PRIO and self._bulk_blocked():
                # oyun önde: toplu çeviri bekler (acil işler gelirse cv uyandırır, onlar önce çevrilir)
                self.bulk_paused = True
                with self.cv:
                    self.cv.wait(timeout=1.0)
                continue
            self.bulk_paused = False
            with self.cv:
                if not self.heap:
                    continue
                prio, _, job = heapq.heappop(self.heap)
                if prio >= BULK_PRIO and self._bulk_blocked():
                    heapq.heappush(self.heap, (prio, next(self.counter), job))  # arada oyun öne geldi
                    continue
            job["_prio"] = prio
            self.current = job
            client = None
            try:
                client = self._client(job)
                ok = {"one": self._do_one, "batch": self._do_batch, "tip": self._do_tip,
                      "kalip": self._do_templates}[job["type"]](client, job)
                if ok:
                    self.done_count += 1
                    self.last_error = ""
                    self._finish(job)
                else:
                    self._push(prio, job)  # sohbet için kesildi: sonra tekrar
            except LlmError as e:
                chat_base = self.settings.profile("sohbet").get("base_url", "").rstrip("/")
                down = e.unavailable or "ulaşılamadı" in str(e)  # kapalı ya da yükleniyor: iş korunur
                if down and not job.get("yedek") and client is not None and client.base != chat_base:
                    job["yedek"] = True
                    self.last_error = f"çeviri sunucusu kapalı, sohbet modeline düşüldü: {e}"
                    self._push(prio, job)
                    continue
                if down:
                    # hiçbir model açık değil: iş kaybolmasın; biraz sonra yine önce çeviri sunucusu denenir
                    job.pop("yedek", None)
                    self.last_error = "Model sunucusu kapalı; çeviriler sırada bekliyor (model açılınca sürer)."
                    self._push(prio, job)
                    self.stop_event.wait(self.retry_wait)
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
