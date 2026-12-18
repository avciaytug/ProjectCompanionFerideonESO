"""FerIDE'de kurulu GGUF modelleri: listeleme, çalışan llama-server'ları bulma, başlatma ve durdurma.

Kurallar:
  * Yalnızca 127.0.0.1'e bağlanan sunucu başlatılır.
  * Yalnızca BİZİM başlattığımız sunucular durdurulur (veri/sunucular.json'daki PID + komut satırı eşleşmesi);
    kullanıcının 8080 sunucusu ya da FerIDE'nin kendi sunucusu asla durdurulmaz.
  * FerIDE'nin model sunucusuna (FerIDE'nin llama-server'ıyla çalışan, Feride'nin başlatmadığı sunucu) iş
    gönderilmez: FerIDE'nin önbelleği boşalır ve FerIDE'nin her adımı dakikalarca uzar (bkz. foreign_ports).
"""
from __future__ import annotations

import ctypes
import json
import logging
import os
import re
import shlex
import shutil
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
PAGEFILE_DISK_RESERVE = 20 * 1024 ** 3  # sayfa dosyası büyüse de diskte en az bu kadar yer kalsın
MEMORY_MARGIN = 8 * 1024 ** 3  # model açıldıktan sonra da bu kadar bellek boş kalmalı (oyun ve diğer uygulamalar)
# Boyutu Windows yönetilen sayfa dosyası belgelere göre RAM'in 3 katına kadar büyür. Bu bilgisayarda ise
# 2026-12-18 21:31'de sayfa dosyası RAM'in ~2 katındayken (commit sınırı 94 GB) bellek bitti ve model çöktü:
# Windows ya daha fazla büyütmedi ya da büyütmeye yetişemedi. Bu yüzden hesapta 2 kat sayılır.
PAGEFILE_RAM_FACTOR = 2


class MemoryShort(RuntimeError):
    """Model için bellek yetmiyor (başka bir model belleği dolduruyor olabilir)."""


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
    return {"yol": model, "port": int(port) if port and port.isdigit() else None, "host": host, "alias": alias,
            "exe": cmd[0] if cmd else ""}


def is_feride_binary(exe: str) -> bool:
    """Program FerIDE'nin kendi klasöründe mi (~/.feride altında)."""
    if not exe:
        return False
    try:
        path = os.path.normcase(os.path.abspath(exe))
    except (OSError, ValueError):
        return False
    return path.startswith(os.path.normcase(str(FERIDE_HOME)) + os.sep)


# Feride'nin başlattığı model sunucusu oyunla aynı ekran kartını ve belleği paylaşır: tek yuva (sohbet ve çeviri
# zaten sırayla gider), düşük işlemci önceliği, beklerken işlemciyi döndürmez (--poll 0), az iş parçacığı,
# komut istemi küçük parçalarla işlenir (-ub 256: oyunun karelerine daha sık sıra gelir).
GAME_FRIENDLY_ARGS = ["-np", "1", "--prio", "-1", "--poll", "0", "-t", "4", "-ub", "256"]
# Yeni llama-server sürümleri eski istemlerin işlenmiş hâlini bellekte saklar (--cache-ram, varsayılan 8 GB). Her
# yeni çeviri metniyle büyür: 2026-12-18'de 26B model 27 GB'tan 37 GB'a çıktı, oyun ve 8080'deki 27B modelle birlikte
# Windows'un sanal belleği bitti ve model çöktü. Çeviri istemleri hep farklıdır, bu önbellekten kazanç yoktur.
NO_PROMPT_CACHE_ARGS = ["--cache-ram", "0"]
# Gemma 4 gibi kayan pencereli (SWA) modellerde sunucu istemin sonuna yakın "bağlam kontrol noktaları" da saklar
# (--ctx-checkpoints, varsayılan 32; 12B'de her biri ~180 MB) ve --cache-ram bunları sınırlamaz. Çeviri istemleri
# yalnızca sistem talimatını paylaşır; nokta istemin sonunda kaldığı için sonraki istemde işe yaramaz, birikir
# (32 nokta ~5,7 GB). Sohbetin bir sonraki turu için son nokta yeter. (FerIDE oturumunun 2026-12-18 ölçümü.)
FEW_CHECKPOINTS_ARGS = ["--ctx-checkpoints", "2"]
_help_cache: dict[tuple[str, float], str] = {}


def server_help(exe) -> str:
    """llama-server --help çıktısı (çalışmazsa boş); sürümün hangi seçenekleri tanıdığını anlamak için, program
    dosyası başına bir kez çalıştırılır."""
    try:
        key = (str(exe), Path(exe).stat().st_mtime)
    except OSError:
        return ""
    if key not in _help_cache:
        try:
            out = subprocess.run([str(exe), "--help"], capture_output=True, text=True, encoding="utf-8",
                                 errors="replace", timeout=60, stdin=subprocess.DEVNULL,
                                 creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
            _help_cache[key] = (out.stdout or "") + (out.stderr or "")
        except (OSError, subprocess.SubprocessError):
            _help_cache[key] = ""
    return _help_cache[key]


def game_friendly_args(exe) -> list[str]:
    """Oyunla birlikte çalışacak sunucunun ek seçenekleri. İstem önbelleği ve kontrol noktası sınırı yalnızca
    sürüm tanıyorsa eklenir (tanımadığı seçenekle sunucu hiç açılmaz; o seçeneği tanımayan eski sürümde o
    önbellek de yoktur)."""
    args = list(GAME_FRIENDLY_ARGS)
    known = server_help(exe)
    for extra in (NO_PROMPT_CACHE_ARGS, FEW_CHECKPOINTS_ARGS):
        if extra[0] in known:
            args += extra
    return args


def lower_gpu_priority(pid: int) -> bool:
    """Sürecin ekran kartı zamanlama önceliğini "normalin altı" yapar (Windows D3DKMT arayüzü): oyun aynı ekran
    kartını kullanırken onun işleri önce sıraya girer. Desteklenmezse sessizce False döner."""
    if sys.platform != "win32" or not pid:
        return False
    import ctypes
    from ctypes import wintypes as W

    try:
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        fn = ctypes.WinDLL("gdi32").D3DKMTSetProcessSchedulingPriorityClass
    except (OSError, AttributeError):
        return False
    k32.OpenProcess.restype = W.HANDLE
    k32.OpenProcess.argtypes = [W.DWORD, W.BOOL, W.DWORD]
    k32.CloseHandle.argtypes = [W.HANDLE]
    fn.restype = ctypes.c_long
    fn.argtypes = [W.HANDLE, ctypes.c_int]
    handle = k32.OpenProcess(0x0200 | 0x0400, False, int(pid))  # PROCESS_SET_INFORMATION | QUERY_INFORMATION
    if not handle:
        return False
    try:
        return fn(handle, 1) == 0  # D3DKMT_SCHEDULINGPRIORITYCLASS_BELOW_NORMAL
    finally:
        k32.CloseHandle(handle)


log = logging.getLogger("feride")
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


def _memstat():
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
    return m


def available_commit_bytes() -> int | None:
    """Boş 'commit' belleği (Windows; WDDM GPU ayırmaları da buradan düşer)."""
    m = _memstat()
    return int(m.ullAvailPageFile) if m else None


def paging_files() -> list[tuple[str, int | None]]:
    """Windows sayfa dosyaları: [(sürücü, en büyük boyut bayt; None = boyutu Windows yönetir)]."""
    if sys.platform != "win32":
        return []
    import winreg

    key = r"SYSTEM\CurrentControlSet\Control\Session Manager\Memory Management"
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key) as k:
            val, _ = winreg.QueryValueEx(k, "PagingFiles")
    except OSError:
        return []
    lines = [val] if isinstance(val, str) else list(val or [])
    out = []
    for line in lines:
        parts = line.split()
        if not parts:
            continue
        drive = parts[0][:2]
        if drive.startswith("?"):  # "?:\pagefile.sys": tüm sürücülerde Windows yönetir (sistem sürücüsünde)
            drive = os.environ.get("SystemDrive", "C:")
        size = int(parts[2]) if len(parts) >= 3 and parts[2].isdigit() else 0
        out.append((drive.upper(), size * 1024 ** 2 if size > 0 else None))
    return out


def pagefile_growth(total_phys: int, commit_limit: int, files: list[tuple[str, int | None]],
                    disk_usage=shutil.disk_usage) -> int:
    """Commit sınırı daha ne kadar büyüyebilir (bayt): Windows sayfa dosyasını gerektiğinde kendisi büyütür.
    Boyutu Windows yönetiyorsa üst sınır RAM'in PAGEFILE_RAM_FACTOR katı sayılır (birimin 1/8'iyle sınırlı).
    Diskte PAGEFILE_DISK_RESERVE kadar yer bırakılır. Birden çok sayfa dosyasında temkinli davranılır (0)."""
    if len(files) != 1:
        return 0
    drive, max_size = files[0]
    try:
        du = disk_usage(drive + "\\")
    except OSError:
        return 0
    if max_size is None:
        max_size = min(PAGEFILE_RAM_FACTOR * total_phys, du.total // 8)
    current = max(0, commit_limit - total_phys)  # bugünkü sayfa dosyası (yaklaşık)
    return max(0, min(max_size - current, du.free - PAGEFILE_DISK_RESERVE))


def startable_commit_bytes() -> int | None:
    """Yeni bir model için kullanılabilecek commit: boş commit + sayfa dosyasının büyüyebileceği pay.
    (Bu bilgisayarda büyük bir model açıkken boş commit az görünür ama Windows sayfa dosyasını büyütür.)"""
    m = _memstat()
    if not m:
        return None
    try:
        grow = pagefile_growth(int(m.ullTotalPhys), int(m.ullTotalPageFile), paging_files())
    except Exception:  # noqa: BLE001 - hesaplanamazsa temkinli
        grow = 0
    return int(m.ullAvailPageFile) + grow


def memory_need(size: int) -> int:
    """GGUF dosya boyutundan model sunucusunun yaklaşık bellek ihtiyacı (ağırlıklar + bağlam + ara bellek)."""
    return int(size * 1.08) + 3 * 1024 ** 3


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
        self._foreign_lock = threading.Lock()
        self._foreign: tuple[float, set[int] | None] = (0.0, None)
        self._foreign_busy = False

    def _load(self) -> list[dict]:
        try:
            return json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []

    def _save(self, items: list[dict]):
        self.path.write_text(json.dumps(items, ensure_ascii=False, indent=2), encoding="utf-8")

    def foreign_ports(self, max_age: float = 30.0, servers: list[dict] | None = None) -> set[int]:
        """FerIDE'nin model sunucularının portları: FerIDE'nin llama-server'ıyla çalışan ama Feride'nin
        başlatmadığı sunucular. Feride bunlara iş göndermez (FerIDE'nin önbelleği boşalır, işi dakikalarca uzar).
        Süreç taraması (PowerShell) yavaş olduğundan sonuç saklanır; eskiyince arka planda tazelenir ve
        beklemeden eski sonuç kullanılır (yalnızca ilk çağrı bekler)."""
        if servers is not None:
            return self._foreign_in(servers)
        with self._foreign_lock:
            stamp, ports = self._foreign
            if ports is not None:
                if time.monotonic() - stamp >= max_age and not self._foreign_busy:
                    self._foreign_busy = True
                    threading.Thread(target=self._refresh_foreign, name="feride-ide-tarama", daemon=True).start()
                return ports
        return self._refresh_foreign()

    def _refresh_foreign(self) -> set[int]:
        ports: set[int] = set()
        try:
            ports = self._foreign_in(running_servers(0))
        finally:
            with self._foreign_lock:
                self._foreign = (time.monotonic(), ports)
                self._foreign_busy = False
        return ports

    def _foreign_in(self, servers: list[dict]) -> set[int]:
        mine = {(s.get("pid"), os.path.normcase(s.get("yol") or "")) for s in self._load()}
        return {s["port"] for s in servers
                if s.get("port") and is_feride_binary(s.get("exe") or "")
                and (s.get("pid"), os.path.normcase(s.get("yol") or "")) not in mine}

    def ours(self) -> list[dict]:
        """Bizim başlattığımız ve hâlâ çalışan sunucular (PID ve model yolu eşleşmeli)."""
        running = {(s.get("pid"), os.path.normcase(s.get("yol") or "")) for s in running_servers()}
        alive = [s for s in self._load() if (s.get("pid"), os.path.normcase(s.get("yol") or "")) in running]
        return alive

    def listing(self) -> dict:
        running = running_servers()
        by_path = {os.path.normcase(s["yol"]): s for s in running if s.get("yol")}
        our_pids = {s["pid"] for s in self.ours()}
        ide = self.foreign_ports(servers=running)
        running = [dict(s, ide_sunucusu=s.get("port") in ide) for s in running]
        models = []
        for m in installed_models(self.settings.get("modeller.ek_klasorler", []) or []):
            s = by_path.get(os.path.normcase(m["yol"]))
            m = dict(m)
            if s:
                m.update(calisiyor=True, port=s["port"], base_url=s["base_url"], alias=s["alias"],
                         bizim=s.get("pid") in our_pids, pid=s.get("pid"), ide_sunucusu=s["port"] in ide)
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

    def check_memory(self, model_path: str):
        """Model için bellek yoksa MemoryShort fırlatır (sunucu başlatmadan önce sessizce denemek için).
        Model açıldıktan sonra da MEMORY_MARGIN kadar yer kalmalı: bilgisayar sınıra itilmez (oyun çökmesin)."""
        need = memory_need(Path(model_path).stat().st_size)
        free = startable_commit_bytes()
        if free is not None and free < need + MEMORY_MARGIN:
            raise MemoryShort(f"Bellek yetmiyor: {need / 1e9:.0f} GB gerekiyor, {free / 1e9:.0f} GB boş. "
                              "Önce başka bir modeli kapatın.")

    def start(self, model_path: str, timeout: float = 300, port: int | None = None) -> dict:
        with self.lock:
            path = Path(model_path)
            known = {os.path.normcase(m["yol"]) for m in installed_models(self.settings.get("modeller.ek_klasorler", []) or [])}
            if os.path.normcase(str(path)) not in known:
                raise ValueError("Bu model FerIDE ya da Feride model klasörlerinde yok.")
            running = running_servers(0)
            foreign = self.foreign_ports(servers=running)  # FerIDE aynı modeli açmışsa onunki kullanılmaz
            for s in running:
                if os.path.normcase(s.get("yol") or "") == os.path.normcase(str(path)) and s.get("port") not in foreign:
                    return s
            exe = llama_server_path()
            if not exe:
                raise RuntimeError("FerIDE'nin llama-server programı bulunamadı (~/.feride/bin/llama-cpp).")
            self.check_memory(str(path))
            if port is None:
                port = _free_port()
            if not port:
                raise RuntimeError("8083-8099 arasında boş port yok.")
            alias = path.stem
            ctx = int(self.settings.get("modeller.baglam", 16384) or 16384)
            cmd = [str(exe), "-m", str(path), "--host", "127.0.0.1", "--port", str(port), "-ngl", "99",
                   "--ctx-size", str(ctx), "-fa", "on", "--jinja", "--alias", alias] + game_friendly_args(exe)
            si = None
            flags = 0
            if sys.platform == "win32":
                flags = subprocess.CREATE_NEW_CONSOLE
                si = subprocess.STARTUPINFO()
                si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                si.wShowWindow = 7  # SW_SHOWMINNOACTIVE: simge durumunda, odak çalmadan
            proc = subprocess.Popen(cmd, creationflags=flags, startupinfo=si, stdin=subprocess.DEVNULL)
            if not lower_gpu_priority(proc.pid):
                log.info("model sunucusunun ekran kartı önceliği düşürülemedi (pid %s)", proc.pid)
            items = [s for s in self._load() if s.get("pid") != proc.pid]
            items.append({"pid": proc.pid, "yol": str(path), "port": port, "alias": alias, "zaman": time.time()})
            self._save(items)
            base_url = f"http://127.0.0.1:{port}/v1"
            if not _wait_ready(base_url, timeout, proc):
                raise RuntimeError("Model sunucusu zamanında hazır olmadı (konsol penceresine bakın).")
            global _cache
            _cache = (0.0, [])
            with self._foreign_lock:
                self._foreign = (0.0, self._foreign[1])  # bir sonraki çağrıda arka planda tazelenir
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
