"""ESO SavedVariables dosyası okuyucu.

Dosya Lua kodu gibi görünür ama burada ÇALIŞTIRILMAZ: yalnızca tablo kurucularını (sabit değerler)
tanıyan küçük, güvenli bir ayrıştırıcıdır. Fonksiyon çağrısı vb. görürse hata verir.
"""
from __future__ import annotations

import re

_NUM = re.compile(r"-?(?:0[xX][0-9a-fA-F]+|(?:\d+\.?\d*|\.\d+)(?:[eE][+-]?\d+)?)")
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
_ESC = {"a": "\a", "b": "\b", "f": "\f", "n": "\n", "r": "\r", "t": "\t", "v": "\v",
        "\\": "\\", '"': '"', "'": "'", "\n": "\n"}


class LuaParseError(ValueError):
    pass


class _Parser:
    def __init__(self, text: str):
        self.s = text
        self.i = 0
        self.n = len(text)

    def error(self, msg):
        line = self.s.count("\n", 0, self.i) + 1
        raise LuaParseError(f"{msg} (satır {line})")

    def skip(self):
        s, n = self.s, self.n
        while self.i < n:
            c = s[self.i]
            if c in " \t\r\n﻿":
                self.i += 1
            elif s.startswith("--", self.i):
                if s.startswith("--[", self.i):
                    m = re.match(r"--\[(=*)\[", s[self.i:])
                    if m:
                        end = s.find("]" + m.group(1) + "]", self.i)
                        self.i = n if end < 0 else end + len(m.group(1)) + 2
                        continue
                end = s.find("\n", self.i)
                self.i = n if end < 0 else end + 1
            else:
                break

    def peek(self):
        self.skip()
        return self.s[self.i] if self.i < self.n else ""

    def expect(self, ch):
        if self.peek() != ch:
            self.error(f"'{ch}' bekleniyordu")
        self.i += 1

    def parse_file(self) -> dict:
        out = {}
        while True:
            self.skip()
            if self.i >= self.n:
                return out
            m = _NAME.match(self.s, self.i)
            if not m:
                self.error("değişken adı bekleniyordu")
            self.i = m.end()
            self.expect("=")
            out[m.group(0)] = self.value()

    def value(self):
        c = self.peek()
        if c == "{":
            return self.table()
        if c in "\"'":
            return self.string(c)
        if c == "[" and self.s.startswith(("[[", "[="), self.i):
            return self.long_string()
        m = _NUM.match(self.s, self.i)
        if m:
            self.i = m.end()
            t = m.group(0)
            if "x" in t or "X" in t:
                return int(t, 16)
            if re.fullmatch(r"-?\d+", t):
                return int(t)
            return float(t)
        m = _NAME.match(self.s, self.i)
        if m:
            word = m.group(0)
            if word in ("true", "false", "nil"):
                self.i = m.end()
                return {"true": True, "false": False, "nil": None}[word]
        self.error("değer bekleniyordu")

    def string(self, quote):
        s = self.s
        self.i += 1
        buf = []
        while True:
            if self.i >= self.n:
                self.error("kapanmamış metin")
            c = s[self.i]
            if c == quote:
                self.i += 1
                return "".join(buf)
            if c == "\n":
                self.error("metin içinde satır sonu")
            if c == "\\":
                self.i += 1
                e = s[self.i] if self.i < self.n else ""
                if e in _ESC:
                    buf.append(_ESC[e])
                    self.i += 1
                elif e.isdigit():
                    m = re.match(r"\d{1,3}", s[self.i:])
                    buf.append(chr(int(m.group(0))))
                    self.i += len(m.group(0))
                elif e == "x":
                    buf.append(chr(int(s[self.i + 1:self.i + 3], 16)))
                    self.i += 3
                elif e == "z":
                    self.i += 1
                    while self.i < self.n and s[self.i] in " \t\r\n":
                        self.i += 1
                else:
                    self.error("geçersiz kaçış dizisi")
            else:
                buf.append(c)
                self.i += 1

    def long_string(self):
        m = re.match(r"\[(=*)\[", self.s[self.i:])
        if not m:
            self.error("uzun metin")
        close = "]" + m.group(1) + "]"
        start = self.i + m.end()
        end = self.s.find(close, start)
        if end < 0:
            self.error("kapanmamış uzun metin")
        self.i = end + len(close)
        text = self.s[start:end]
        return text[1:] if text.startswith("\n") else text

    def table(self):
        self.expect("{")
        d = {}
        auto = 1
        while True:
            c = self.peek()
            if c == "}":
                self.i += 1
                break
            if c == "[" and not self.s.startswith(("[[", "[="), self.i):
                self.i += 1
                key = self.value()
                self.expect("]")
                self.expect("=")
                d[key] = self.value()
            else:
                m = _NAME.match(self.s, self.i)
                if m and m.group(0) not in ("true", "false", "nil"):
                    save = self.i
                    self.i = m.end()
                    if self.peek() == "=":
                        self.i += 1
                        d[m.group(0)] = self.value()
                    else:
                        self.i = save
                        d[auto] = self.value()
                        auto += 1
                else:
                    d[auto] = self.value()
                    auto += 1
            c = self.peek()
            if c in ",;":
                self.i += 1
            elif c != "}":
                self.error("',' ya da '}' bekleniyordu")
        return _maybe_list(d)


def _maybe_list(d: dict):
    if d and all(isinstance(k, int) for k in d) and sorted(d) == list(range(1, len(d) + 1)):
        return [d[k] for k in range(1, len(d) + 1)]
    if not d:
        return {}
    return d


def _fix_bytes(obj):
    """ESO metinleri UTF-8 bayttır; latin-1 ile okunan dosyada bunları gerçek karakterlere çevirir."""
    if isinstance(obj, str):
        try:
            return obj.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return obj
    if isinstance(obj, list):
        return [_fix_bytes(v) for v in obj]
    if isinstance(obj, dict):
        return {_fix_bytes(k): _fix_bytes(v) for k, v in obj.items()}
    return obj


def loads(text: str) -> dict:
    return _Parser(text).parse_file()


def load_file(path) -> dict:
    """Dosyayı bayt olarak okur (\\ddd kaçışlarıyla gelen UTF-8 baytları da doğru birleşsin diye)."""
    with open(path, "rb") as f:
        raw = f.read()
    return _fix_bytes(loads(raw.decode("latin-1")))


# ---------------------------------------------------------------- yazıcı (testlerde ESO biçimini taklit eder)

def _lua_str(s: str) -> str:
    out = ['"']
    for ch in s:
        if ch == '"':
            out.append('\\"')
        elif ch == "\\":
            out.append("\\\\")
        elif ch == "\n":
            out.append("\\n")
        elif ch == "\r":
            out.append("\\r")
        elif ord(ch) < 32 or ord(ch) == 127:
            out.append(f"\\{ord(ch):03d}")
        else:
            out.append(ch)
    out.append('"')
    return "".join(out)


def dumps(name: str, value, indent: str = "") -> str:
    """ESO'nun SavedVariables yazım biçimine benzer çıktı (testler için)."""
    def emit(v, ind):
        if isinstance(v, bool):
            return "true" if v else "false"
        if isinstance(v, (int, float)):
            return repr(v) if isinstance(v, float) else str(v)
        if isinstance(v, str):
            return _lua_str(v)
        if v is None:
            return "nil"
        items = list(enumerate(v, 1)) if isinstance(v, list) else list(v.items())
        lines = ["", ind + "{"]
        for k, val in items:
            key = f"[{k}]" if isinstance(k, (int, float)) and not isinstance(k, bool) else f"[{_lua_str(str(k))}]"
            lines.append(f"{ind}    {key} = {emit(val, ind + '    ')},")
        lines.append(ind + "}")
        return "\n".join(lines)
    return f"{name} ={emit(value, indent)}\n"
