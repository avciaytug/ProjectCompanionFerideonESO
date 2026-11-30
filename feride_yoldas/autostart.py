"""Windows açılışında Feride'yi arka planda başlatma (Başlangıç klasöründe kısayol).

Feride konsolsuz (pythonw) ve penceresiz açılır; oyunu bekler. ESO açılınca köprü bağlanır, çeviri
modeli hazırlanır, altyazı katmanı devreye girer. Kısayolu silmek ya da Ayarlar'dan kapatmak yeterlidir.
"""
from __future__ import annotations

import os
import subprocess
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


def _ps_quote(s: str) -> str:
    return "'" + s.replace("'", "''") + "'"


def enable(app_root: Path, folder: Path | None = None, python: str | None = None) -> Path:
    """Başlangıç klasörüne kısayol yazar: pythonw -m feride_yoldas baslat --pencere-yok (çalışma klasörü: app_root)."""
    if sys.platform != "win32":
        raise RuntimeError("Yalnızca Windows")
    link = link_path(folder)
    link.parent.mkdir(parents=True, exist_ok=True)
    script = (
        "$ErrorActionPreference = 'Stop'; "
        "$s = (New-Object -ComObject WScript.Shell).CreateShortcut(" + _ps_quote(str(link)) + "); "
        "$s.TargetPath = " + _ps_quote(pythonw_path(python)) + "; "
        "$s.Arguments = '-m feride_yoldas baslat --pencere-yok'; "
        "$s.WorkingDirectory = " + _ps_quote(str(app_root)) + "; "
        "$s.WindowStyle = 7; "
        "$s.Description = 'Feride Yoldas: ESO icin Turkce yol arkadasi (arka planda oyunu bekler)'; "
        "$s.Save()"
    )
    r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script], capture_output=True,
                       text=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if r.returncode != 0 or not link.is_file():
        detail = ((r.stderr or "") + " " + (r.stdout or "")).strip()[:300]
        raise RuntimeError(f"Başlangıç kısayolu oluşturulamadı (kod {r.returncode}): {detail or 'çıktı yok'}")
    return link


def disable(folder: Path | None = None) -> bool:
    link = link_path(folder)
    if link.is_file():
        link.unlink()
        return True
    return False
