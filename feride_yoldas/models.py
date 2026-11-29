"""FerIDE'de kurulu GGUF modelleri: listeleme, çalışan llama-server'ları bulma, başlatma ve durdurma.

Kurallar:
  * Yalnızca 127.0.0.1'e bağlanan sunucu başlatılır.
  * Yalnızca BİZİM başlattığımız sunucular durdurulur (veri/sunucular.json'daki PID + komut satırı eşleşmesi);
    kullanıcının 8080 sunucusu ya da FerIDE'nin kendi sunucusu asla durdurulmaz.
"""
from __future__ import annotations

import ctypes
import json
import os
import re
import shlex
import socket
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

FERIDE_HOME = Path.home() / ".feride"
MODEL_DIRS = [FERIDE_HOME / "models", Path.home() / ".feride-data" / "models"]
PORT_RANGE = range(8083, 8100)
MIN_SIZE = 200 * 1024 * 1024


def _own_dirs() -> tuple[Path, Path]:
    """kur.ps1'in indirdiği llama.cpp ve model klasörleri (veri/llama, veri/modeller)."""
    from .config import data_dir
    d = data_dir()
    return d / "llama", d / "modeller"


def llama_server_path() -> Path | None:
    own_llama, _ = _own_dirs()
    for exe in (own_llama / "llama-server.exe", *sorted(own_llama.glob("*/llama-server.exe"))):
        if exe.is_file():
            return exe
    base = FERIDE_HOME / "bin" / "llama-cpp"
    names = []
    cur = base / "current.txt"
    if cur.is_file():
        names += [ln.strip() for ln in cur.read_text(encoding="utf-8", errors="replace").splitlines() if ln.strip()]
    names += sorted((p.name for p in base.glob("*") if p.is_dir() and not p.name.endswith(".kuruluyor")), reverse=True)
    for n in names:
        exe = base / n / "llama-server.exe"
        if exe.is_file():
            return exe
    return None


def installed_models(extra_dirs=()) -> list[dict]:
    seen: dict[tuple, dict] = {}
    for d in [_own_dirs()[1], *MODEL_DIRS, *(Path(x) for x in extra_dirs)]:
        if not d.is_dir():
            continue
        for f in sorted(d.glob("*.gguf")):
            try:
                size = f.stat().st_size
            except OSError:
                continue
            if size < MIN_SIZE or "mmproj" in f.name.lower():
                continue
            key = (f.name.lower(), size)
            if key in seen:
                continue
            seen[key] = {"ad": f.stem, "yol": str(f), "boyut_gb": round(size / 1e9, 1), "boyut": size}
    return sorted(seen.values(), key=lambda m: m["ad"].lower())


def _arg(cmd: list[str], *names) -> str | None:
    for i, a in enumerate(cmd):
        if a in names and i + 1 < len(cmd):
            return cmd[i + 1]
    return None


def parse_cmdline(line: str) -> dict:
    try:
        cmd = shlex.split(line, posix=False)
    except ValueError:
        cmd = line.split()
    cmd = [c.strip('"') for c in cmd]
    model = _arg(cmd, "-m", "--model") or ""
    port = _arg(cmd, "--port")
    host = _arg(cmd, "--host") or "127.0.0.1"
    alias = _arg(cmd, "--alias", "-a") or (Path(model).stem if model else "")
    return {"yol": model, "port": int(port) if port and port.isdigit() else None, "host": host, "alias": alias}


_cache: tuple[float, list] = (0.0, [])


def running_servers(max_age: float = 5.0) -> list[dict]:
    """Çalışan llama-server süreçleri (komut satırından model yolu ve port)."""
    global _cache
    if time.monotonic() - _cache[0] < max_age:
        return _cache[1]
    out = []
    if sys.platform == "win32":
        ps = ("Get-CimInstance Win32_Process -Filter \"Name='llama-server.exe'\" | "
              "Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress")
        try:
            r = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps], capture_output=True,
                               text=True, encoding="utf-8", errors="replace", timeout=15,
                               creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            data = json.loads(r.stdout) if r.stdout.strip() else []
        except (OSError, subprocess.TimeoutExpired, ValueError):
            data = []
        if isinstance(data, dict):
            data = [data]
        for p in data:
            info = parse_cmdline(p.get("CommandLine") or "")
            if info["port"]:
                info["pid"] = p.get("ProcessId")
                info["base_url"] = f"http://127.0.0.1:{info['port']}/v1"
                out.append(info)
    _cache = (time.monotonic(), out)
    return out


def available_commit_bytes() -> int | None:
    """Boş 'commit' belleği (Windows; WDDM GPU ayırmaları da buradan düşer)."""
    if sys.platform != "win32":
        return None

    class MEMSTAT(ctypes.Structure):
        _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong), ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong), ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong), ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong), ("ullAvailExtendedVirtual", ctypes.c_ulonglong)]

    m = MEMSTAT()
    m.dwLength = ctypes.sizeof(MEMSTAT)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m)):
        return None
    return int(m.ullAvailPageFile)


def _free_port() -> int | None:
    used = {s.get("port") for s in running_servers(0)}
    for port in PORT_RANGE:
        if port in used:
            continue
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            try:
                s.bind(("127.0.0.1", port))
                return port
            except OSError:
                continue
    return None


def _wait_ready(base_url: str, timeout: float, proc: subprocess.Popen | None = None) -> bool:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if proc is not None and proc.poll() is not None:
            return False
        try:
            with urllib.request.urlopen(base_url + "/models", timeout=2) as r:
                if r.status == 200:
                    return True
        except OSError:
            pass
        time.sleep(1.0)
    return False


class ServerManager:
    def __init__(self, data_dir: Path, settings):
        self.path = data_dir / "sunucular.json"
        self.settings = settings
        self.lock = threading.Lock()

    def _load(self) -> list[dict]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def _save(self, items: list[dict]):
        self.path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    def ours(self) -> list[dict]:
        """Bizim başlattığımız ve hâlâ çalışan sunucular (PID ve model yolu eşleşmeli)."""
        running = {(s.get("pid"), os.path.normcase(s.get("yol") or "")) for s in running_servers()}
        alive = [s for s in self._load() if (s.get("pid"), os.path.normcase(s.get("yol") or "")) in running]
        return alive

    def listing(self) -> dict:
        running = running_servers()
        by_path = {os.path.normcase(s["yol"]): s for s in running if s.get("yol")}
        our_pids = {s["pid"] for s in self.ours()}
        models = []
        for m in installed_models(self.settings.get("modeller.ek_klasorler", []) or []):
            s = by_path.get(os.path.normcase(m["yol"]))
            m = dict(m)
            if s:
                m.update(calisiyor=True, port=s["port"], base_url=s["base_url"], alias=s["alias"],
                         bizim=s.get("pid") in our_pids, pid=s.get("pid"))
            else:
                m.update(calisiyor=False)
            models.append(m)
        commit = available_commit_bytes()
        return {"modeller": models, "calisan": running, "bos_bellek_gb": round(commit / 1e9, 1) if commit else None,
                "llama": str(llama_server_path() or "")}

    def find(self, name_or_path: str) -> dict | None:
        """Model adı (dosya adının parçası) ya da yoluyla kurulu modeli bulur."""
        items = installed_models(self.settings.get("modeller.ek_klasorler", []) or [])
        key = os.path.normcase(name_or_path)
        for m in items:
            if os.path.normcase(m["yol"]) == key:
                return m
        low = name_or_path.lower()
        hits = [m for m in items if low in m["ad"].lower()]
        return min(hits, key=lambda m: m["boyut"]) if hits else None

    def start(self, model_path: str, timeout: float = 300, port: int | None = None) -> dict:
        with self.lock:
            path = Path(model_path)
            known = {os.path.normcase(m["yol"]) for m in installed_models(self.settings.get("modeller.ek_klasorler", []) or [])}
            if os.path.normcase(str(path)) not in known:
                raise ValueError("Bu model FerIDE ya da Feride model klasörlerinde yok.")
            for s in running_servers(0):
                if os.path.normcase(s.get("yol") or "") == os.path.normcase(str(path)):
                    return s
            exe = llama_server_path()
            if not exe:
                raise RuntimeError("FerIDE'nin llama-server programı bulunamadı (~/.feride/bin/llama-cpp).")
            size = path.stat().st_size
            free = available_commit_bytes()
            need = int(size * 1.08) + 3 * 1024 ** 3
            if free is not None and free < need:
                raise RuntimeError(f"Bellek yetmiyor: {need / 1e9:.0f} GB gerekiyor, {free / 1e9:.0f} GB boş. "
                                   "Önce başka bir modeli kapatın.")
            if port is None:
                port = _free_port()
            if not port:
                raise RuntimeError("8083-8099 arasında boş port yok.")
            alias = path.stem
            ctx = int(self.settings.get("modeller.baglam", 16384) or 16384)
            cmd = [str(exe), "-m", str(path), "--host", "127.0.0.1", "--port", str(port), "-ngl", "99",
                   "--ctx-size", str(ctx), "-fa", "on", "--jinja", "--alias", alias]
            si = None
            flags = 0
            if sys.platform == "win32":
                flags = subprocess.CREATE_NEW_CONSOLE
                si = subprocess.STARTUPINFO()
                si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                si.wShowWindow = 7  # SW_SHOWMINNOACTIVE: simge durumunda, odak çalmadan
            proc = subprocess.Popen(cmd, creationflags=flags, startupinfo=si, stdin=subprocess.DEVNULL)
            items = [s for s in self._load() if s.get("pid") != proc.pid]
            items.append({"pid": proc.pid, "yol": str(path), "port": port, "alias": alias, "zaman": time.time()})
            self._save(items)
            base_url = f"http://127.0.0.1:{port}/v1"
            if not _wait_ready(base_url, timeout, proc):
                raise RuntimeError("Model sunucusu zamanında hazır olmadı (konsol penceresine bakın).")
            global _cache
            _cache = (0.0, [])
            return {"pid": proc.pid, "yol": str(path), "port": port, "alias": alias, "base_url": base_url}

    def stop(self, pid: int) -> bool:
        """Yalnızca bizim başlattığımız sunucuyu durdurur."""
        ours = {s["pid"]: s for s in self.ours()}
        if pid not in ours:
            raise ValueError("Bu sunucuyu Feride başlatmadı; durdurulmaz.")
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        self._save([s for s in self._load() if s.get("pid") != pid])
        global _cache
        _cache = (0.0, [])
        return True


def profile_for(server: dict, name: str | None = None) -> dict:
    alias = server.get("alias") or Path(server.get("yol") or "").stem
    return {"ad": name or f"{alias} ({server.get('port')})", "base_url": server["base_url"], "model": alias,
            "api_key": "", "dusunme_kapali": True}
