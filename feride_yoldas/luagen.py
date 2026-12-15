"""Oyun içine Türkçe getiren veri dosyasını (FerideYoldas_Veri.lua) üretir.

Dosya yalnızca bir Lua tablo kurucusudur; metinler kaçışlanır, kod üretilmez.
Oyun bu dosyayı açılışta ve /reloadui sırasında okur.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

from .hashing import lua_hash

VERI_DOSYASI = "FerideYoldas_Veri.lua"


def lua_string(s: str) -> str:
    out = ['"']
    for ch in s:
        o = ord(ch)
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ch == "\t":
            out.append("\\t")
        elif o < 32 or o == 127:
            out.append(f"\\{o:03d}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def build_veri(translations: dict[str, str], tips: dict[str, str] | None = None, created: str = "",
               templates: dict[str, str] | None = None) -> str:
    """translations: ingilizce metin -> türkçe; tips: görev adı -> Feride ipucu;
    templates: yetenek/eşya kalıbı (sayılar {1}, {2}...) -> türkçe kalıp."""
    lines = [
        "-- Bu dosyayi masaustundeki Feride Yoldas uygulamasi yeniden yazar (elle duzenlemeyin).",
        "-- Oyun bu dosyayi yalnizca acilista ve /reloadui sirasinda okur.",
        "FerideYoldas_Veri = {",
        "    surum = 1,",
        f"    olusturma = {lua_string(created)},",
        "    ceviri = {",
    ]
    for en, tr in sorted(translations.items(), key=lambda kv: lua_hash(kv[0])):
        if en and tr:
            lines.append(f"        [{lua_string(lua_hash(en))}] = {lua_string(tr)},")
    lines.append("    },")
    lines.append("    ipucu = {")
    for name, tip in sorted((tips or {}).items(), key=lambda kv: lua_hash(kv[0])):
        if name and tip:
            lines.append(f"        [{lua_string(lua_hash(name))}] = {lua_string(tip)},")
    lines.append("    },")
    lines.append("    kalip = {")
    for tpl, tr in sorted((templates or {}).items(), key=lambda kv: lua_hash(kv[0])):
        if tpl and tr:
            lines.append(f"        [{lua_string(lua_hash(tpl))}] = {lua_string(tr)},")
    lines.append("    },")
    lines.append("}")
    return "\n".join(lines) + "\n"


def write_veri(addon_dir: str | os.PathLike, translations: dict[str, str], tips: dict[str, str] | None = None,
               created: str = "", templates: dict[str, str] | None = None) -> Path:
    """Eklenti klasörüne atomik olarak yazar (yarım dosya oyuna hiç görünmez)."""
    addon_dir = Path(addon_dir)
    target = addon_dir / VERI_DOSYASI
    text = build_veri(translations, tips, created, templates)
    fd, tmp = tempfile.mkstemp(prefix=".veri-", suffix=".tmp", dir=str(addon_dir))
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as f:
            f.write(text)
        os.replace(tmp, target)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return target
