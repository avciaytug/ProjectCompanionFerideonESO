"""ESO klasörünü bulma ve eklentiyi kurma (kullanıcı onayıyla)."""
from __future__ import annotations

import ctypes
import os
import shutil
import sys
import time
from pathlib import Path

from .config import ADDON_SOURCE, data_dir
from .luagen import VERI_DOSYASI

ADDON_NAME = "FerideYoldas"
OLD_ADDON_NAME = "FerIDEAssistant"


def _known_documents() -> Path | None:
    if sys.platform != "win32":
        return None
    try:
        from ctypes import wintypes

        class GUID(ctypes.Structure):
            _fields_ = [("a", wintypes.DWORD), ("b", wintypes.WORD), ("c", wintypes.WORD), ("d", ctypes.c_ubyte * 8)]

        # FOLDERID_Documents {FDD39AD0-238F-46AF-ADB4-6C85480369C7}
        fid = GUID(0xFDD39AD0, 0x238F, 0x46AF, (ctypes.c_ubyte * 8)(0xAD, 0xB4, 0x6C, 0x85, 0x48, 0x03, 0x69, 0xC7))
        out = ctypes.c_wchar_p()
        shell32 = ctypes.windll.shell32
        if shell32.SHGetKnownFolderPath(ctypes.byref(fid), 0, None, ctypes.byref(out)) == 0:
            path = out.value
            ctypes.windll.ole32.CoTaskMemFree(out)
            return Path(path)
    except (OSError, AttributeError):
        pass
    return None


def candidate_live_dirs() -> list[Path]:
    docs = []
    k = _known_documents()
    if k:
        docs.append(k)
    home = Path.home()
    docs += [home / "Documents", home / "Belgeler"]
    for env in ("OneDrive", "OneDriveConsumer", "OneDriveCommercial"):
        if os.environ.get(env):
            docs += [Path(os.environ[env]) / "Documents", Path(os.environ[env]) / "Belgeler"]
    out, seen = [], set()
    for d in docs:
        for sub in ("live", "liveeu"):
            p = d / "Elder Scrolls Online" / sub
            key = str(p).lower()
            if key not in seen:
                seen.add(key)
                out.append(p)
    return out


def find_live_dir(configured: str = "") -> Path | None:
    """ESO "live" klasörü: ayardaki yol, yoksa FERIDE_YOLDAS_ESO_LIVE ortam değişkeni, o da yoksa Belgeler'de arama.
    Ayarlanmış yol yoksa (klasör değilse) None: başka bir yere düşülmez."""
    configured = configured or os.environ.get("FERIDE_YOLDAS_ESO_LIVE", "")
    if configured:
        p = Path(configured)
        return p if p.is_dir() else None
    for p in candidate_live_dirs():
        if (p / "AddOns").is_dir() or (p / "SavedVariables").is_dir():
            return p
    return None


def addon_target(live: Path) -> Path:
    return live / "AddOns" / ADDON_NAME


def savedvars_file(live: Path) -> Path:
    return live / "SavedVariables" / f"{ADDON_NAME}.lua"


def installed_version(live: Path) -> str | None:
    manifest = addon_target(live) / f"{ADDON_NAME}.txt"
    if not manifest.is_file():
        return None
    for line in manifest.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.startswith("## Version:"):
            return line.split(":", 1)[1].strip()
    return "?"


def eso_running() -> bool:
    from . import capture
    return capture.find_eso_window() is not None


def install(live: Path) -> Path:
    """Eklentiyi AddOns klasörüne kopyalar. Var olan kurulum önce veri/yedek altına yedeklenir;
    üretilmiş çeviri dosyası (FerideYoldas_Veri.lua) korunur."""
    target = addon_target(live)
    (live / "AddOns").mkdir(parents=True, exist_ok=True)
    keep_veri = None
    if target.exists():
        backup = data_dir() / "yedek" / f"{ADDON_NAME}-{time.strftime('%Y%m%d-%H%M%S')}"
        backup.parent.mkdir(parents=True, exist_ok=True)
        shutil.copytree(target, backup)
        veri = target / VERI_DOSYASI
        if veri.is_file():
            keep_veri = veri.read_bytes()
        shutil.rmtree(target)
    shutil.copytree(ADDON_SOURCE, target)
    if keep_veri is not None:
        (target / VERI_DOSYASI).write_bytes(keep_veri)
    return target


def move_old_addon(live: Path) -> Path | None:
    """Eski, çalışmayan FerIDEAssistant eklentisini silmeden veri/yedek altına taşır."""
    old = live / "AddOns" / OLD_ADDON_NAME
    if not old.is_dir():
        return None
    dest = data_dir() / "yedek" / f"{OLD_ADDON_NAME}-{time.strftime('%Y%m%d-%H%M%S')}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(old), str(dest))
    return dest
