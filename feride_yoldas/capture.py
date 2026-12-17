"""ESO penceresinin sol üst köşesindeki veri şeridini ekrandan okur (yalnızca Windows).

İki yol:
  * ekran: şerit görünürken ekran DC'sinden küçük bölge BitBlt (çok hızlı)
  * pencere: başka pencere şeridin üstündeyse PrintWindow(PW_RENDERFULLCONTENT) — OBS'nin pencere
    yakalaması gibi; oyunun belleğine dokunmaz, oyuna hiçbir girdi göndermez.
"""
from __future__ import annotations

import ctypes
import sys
import time
from ctypes import wintypes as W

IS_WINDOWS = sys.platform == "win32"
ESO_CLASS = "EsoClientWndClass"
ESO_TITLE = "Elder Scrolls Online"

if IS_WINDOWS:
    user32 = ctypes.WinDLL("user32", use_last_error=True)
    gdi32 = ctypes.WinDLL("gdi32", use_last_error=True)

    try:  # fiziksel piksel koordinatları için (Edge/Tk penceresi açılmadan önce)
        user32.SetProcessDpiAwarenessContext.restype = W.BOOL
        user32.SetProcessDpiAwarenessContext.argtypes = [ctypes.c_void_p]
        user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
    except (AttributeError, OSError):
        pass

    HDC, HWND, HGDIOBJ = W.HDC, W.HWND, W.HGDIOBJ
    user32.FindWindowW.restype = HWND
    user32.FindWindowW.argtypes = [W.LPCWSTR, W.LPCWSTR]
    user32.GetDC.restype = HDC
    user32.GetDC.argtypes = [HWND]
    user32.ReleaseDC.restype = ctypes.c_int
    user32.ReleaseDC.argtypes = [HWND, HDC]
    user32.GetClientRect.argtypes = [HWND, ctypes.POINTER(W.RECT)]
    user32.ClientToScreen.argtypes = [HWND, ctypes.POINTER(W.POINT)]
    user32.IsIconic.argtypes = [HWND]
    user32.IsWindow.argtypes = [HWND]
    user32.IsWindowVisible.argtypes = [HWND]
    user32.PrintWindow.restype = W.BOOL
    user32.PrintWindow.argtypes = [HWND, HDC, W.UINT]
    user32.WindowFromPoint.restype = HWND
    user32.WindowFromPoint.argtypes = [W.POINT]
    user32.GetAncestor.restype = HWND
    user32.GetAncestor.argtypes = [HWND, W.UINT]
    user32.GetForegroundWindow.restype = HWND
    gdi32.CreateCompatibleDC.restype = HDC
    gdi32.CreateCompatibleDC.argtypes = [HDC]
    gdi32.DeleteDC.argtypes = [HDC]
    gdi32.SelectObject.restype = HGDIOBJ
    gdi32.SelectObject.argtypes = [HDC, HGDIOBJ]
    gdi32.DeleteObject.argtypes = [HGDIOBJ]
    gdi32.BitBlt.restype = W.BOOL
    gdi32.BitBlt.argtypes = [HDC, ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int, HDC, ctypes.c_int,
                             ctypes.c_int, W.DWORD]
    gdi32.CreateDIBSection.restype = W.HBITMAP
    gdi32.CreateDIBSection.argtypes = [HDC, ctypes.c_void_p, W.UINT, ctypes.POINTER(ctypes.c_void_p), W.HANDLE,
                                       W.DWORD]

SRCCOPY = 0x00CC0020
PW_CLIENTONLY = 1
PW_RENDERFULLCONTENT = 2
GA_ROOT = 2


class _BMI(ctypes.Structure):
    _fields_ = [("biSize", W.DWORD), ("biWidth", W.LONG), ("biHeight", W.LONG), ("biPlanes", W.WORD),
                ("biBitCount", W.WORD), ("biCompression", W.DWORD), ("biSizeImage", W.DWORD),
                ("biXPelsPerMeter", W.LONG), ("biYPelsPerMeter", W.LONG), ("biClrUsed", W.DWORD),
                ("biClrImportant", W.DWORD)]


def find_eso_window() -> int | None:
    if not IS_WINDOWS:
        return None
    hwnd = user32.FindWindowW(ESO_CLASS, None) or user32.FindWindowW(None, ESO_TITLE)
    return hwnd or None


# Steam'den açılışta sıra: zosSteamStarter -> ZOS başlatıcısı (yama, giriş) -> eso64 (oyun penceresi sonra gelir)
ESO_PROCESSES = frozenset({"eso64.exe", "eso.exe", "bethesda.net_launcher.exe", "zossteamstarter.exe"})


class _PROCESSENTRY32W(ctypes.Structure):
    _fields_ = [("dwSize", W.DWORD), ("cntUsage", W.DWORD), ("th32ProcessID", W.DWORD),
                ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", W.DWORD), ("cntThreads", W.DWORD),
                ("th32ParentProcessID", W.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", W.DWORD),
                ("szExeFile", ctypes.c_wchar * 260)]


def process_names() -> set[str]:
    """Çalışan süreçlerin dosya adları (küçük harf), Görev Yöneticisi'nin listesi gibi.
    Yalnızca ad okunur: hiçbir sürecin belleğine dokunulmaz."""
    if not IS_WINDOWS:
        return set()
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateToolhelp32Snapshot.restype = W.HANDLE
    k32.CreateToolhelp32Snapshot.argtypes = [W.DWORD, W.DWORD]
    k32.Process32FirstW.argtypes = [W.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    k32.Process32NextW.argtypes = [W.HANDLE, ctypes.POINTER(_PROCESSENTRY32W)]
    k32.CloseHandle.argtypes = [W.HANDLE]
    snap = k32.CreateToolhelp32Snapshot(0x2, 0)  # TH32CS_SNAPPROCESS
    if not snap or snap == W.HANDLE(-1).value:
        return set()
    names: set[str] = set()
    try:
        entry = _PROCESSENTRY32W()
        entry.dwSize = ctypes.sizeof(entry)
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            names.add(entry.szExeFile.lower())
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    return names


def eso_processes_running() -> bool:
    """ESO başlatıcısı ya da oyun süreci çalışıyor mu (pencere henüz yokken de: yama, giriş, yükleme)."""
    return bool(process_names() & ESO_PROCESSES)


def client_rect(hwnd) -> tuple[int, int, int, int] | None:
    """İstemci alanının ekran konumu ve boyu (fiziksel piksel)."""
    rc = W.RECT()
    if not user32.GetClientRect(hwnd, ctypes.byref(rc)):
        return None
    pt = W.POINT(0, 0)
    if not user32.ClientToScreen(hwnd, ctypes.byref(pt)):
        return None
    return pt.x, pt.y, rc.right - rc.left, rc.bottom - rc.top


GA_ROOTOWNER = 3


def is_minimized(hwnd) -> bool:
    return bool(user32.IsIconic(hwnd))


def is_foreground(hwnd) -> bool:
    return user32.GetForegroundWindow() == hwnd


def eso_in_foreground() -> bool:
    """Oyun penceresi önde mi (oyuncu oynuyor). Simge durumunda ya da başka pencere öndeyse False.
    Yalnızca pencere tutamaçlarına bakılır; oyunun belleğine dokunulmaz."""
    if not IS_WINDOWS:
        return False
    hwnd = find_eso_window()
    if not hwnd or is_minimized(hwnd):
        return False
    fg = user32.GetForegroundWindow()
    if not fg:
        return False
    return fg == hwnd or user32.GetAncestor(fg, GA_ROOTOWNER) == hwnd


def region_unobstructed(hwnd, x: int, y: int, w: int, h: int) -> bool:
    """Bölgenin köşeleri ve ortası ESO penceresine mi ait (üstünde başka pencere yok mu)?"""
    points = [(x + 1, y + 1), (x + w - 2, y + 1), (x + 1, y + h - 2), (x + w - 2, y + h - 2), (x + w // 2, y + h // 2)]
    for px, py in points:
        hit = user32.WindowFromPoint(W.POINT(px, py))
        if not hit:
            return False
        root = user32.GetAncestor(hit, GA_ROOT)
        if root != hwnd:
            return False
    return True


class Grabber:
    """Tek bir bellek DC'si + DIB yeniden kullanılır (her yakalamada ayırma yok)."""

    def __init__(self):
        self.w = self.h = 0
        self.mdc = None
        self.hbm = None
        self.bits = ctypes.c_void_p()
        self.last_ms = 0.0

    def _ensure(self, w: int, h: int):
        if self.mdc and (w, h) == (self.w, self.h):
            return
        self.close()
        sdc = user32.GetDC(None)
        try:
            self.mdc = gdi32.CreateCompatibleDC(sdc)
        finally:
            user32.ReleaseDC(None, sdc)
        bmi = _BMI(ctypes.sizeof(_BMI), w, -h, 1, 32, 0, 0, 0, 0, 0, 0)
        self.bits = ctypes.c_void_p()
        self.hbm = gdi32.CreateDIBSection(self.mdc, ctypes.byref(bmi), 0, ctypes.byref(self.bits), None, 0)
        if not self.hbm:
            raise OSError("CreateDIBSection başarısız")
        gdi32.SelectObject(self.mdc, self.hbm)
        self.w, self.h = w, h

    def grab_screen(self, x: int, y: int, w: int, h: int) -> bytes:
        self._ensure(w, h)
        t = time.perf_counter()
        sdc = user32.GetDC(None)
        try:
            ok = gdi32.BitBlt(self.mdc, 0, 0, w, h, sdc, x, y, SRCCOPY)
        finally:
            user32.ReleaseDC(None, sdc)
        self.last_ms = (time.perf_counter() - t) * 1000
        if not ok:
            raise OSError("BitBlt başarısız")
        return ctypes.string_at(self.bits, w * h * 4)

    def grab_window(self, hwnd, w: int, h: int) -> bytes:
        """PrintWindow: istemci alanının sol üstü (w x h) bitmap'e çizilir."""
        self._ensure(w, h)
        t = time.perf_counter()
        ok = user32.PrintWindow(hwnd, self.mdc, PW_CLIENTONLY | PW_RENDERFULLCONTENT)
        self.last_ms = (time.perf_counter() - t) * 1000
        if not ok:
            raise OSError("PrintWindow başarısız")
        return ctypes.string_at(self.bits, w * h * 4)

    def close(self):
        if self.hbm:
            gdi32.DeleteObject(self.hbm)
            self.hbm = None
        if self.mdc:
            gdi32.DeleteDC(self.mdc)
            self.mdc = None
        self.w = self.h = 0
