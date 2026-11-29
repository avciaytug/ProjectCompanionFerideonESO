"""Windows panosuna metin yazma (oyun içi panele Ctrl+V ile yapıştırmak için)."""
from __future__ import annotations

import ctypes
import re
import sys
import time

# Oyun içi panel yapıştırılan metni bu önekle Feride yanıtı olarak tanır (src/Panel.lua: ANSWER_PREFIX).
ANSWER_PREFIX = "Feride » "


def for_game(text: str, limit: int = 3800) -> str:
    """Tek satırlık, önekli metin (oyundaki tek satırlık kutuya yapıştırılır)."""
    t = re.sub(r"[*_`#]+", "", text or "")
    t = re.sub(r"\s*\n+\s*", " ", t).strip()
    if len(t) > limit:
        t = t[: limit - 1].rstrip() + "…"
    return ANSWER_PREFIX + t


def set_text(text: str) -> bool:
    if sys.platform != "win32":
        return False
    from ctypes import wintypes as W

    user32 = ctypes.WinDLL("user32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    user32.OpenClipboard.argtypes = [W.HWND]
    user32.OpenClipboard.restype = W.BOOL
    user32.EmptyClipboard.restype = W.BOOL
    user32.SetClipboardData.argtypes = [W.UINT, W.HANDLE]
    user32.SetClipboardData.restype = W.HANDLE
    user32.CloseClipboard.restype = W.BOOL
    kernel32.GlobalAlloc.argtypes = [W.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = W.HGLOBAL
    kernel32.GlobalLock.argtypes = [W.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [W.HGLOBAL]
    kernel32.GlobalFree.argtypes = [W.HGLOBAL]
    CF_UNICODETEXT, GMEM_MOVEABLE = 13, 0x0002

    data = (text + "\0").encode("utf-16-le")
    for _ in range(20):
        if user32.OpenClipboard(None):
            break
        time.sleep(0.05)
    else:
        return False
    try:
        user32.EmptyClipboard()
        h = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(data))
        if not h:
            return False
        p = kernel32.GlobalLock(h)
        ctypes.memmove(p, data, len(data))
        kernel32.GlobalUnlock(h)
        if not user32.SetClipboardData(CF_UNICODETEXT, h):
            kernel32.GlobalFree(h)
            return False
        return True
    finally:
        user32.CloseClipboard()
