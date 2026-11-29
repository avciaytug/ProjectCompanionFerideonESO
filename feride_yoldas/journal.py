"""Hikâye günlüğü: karakter başına konuşmalar, olaylar ve kitaplar (veri/gunluk.sqlite).

Feride "şimdiye kadar neler oldu?" sorusunu buradan yanıtlar; oyun kapalıyken de hatırlar.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS konusma (id INTEGER PRIMARY KEY, karakter TEXT, zaman INTEGER, npc TEXT, tur TEXT,
    metin TEXT, secenekler TEXT, gorev TEXT, UNIQUE(karakter, tur, npc, metin));
CREATE TABLE IF NOT EXISTS olay (id INTEGER PRIMARY KEY, karakter TEXT, zaman INTEGER, tur TEXT, ad TEXT, veri TEXT,
    UNIQUE(karakter, zaman, tur, ad));
CREATE TABLE IF NOT EXISTS kitap (id INTEGER PRIMARY KEY, karakter TEXT, zaman INTEGER, baslik TEXT, metin TEXT,
    UNIQUE(karakter, baslik));
"""


class Journal:
    def __init__(self, path: str | Path):
        self.lock = threading.Lock()
        self.db = sqlite3.connect(str(path), check_same_thread=False)
        self.db.executescript(SCHEMA)
        self.db.commit()

    def add_dialog(self, char: str, d: dict):
        with self.lock:
            self.db.execute(
                "INSERT OR IGNORE INTO konusma (karakter, zaman, npc, tur, metin, secenekler, gorev) VALUES (?,?,?,?,?,?,?)",
                (char, int(d.get("zaman") or time.time()), d.get("npc") or "", d.get("kind") or "",
                 d.get("text") or "", json.dumps([o.get("t") for o in d.get("opts") or []], ensure_ascii=False),
                 d.get("quest") or ""))
            self.db.commit()

    def add_event(self, char: str, e: dict):
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO olay (karakter, zaman, tur, ad, veri) VALUES (?,?,?,?,?)",
                            (char, int(e.get("zaman") or time.time()), e.get("e") or "", e.get("name") or "",
                             json.dumps(e, ensure_ascii=False)))
            self.db.commit()

    def add_book(self, char: str, b: dict):
        with self.lock:
            self.db.execute("INSERT OR IGNORE INTO kitap (karakter, zaman, baslik, metin) VALUES (?,?,?,?)",
                            (char, int(b.get("zaman") or time.time()), b.get("title") or "", b.get("body") or ""))
            self.db.commit()

    def recent_dialogs(self, char: str, limit: int = 12) -> list[dict]:
        with self.lock:
            rows = self.db.execute(
                "SELECT zaman, npc, tur, metin, gorev FROM konusma WHERE karakter=? ORDER BY zaman DESC, id DESC LIMIT ?",
                (char, limit)).fetchall()
        return [{"zaman": r[0], "npc": r[1], "kind": r[2], "text": r[3], "quest": r[4]} for r in reversed(rows)]

    def recent_events(self, char: str, limit: int = 30) -> list[dict]:
        with self.lock:
            rows = self.db.execute("SELECT zaman, tur, ad FROM olay WHERE karakter=? ORDER BY zaman DESC, id DESC LIMIT ?",
                                   (char, limit)).fetchall()
        return [{"zaman": r[0], "e": r[1], "name": r[2]} for r in reversed(rows)]

    def counts(self, char: str) -> dict:
        with self.lock:
            return {t: self.db.execute(f"SELECT COUNT(*) FROM {t} WHERE karakter=?", (char,)).fetchone()[0]
                    for t in ("konusma", "olay", "kitap")}

    def close(self):
        with self.lock:
            self.db.close()
