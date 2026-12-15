"""Metin anahtarı ve yetenek/eşya kalıpları: eklentideki FY.Hash ve FY.Template (src/Util.lua) ile birebir aynı."""
from __future__ import annotations

import re


def lua_hash(text: str | bytes) -> str:
    data = text.encode("utf-8") if isinstance(text, str) else text
    h1, h2 = 5381, 7
    for b in data:
        h1 = (h1 * 33 + b) % 2147483629
        h2 = (h2 * 131 + b) % 2147483587
    return f"{h1}-{h2}"


# Yetenek ve eşya açıklamalarındaki sayılar karakterin gücüne göre değişir ("Deals 1096 Flame Damage").
# Çeviri bu yüzden sayıları {1}, {2}... yapılmış kalıp üzerinden bir kez yapılır; oyunda sayılar yerine konur.
# Sıra ve kurallar Lua tarafıyla aynı olmalı (testler denetler): önce renk/ikon/bağlantı kodları temizlenir.
_COLOR = re.compile(r"\|c[0-9a-fA-F]{6}")
_TEXTURE = re.compile(r"\|t[^|]*\|t")
_LINK = re.compile(r"\|H[^|]*\|h(.*?)\|h", re.S)
_NUMBER = re.compile(r"[0-9]+(?:[.,][0-9]+)*")
PLACEHOLDER = re.compile(r"\{([0-9]+)\}")


def template(text: str) -> tuple[str, list[str]]:
    """ESO metnini çeviri kalıbına çevirir: (kalıp, sayılar)."""
    s = _COLOR.sub("", text or "")
    s = s.replace("|r", "")
    s = _TEXTURE.sub("", s)
    s = _LINK.sub(r"\1", s)
    s = s.replace("\r\n", "\n").strip(" \t\r\n")
    values: list[str] = []

    def repl(m: re.Match) -> str:
        values.append(m.group(0))
        return "{%d}" % len(values)

    return _NUMBER.sub(repl, s), values


def fill(translated: str, values: list[str] | tuple[str, ...]) -> str:
    """Türkçe kalıbın {n} yerlerine sayıları koyar (eksik sayı boş kalır)."""
    def repl(m: re.Match) -> str:
        i = int(m.group(1))
        return str(values[i - 1]) if 0 < i <= len(values) else ""

    return PLACEHOLDER.sub(repl, translated or "")


def placeholders(text: str) -> set[str]:
    return set(PLACEHOLDER.findall(text or ""))


def placeholders_ok(source_template: str, translated: str) -> bool:
    """Çeviri kalıptaki yer tutucuların hepsini (ve yalnızca onları) içeriyor mu?"""
    return placeholders(source_template) == placeholders(translated)
