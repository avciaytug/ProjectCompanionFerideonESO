"""Yerel ESO bilgi tabanı: UESP wiki'sinin resmi XML dökümünden (dumps.uesp.net) kurulur.

* İndirme yalnızca kullanıcı isteyince yapılır (Ayarlar → Bilgi tabanı ya da `bilgi-indir` komutu);
  sonrasında her şey yereldir: veri/bilgi/uesp.sqlite (SQLite + FTS5 tam metin arama).
* İçerik: Online: (ESO) ve Lore: sayfaları. Görev sayfalarından bölge, görevi veren, hızlı yol tarifi,
  ayrıntılı anlatım ve "Quest Stages" (günlük aşamaları + hedefler) yapısal olarak çıkarılır; böylece
  Feride oyundaki günlük adımını UESP aşamasıyla eşleştirip "nerede kaldın, sırada ne var" diyebilir.
* UESP içeriği CC BY-SA 2.5 lisanslıdır; kaynak her yanıtta "UESP" olarak belirtilir.
"""
from __future__ import annotations

import bz2
import difflib
import json
import os
import re
import sqlite3
import threading
import time
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Callable

DUMPS_URL = "https://dumps.uesp.net/"
USER_AGENT = "FerideYoldas/1.0 (yerel ESO yol arkadasi; kisisel kullanim)"
NS_LORE = 130
NS_ONLINE = 144
NS_NAMES = {NS_ONLINE: "Online", NS_LORE: "Lore"}
LINK_PREFIXES = ("Online:", "ON:", "Lore:", "LORE:", "UL:", ":")
KEEP_LINK_TEMPLATES = {"item link", "ul", "lore link", "ol", "online link", "nst", "nolink", "eso quest link",
                       "esoq", "online quest link", "ql"}


# ---------------------------------------------------------------- wikitext yardımcıları

def _match_braces(text: str, start: int) -> int:
    """text[start:] '{{' ile başlar; eşleşen '}}' sonrasının indeksini döndürür (bulamazsa -1)."""
    depth = 0
    i = start
    n = len(text)
    while i < n - 1:
        two = text[i:i + 2]
        if two == "{{":
            depth += 1
            i += 2
        elif two == "}}":
            depth -= 1
            i += 2
            if depth == 0:
                return i
        else:
            i += 1
    return -1


def find_template(text: str, name: str) -> str | None:
    """'{{name ... }}' şablonunun iç metni (ilk geçen)."""
    m = re.search(r"\{\{\s*" + re.escape(name) + r"\s*[|\n}]", text, re.IGNORECASE)
    if not m:
        return None
    end = _match_braces(text, m.start())
    if end < 0:
        return None
    inner = text[m.start() + 2:end - 2]
    bar = inner.find("|")
    return inner[bar + 1:] if bar >= 0 else ""


def split_params(inner: str) -> list[str]:
    """Şablon parametrelerini üst düzey '|' karakterlerinden böler ({{ }} ve [[ ]] içleri korunur)."""
    out, cur, depth_t, depth_l, i = [], [], 0, 0, 0
    while i < len(inner):
        two = inner[i:i + 2]
        if two == "{{":
            depth_t += 1
            cur.append(two)
            i += 2
            continue
        if two == "}}" and depth_t:
            depth_t -= 1
            cur.append(two)
            i += 2
            continue
        if two == "[[":
            depth_l += 1
            cur.append(two)
            i += 2
            continue
        if two == "]]" and depth_l:
            depth_l -= 1
            cur.append(two)
            i += 2
            continue
        c = inner[i]
        if c == "|" and not depth_t and not depth_l:
            out.append("".join(cur))
            cur = []
        else:
            cur.append(c)
        i += 1
    out.append("".join(cur))
    return out


def named_params(inner: str) -> dict[str, str]:
    d = {}
    for p in split_params(inner):
        if "=" in p:
            k, v = p.split("=", 1)
            d[k.strip().lower()] = v.strip()
    return d


def _replace_templates(text: str) -> str:
    """Şablonları kaldırır; bağlantı türü şablonlarda yalnızca görünen adı bırakır."""
    out = []
    i = 0
    while True:
        j = text.find("{{", i)
        if j < 0:
            out.append(text[i:])
            break
        out.append(text[i:j])
        end = _match_braces(text, j)
        if end < 0:
            out.append(text[j:])
            break
        inner = text[j + 2:end - 2]
        parts = split_params(inner)
        name = parts[0].strip().lower()
        if name in KEEP_LINK_TEMPLATES and len(parts) > 1:
            out.append(_replace_templates(parts[1].strip()))
        elif name.startswith("eso gold"):
            out.append("altın")
        i = end
    return "".join(out)


def _link(m: re.Match) -> str:
    target, _, label = m.group(1).partition("|")
    if target.lower().startswith(("file:", "image:", "category:", "media:")):
        return ""
    text = label or target
    for p in LINK_PREFIXES:
        if text.startswith(p):
            text = text[len(p):]
    return text.split("#")[0] if not label else text


def wiki_to_text(s: str) -> str:
    if not s:
        return ""
    s = re.sub(r"<!--.*?-->", "", s, flags=re.S)
    s = re.sub(r"<ref[^>]*/>", "", s)
    s = re.sub(r"<ref[^>]*>.*?</ref>", "", s, flags=re.S)
    s = re.sub(r"<(noinclude|includeonly|gallery)[^>]*>.*?</\1>", "", s, flags=re.S | re.I)
    s = _replace_templates(s)
    s = re.sub(r"\{\|.*?\|\}", "", s, flags=re.S)  # tablolar
    for _ in range(2):  # iç içe bağlantılar
        s = re.sub(r"\[\[([^\[\]]*)\]\]", _link, s)
    s = re.sub(r"\[https?://[^\s\]]+\s*([^\]]*)\]", r"\1", s)
    s = re.sub(r"<br\s*/?>", "\n", s, flags=re.I)
    s = re.sub(r"</?[a-zA-Z][^>]*>", "", s)
    s = s.replace("'''", "").replace("''", "")
    s = re.sub(r"^=+\s*(.*?)\s*=+\s*$", r"\1:", s, flags=re.M)
    s = re.sub(r"^[:*#;]+\s*", "", s, flags=re.M)
    s = re.sub(r"__[A-Z]+__", "", s)
    s = s.replace("&nbsp;", " ").replace("&amp;", "&").replace("&quot;", '"').replace("&lt;", "<").replace("&gt;", ">")
    s = re.sub(r"[ \t]+", " ", s)
    s = re.sub(r"\n{3,}", "\n\n", s)
    return s.strip()


def _sections(text: str) -> list[tuple[int, str, str]]:
    """(seviye, başlık, gövde) listesi."""
    out = []
    pos = [(m.start(), m.end(), len(m.group(1)), m.group(2).strip())
           for m in re.finditer(r"^(={2,6})\s*(.*?)\s*\1\s*$", text, re.M)]
    for k, (s, e, lvl, title) in enumerate(pos):
        body_end = pos[k + 1][0] if k + 1 < len(pos) else len(text)
        out.append((lvl, title, text[e:body_end]))
    return out


def parse_quest(text: str) -> dict | None:
    header = find_template(text, "Online Quest Header")
    if header is None:
        return None
    hp = named_params(header)
    q = {
        "tur": wiki_to_text(hp.get("type", "")),
        "bolge": wiki_to_text(hp.get("zone", "")),
        "yer": wiki_to_text(hp.get("loc", "")),
        "veren": wiki_to_text(hp.get("giver", "")),
        "onceki": wiki_to_text(hp.get("prev", "")),
        "sonraki": wiki_to_text(hp.get("next", "")),
        "es": wiki_to_text(hp.get("conc", "")),
        "aciklama": wiki_to_text(hp.get("description", "")),
        "gunluk": wiki_to_text(hp.get("journal", "")),
        "hizli": [],
        "asamalar": [],
        "bolumler": [],
    }
    secs = _sections(text)
    for lvl, title, body in secs:
        t = title.lower()
        if t == "quick walkthrough":
            q["hizli"] = [wiki_to_text(m.group(1)) for m in re.finditer(r"^#+\s*(.+)$", body, re.M)]
    in_detail = False
    for lvl, title, body in secs:
        t = title.lower()
        if lvl == 2:
            in_detail = t == "detailed walkthrough"
            if in_detail:
                txt = wiki_to_text(body)
                if txt:
                    q["bolumler"].append({"baslik": "Giriş", "metin": txt})
            continue
        if in_detail:
            txt = wiki_to_text(body)
            if txt:
                q["bolumler"].append({"baslik": wiki_to_text(title), "metin": txt})
    stages = find_template(text, "Online Journal Entries")
    if stages:
        q["asamalar"] = _parse_stages(stages)
    return q


def _parse_stages(inner: str) -> list[dict]:
    """'{{Online Journal Entries ||günlük {{Online Quest Objective||hedef}} ... |fin|...}}' -> aşamalar."""
    # Hedef şablonlarını yer tutucuya çevir, sonra aşama ayırıcılarına göre böl
    objs: list[list[str]] = []

    def take_obj(m_inner: str) -> str:
        parts = [p.strip() for p in split_params(m_inner)[1:] if p.strip()]
        objs.append([wiki_to_text(p) for p in parts if "=" not in p or p.split("=", 1)[0].strip().isdigit()])
        return f"\x00{len(objs) - 1}\x00"

    out_chars = []
    i = 0
    while True:
        m = re.search(r"\{\{\s*Online Quest Objective", inner[i:], re.I)
        if not m:
            out_chars.append(inner[i:])
            break
        j = i + m.start()
        out_chars.append(inner[i:j])
        end = _match_braces(inner, j)
        if end < 0:
            out_chars.append(inner[j:])
            break
        out_chars.append(take_obj(inner[j + 2:end - 2]))
        i = end
    # Başa '|' eklenir: ilk aşama '|start|…' ya da '||…' ile başlasa da ayırıcı olarak tanınsın
    flat = "|" + "".join(out_chars)
    stages = []
    for chunk in re.split(r"\|[^|\n]*\|", flat):
        chunk = chunk.strip().lstrip("|").strip()
        if not chunk:
            continue
        ids = [int(x) for x in re.findall(r"\x00(\d+)\x00", chunk)]
        journal = wiki_to_text(re.sub(r"\x00\d+\x00", "", chunk))
        objectives = [o for k in ids for o in objs[k] if o]
        if journal or objectives:
            stages.append({"gunluk": journal, "hedefler": objectives})
    return stages


# ---------------------------------------------------------------- dökümü işleme

def latest_dump_name(timeout: float = 30) -> str:
    req = urllib.request.Request(DUMPS_URL, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        html = r.read().decode("utf-8", errors="replace")
    names = sorted(set(re.findall(r"uespwiki-\d{4}-\d{2}-\d{2}-current\.xml\.bz2", html)))
    if not names:
        raise RuntimeError("UESP döküm listesi okunamadı")
    return names[-1]


def download_dump(dest_dir: Path, progress: Callable[[str], None] | None = None) -> Path:
    progress = progress or (lambda s: None)
    dest_dir.mkdir(parents=True, exist_ok=True)
    name = latest_dump_name()
    target = dest_dir / name
    if target.is_file() and target.stat().st_size > 10_000_000:
        progress(f"Döküm zaten var: {name}")
        return target
    part = target.with_suffix(target.suffix + ".part")
    req = urllib.request.Request(DUMPS_URL + name, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(req, timeout=60) as r, open(part, "wb") as f:
        total = int(r.headers.get("Content-Length") or 0)
        got = 0
        last = 0.0
        while True:
            buf = r.read(1 << 20)
            if not buf:
                break
            f.write(buf)
            got += len(buf)
            if time.monotonic() - last > 1:
                last = time.monotonic()
                progress(f"İndiriliyor: {got / 1e6:.0f}/{total / 1e6:.0f} MB")
    os.replace(part, target)
    return target


def _kind(ns: int, text: str) -> str:
    if ns == NS_LORE:
        return "lore"
    if re.search(r"\{\{\s*Online Quest Header", text, re.I):
        return "gorev"
    if re.search(r"\{\{\s*Online NPC Summary", text, re.I):
        return "npc"
    if re.search(r"\{\{\s*Online Place Summary", text, re.I):
        return "yer"
    return "diger"


SCHEMA = """
CREATE TABLE sayfa (id INTEGER PRIMARY KEY, baslik TEXT UNIQUE, ad TEXT, ns INTEGER, tur TEXT, metin TEXT, veri TEXT);
CREATE INDEX sayfa_ad ON sayfa(ad COLLATE NOCASE);
CREATE TABLE yonlendirme (kaynak TEXT PRIMARY KEY, hedef TEXT);
CREATE TABLE bilgi (anahtar TEXT PRIMARY KEY, deger TEXT);
CREATE VIRTUAL TABLE ara USING fts5(ad, metin, content='sayfa', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
"""

TEXT_LIMIT = {"gorev": 20000, "lore": 6000, "npc": 2500, "yer": 5000, "diger": 2000}


def build_from_dump(dump: Path, db_path: Path, progress: Callable[[str], None] | None = None) -> dict:
    """Dökümü akış hâlinde okur (açılmış 1+ GB dosya diske yazılmaz) ve yeni veritabanını atomik koyar."""
    progress = progress or (lambda s: None)
    tmp = db_path.with_suffix(".yeni")
    if tmp.exists():
        tmp.unlink()
    db = sqlite3.connect(str(tmp))
    db.executescript(SCHEMA)
    counts = {"gorev": 0, "lore": 0, "npc": 0, "yer": 0, "diger": 0, "yonlendirme": 0}
    rows, redirects = [], []
    started = time.monotonic()
    with bz2.open(dump, "rb") as f:
        ctx = ET.iterparse(f, events=("end",))
        for _, el in ctx:
            tag = el.tag.rsplit("}", 1)[-1]
            if tag != "page":
                continue
            ns_el = el.find("./{*}ns")
            ns = int(ns_el.text) if ns_el is not None and ns_el.text else -1
            if ns in NS_NAMES:
                title = el.findtext("./{*}title") or ""
                redir = el.find("./{*}redirect")
                text = el.findtext("./{*}revision/{*}text") or ""
                if redir is not None:
                    redirects.append((title, redir.get("title") or ""))
                    counts["yonlendirme"] += 1
                elif text and "/" not in title.split(":", 1)[-1]:
                    kind = _kind(ns, text)
                    data = parse_quest(text) if kind == "gorev" else None
                    if kind == "gorev" and data:
                        parts = [data["aciklama"], data["gunluk"], " ".join(data["hizli"])]
                        parts += [s["gunluk"] + " " + " ".join(s["hedefler"]) for s in data["asamalar"]]
                        parts += [b["metin"] for b in data["bolumler"]]
                        plain = "\n".join(p for p in parts if p)
                    else:
                        plain = wiki_to_text(text)
                    plain = plain[:TEXT_LIMIT[kind]]
                    if plain.strip():
                        name = title.split(":", 1)[-1]
                        rows.append((title, name, ns, kind, plain, json.dumps(data, ensure_ascii=False) if data else None))
                        counts[kind] += 1
                if len(rows) >= 2000:
                    db.executemany("INSERT OR REPLACE INTO sayfa (baslik, ad, ns, tur, metin, veri) VALUES (?,?,?,?,?,?)", rows)
                    rows.clear()
                    total = sum(v for k, v in counts.items() if k != "yonlendirme")
                    progress(f"İşleniyor: {total} sayfa ({counts['gorev']} görev), {time.monotonic() - started:.0f} sn")
            el.clear()
    if rows:
        db.executemany("INSERT OR REPLACE INTO sayfa (baslik, ad, ns, tur, metin, veri) VALUES (?,?,?,?,?,?)", rows)
    db.executemany("INSERT OR REPLACE INTO yonlendirme VALUES (?,?)", redirects)
    progress("Arama dizini kuruluyor…")
    db.execute("INSERT INTO ara(ara) VALUES('rebuild')")
    info = {"dokum": dump.name, "kurulum": time.strftime("%Y-%m-%d %H:%M"), **{k: str(v) for k, v in counts.items()}}
    db.executemany("INSERT OR REPLACE INTO bilgi VALUES (?,?)", list(info.items()))
    db.commit()
    db.close()
    os.replace(tmp, db_path)
    progress(f"Hazır: {counts['gorev']} görev, {counts['lore']} lore, {counts['npc']} NPC, {counts['yer']} yer")
    return counts


# ---------------------------------------------------------------- sorgular

def _norm(s: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^\w\s]", " ", (s or "").lower())).strip()


def _sim(a: str, b: str) -> float:
    a, b = _norm(a), _norm(b)
    if not a or not b:
        return 0.0
    if a == b:
        return 1.0
    return difflib.SequenceMatcher(None, a, b).ratio()


EN_STOP = {"the", "and", "should", "with", "from", "this", "that", "have", "need", "will", "into", "them", "they",
            "there", "then", "what", "when", "where", "about", "after", "before", "talk", "speak", "must", "here",
            "some", "more", "also", "been", "were", "your", "you", "for", "can", "now", "him", "her", "his", "its"}


def _best_section(sections: list[dict], text: str, stage_idx: int = 0, n_stages: int = 1) -> dict | None:
    """Aşamaya en uygun ayrıntılı anlatım bölümü.

    Anlatım bölümleri ve aşamalar kronolojiktir: beklenen bölüm aşamanın sırasından kestirilir ve
    ondan çok ilerideki bölümler (spoiler) aday olmaz. Örtüşme yoksa None.
    """
    if not sections:
        return None
    words = {w[:6] for w in _norm(text).split() if len(w) >= 3 and w not in EN_STOP}
    expected = min(len(sections) - 1, int(stage_idx * len(sections) / max(1, n_stages)))
    best, best_score = None, 0.0
    for i, b in enumerate(sections[: expected + 2]):
        body = {w[:6] for w in _norm(b["metin"]).split()}
        overlap = len(words & body)
        if not overlap:
            continue
        score = overlap - 0.75 * abs(i - expected)
        if score > best_score:
            best, best_score = b, score
    return best


TR_STOP = {"ne", "nasıl", "nasil", "neden", "nerede", "kim", "hangi", "bu", "şu", "bir", "ve", "ile", "için", "mi", "mı",
           "mu", "mü", "de", "da", "ben", "sen", "bana", "beni", "görev", "görevi", "görevinde", "feride", "the", "and",
           "what", "where", "who", "how", "kalmıştım", "yapmalıyım", "anlat", "nedir", "hakkında"}


class KnowledgeBase:
    def __init__(self, db_path: Path):
        self.path = Path(db_path)
        self.lock = threading.Lock()
        self.db: sqlite3.Connection | None = None
        self.opened_mtime = None

    def _conn(self) -> sqlite3.Connection | None:
        if not self.path.is_file():
            return None
        mtime = self.path.stat().st_mtime
        if self.db is None or mtime != self.opened_mtime:
            if self.db is not None:
                self.db.close()
            self.db = sqlite3.connect(f"file:{self.path}?mode=ro", uri=True, check_same_thread=False)
            self.opened_mtime = mtime
        return self.db

    def available(self) -> bool:
        return self.path.is_file()

    def stats(self) -> dict:
        with self.lock:
            db = self._conn()
            if not db:
                return {"hazir": False}
            info = dict(db.execute("SELECT anahtar, deger FROM bilgi").fetchall())
        return {"hazir": True, **info}

    def _row(self, title: str):
        db = self._conn()
        if not db:
            return None
        for t in (title, f"Online:{title}", f"Lore:{title}"):
            row = db.execute("SELECT baslik, tur, metin, veri FROM sayfa WHERE baslik = ? COLLATE NOCASE", (t,)).fetchone()
            if row:
                return row
            red = db.execute("SELECT hedef FROM yonlendirme WHERE kaynak = ? COLLATE NOCASE", (t,)).fetchone()
            if red:
                row = db.execute("SELECT baslik, tur, metin, veri FROM sayfa WHERE baslik = ? COLLATE NOCASE",
                                 (red[0].split("#")[0],)).fetchone()
                if row:
                    return row
        return None

    def page(self, title: str) -> dict | None:
        with self.lock:
            row = self._row(title)
        if not row:
            return None
        return {"baslik": row[0], "tur": row[1], "metin": row[2], "veri": json.loads(row[3]) if row[3] else None}

    def quest(self, name: str) -> dict | None:
        with self.lock:
            db = self._conn()
            if not db:
                return None
            row = db.execute("SELECT baslik, veri FROM sayfa WHERE tur='gorev' AND ad = ? COLLATE NOCASE", (name,)).fetchone()
            if not row:
                row = self._row(name)
                if row and row[1] != "gorev":
                    row = None
                elif row:
                    row = (row[0], row[3])
        if not row or not row[1]:
            return None
        q = json.loads(row[1])
        q["baslik"] = row[0]
        return q

    def search(self, query: str, limit: int = 3, kinds: tuple = ()) -> list[dict]:
        words = [w for w in re.findall(r"[A-Za-zÀ-ÿ'][\w'-]{2,}", query or "") if w.lower() not in TR_STOP]
        if not words:
            return []
        fts = " OR ".join('"' + w.replace('"', "") + '"' for w in words[:12])
        sql = "SELECT s.baslik, s.tur, s.metin FROM ara JOIN sayfa s ON s.id = ara.rowid WHERE ara MATCH ?"
        args: list = [fts]
        if kinds:
            sql += f" AND s.tur IN ({','.join('?' * len(kinds))})"
            args += list(kinds)
        sql += " ORDER BY bm25(ara, 8.0, 1.0) LIMIT ?"
        args.append(limit)
        with self.lock:
            db = self._conn()
            if not db:
                return []
            try:
                rows = db.execute(sql, args).fetchall()
            except sqlite3.OperationalError:
                return []
        return [{"baslik": r[0], "tur": r[1], "ozet": r[2][:600]} for r in rows]

    def names_in(self, text: str, limit: int = 2) -> list[dict]:
        """Metinde geçen büyük harfli adları (NPC, yer, lore) sayfa başlıklarıyla eşleştirir."""
        found = []
        seen = set()
        for m in re.finditer(r"(?:[A-Z][\w'-]+(?:\s+(?:of|the|de|al|at|in)\s+|\s+)?){1,4}", text or ""):
            phrase = m.group(0).strip()
            if len(phrase) < 4 or phrase.lower() in TR_STOP or phrase in seen:
                continue
            seen.add(phrase)
            p = self.page(phrase)
            if p and p["tur"] in ("npc", "yer", "lore", "gorev", "diger"):
                found.append(p)
            if len(found) >= limit:
                break
        return found

    def quest_guide(self, game_quest: dict, next_count: int = 3) -> str | None:
        """Oyundaki görevi UESP aşamalarıyla eşleştirip kısa rehber metni üretir."""
        name = game_quest.get("name") or ""
        q = self.quest(name)
        if not q:
            return None
        step = game_quest.get("step") or ""
        conds = [c.get("t", "") for st in game_quest.get("steps") or [] for c in st.get("c") or []]
        best, best_i = 0.0, -1
        for i, st in enumerate(q.get("asamalar") or []):
            score = _sim(st.get("gunluk", ""), step)
            for obj in st.get("hedefler") or []:
                for c in conds:
                    score = max(score, _sim(re.sub(r"[:\s]*\d+\s*/\s*\d+$", "", c), obj))
            if score > best:
                best, best_i = score, i
        lines = [f"[REHBER — UESP: \"{q['baslik'].split(':', 1)[-1]}\"]"]
        meta = [f"bölge: {q['bolge']}" if q.get("bolge") else "", f"yer: {q['yer']}" if q.get("yer") else "",
                f"veren: {q['veren']}" if q.get("veren") else ""]
        if any(meta):
            lines.append(" · ".join(x for x in meta if x))
        if q.get("hizli"):
            lines.append("Hızlı yol: " + " ".join(f"{i}) {s}" for i, s in enumerate(q["hizli"][:8], 1)))
        stages = q.get("asamalar") or []
        if stages and best >= 0.55:
            cur = stages[best_i]
            lines.append(f"Şu anki aşama ({best_i + 1}/{len(stages)}): {cur['gunluk'][:240]}" +
                         (f" → hedef: {', '.join(cur['hedefler'])}" if cur.get("hedefler") else ""))
            nxt = stages[best_i + 1: best_i + 1 + next_count]
            if nxt:
                lines.append("Sıradaki aşamalar: " + " → ".join(
                    f"({best_i + 2 + k}) " + (", ".join(s['hedefler']) or s['gunluk'][:80]) for k, s in enumerate(nxt)))
            sec = _best_section(q.get("bolumler") or [], cur["gunluk"] + " " + " ".join(cur.get("hedefler") or []),
                                best_i, len(stages))
            if sec:
                lines.append(f"Ayrıntı ({sec['baslik']}): {sec['metin'][:600]}")
        elif stages:
            lines.append("Aşamalar: " + " → ".join(", ".join(s["hedefler"]) or s["gunluk"][:60] for s in stages[:6]))
        if q.get("sonraki"):
            lines.append(f"Sonraki görev: {q['sonraki']}")
        return "\n".join(lines)
