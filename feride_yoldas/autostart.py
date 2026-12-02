"""Windows açılışında Feride'yi arka planda başlatma (Başlangıç klasöründe kısayol).

Feride konsolsuz (pythonw) ve penceresiz açılır; oyunu bekler. ESO açılınca köprü bağlanır, çeviri
modeli hazırlanır, altyazı katmanı devreye girer. Kısayolu silmek ya da Ayarlar'dan kapatmak yeterlidir.
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

LINK_NAME = "Feride Yoldaş (arka plan).lnk"


def startup_dir() -> Path:
    appdata = os.environ.get("APPDATA") or str(Path.home() / "AppData" / "Roaming")
    return Path(appdata) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"


def pythonw_path(python: str | None = None) -> str:
    exe = Path(python or sys.executable)
    w = exe.with_name("pythonw.exe")
    return str(w if w.is_file() else exe)


def link_path(folder: Path | None = None) -> Path:
    return (folder or startup_dir()) / LINK_NAME


def is_enabled(folder: Path | None = None) -> bool:
    return link_path(folder).is_file()


def enable(app_root: Path, folder: Path | None = None, python: str | None = None) -> Path:
    """Başlangıç klasörüne kısayol yazar: pythonw -m feride_yoldas baslat --pencere-yok (çalışma klasörü: app_root)."""
    if sys.platform != "win32":
        raise RuntimeError("Yalnızca Windows")
    from . import winlink

    link = link_path(folder)
    link.parent.mkdir(parents=True, exist_ok=True)
    try:
        winlink.create(link, pythonw_path(python), "-m feride_yoldas baslat --pencere-yok", str(app_root),
                       description="Feride Yoldaş: ESO için Türkçe yol arkadaşı (arka planda oyunu bekler)",
                       show_cmd=winlink.SW_SHOWMINNOACTIVE)
    except OSError as e:
        raise RuntimeError(f"Başlangıç kısayolu oluşturulamadı: {e}") from e
    if not link.is_file():
        raise RuntimeError("Başlangıç kısayolu oluşturulamadı")
    return link


def disable(folder: Path | None = None) -> bool:
    link = link_path(folder)
    if link.is_file():
        link.unlink()
        return True
    return False
