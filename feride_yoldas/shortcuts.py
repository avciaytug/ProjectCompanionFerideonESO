"""Masaüstü kısayolları.

* "ESO + Feride": oyunu (varsayılan: Steam) ve Feride'yi birlikte açar. Feride penceresiz çalışır, oyun
  açılınca çeviri modelini hazırlar, oyun kapanınca kendini kapatır. Windows açılışında hiçbir şey başlamaz.
* "Feride Yoldaş": Feride penceresini elle açar (Feride çalışmıyorsa başlatır). Pencere ve oyun kapanınca
  Feride de kapanır.
"""
from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

from .autostart import _ps_quote, pythonw_path

GAME_LINK = "ESO + Feride.lnk"
APP_LINK = "Feride Yoldaş.lnk"
ICON = Path(__file__).with_name("web") / "feride.ico"
ESO_REL = Path("steamapps") / "common" / "Zenimax Online" / "The Elder Scrolls Online" / "game" / "client" / "eso64.exe"


def desktop_dir() -> Path:
    if sys.platform == "win32":
        try:
            import ctypes
            buf = ctypes.create_unicode_buffer(260)
            if ctypes.windll.shell32.SHGetFolderPathW(None, 0x0010, None, 0, buf) == 0:  # CSIDL_DESKTOPDIRECTORY
                return Path(buf.value)
        except (OSError, AttributeError):
            pass
    return Path.home() / "Desktop"


def steam_roots() -> list[Path]:
    roots: list[Path] = []
    if sys.platform == "win32":
        try:
            import winreg
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as k:
                roots.append(Path(winreg.QueryValueEx(k, "SteamPath")[0]))
        except OSError:
            pass
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            roots.append(Path(base) / "Steam")
    return roots


def steam_libraries(roots: list[Path] | None = None) -> list[Path]:
    """Steam kütüphane klasörleri (libraryfolders.vdf'teki ek diskler dahil)."""
    roots = steam_roots() if roots is None else roots
    libs: list[Path] = []
    for r in roots:
        vdf = r / "steamapps" / "libraryfolders.vdf"
        if vdf.is_file():
            for m in re.finditer(r'"path"\s+"([^"]+)"', vdf.read_text(encoding="utf-8", errors="replace")):
                libs.append(Path(m.group(1).replace("\\\\", "\\")))
        libs.append(r)
    out, seen = [], set()
    for p in libs:
        k = str(p).lower()
        if k not in seen:
            seen.add(k)
            out.append(p)
    return out


def find_eso_exe() -> Path | None:
    for lib in steam_libraries():
        exe = lib / ESO_REL
        if exe.is_file():
            return exe
    for base in (os.environ.get("ProgramFiles(x86)"), os.environ.get("ProgramFiles")):
        if base:
            exe = Path(base) / "Zenimax Online" / "The Elder Scrolls Online" / "game" / "client" / "eso64.exe"
            if exe.is_file():
                return exe
    return None


def _make_link(link: Path, target: str, args: str, workdir: Path, icon: str, desc: str):
    script = (
        "$ErrorActionPreference = 'Stop'; "
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut(" + _ps_quote(str(link)) + "); "
        "$s.TargetPath = " + _ps_quote(target) + "; "
        "$s.Arguments = " + _ps_quote(args) + "; "
        "$s.WorkingDirectory = " + _ps_quote(str(workdir)) + "; "
        "$s.IconLocation = " + _ps_quote(icon) + "; "
        "$s.Description = " + _ps_quote(desc) + "; "
        "$s.Save()"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                       text=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0 or not link.is_file():
        detail = ((r.stderr or "") + " " + (r.stdout or "")).strip()[:300]
        raise RuntimeError(f"Kısayol oluşturulamadı: {link.name} (kod {r.returncode}): {detail or 'çıktı yok'}")
    return link


def create_desktop(app_root: Path, folder: Path | None = None, python: str | None = None) -> list[Path]:
    if sys.platform != "win32":
        raise RuntimeError("Yalnızca Windows")
    folder = folder or desktop_dir()
    folder.mkdir(parents=True, exist_ok=True)
    pyw = pythonw_path(python)
    eso = find_eso_exe()
    feride_icon = f"{ICON},0" if ICON.is_file() else f"{pyw},0"
    links = [
        _make_link(folder / GAME_LINK, pyw, "-m feride_yoldas baslat --pencere-yok --oyunla --oyunu-ac", app_root,
                   f"{eso},0" if eso else feride_icon,
                   "ESO'yu Feride ile başlatır: Türkçe altyazı ve sohbet oyunla birlikte açılır, oyunla kapanır"),
        _make_link(folder / APP_LINK, pyw, "-m feride_yoldas baslat --oyunla", app_root, feride_icon,
                   "Feride Yoldaş penceresini açar (ESO için Türkçe yol arkadaşı)"),
    ]
    return links


def remove_desktop(folder: Path | None = None) -> int:
    folder = folder or desktop_dir()
    n = 0
    for name in (GAME_LINK, APP_LINK):
        p = folder / name
        if p.is_file():
            p.unlink()
            n += 1
    return n
