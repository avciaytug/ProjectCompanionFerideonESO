"""İsteğe bağlı Türkçe ses: FerIDE'nin yerel ses dosyalarını kullanır (varsayılan kapalı)."""
from __future__ import annotations

import json
import logging
import queue
import re
import subprocess
import threading
import time
import uuid
from pathlib import Path

log = logging.getLogger("feride.ses")

FERIDE_HOME = Path.home() / ".feride"
BANNED = ("fahrettin", "fettah")


def default_paths() -> dict:
    return {
        "python": str(FERIDE_HOME / "pyenv" / "Scripts" / "python.exe"),
        "ahenk_klasoru": str(FERIDE_HOME / "voice" / "models" / "ahenk_cep"),
        "piper_model": str(FERIDE_HOME / "voice" / "models" / "piper" / "tr_TR-dfki-medium.onnx"),
    }


def available(cfg: dict) -> dict:
    p = {k: (cfg.get(k) or v) for k, v in default_paths().items()}
    return {
        "python": Path(p["python"]).is_file(),
        "ahenk": (Path(p["ahenk_klasoru"]) / "student.pt").is_file(),
        "piper": Path(p["piper_model"]).is_file() and not any(b in p["piper_model"].lower() for b in BANNED),
        "yollar": p,
    }


def speakable(text: str, limit: int = 600) -> str:
    """Okunacak metni sadeleştirir: biçim işaretleri, köşeli etiketler ve aşırı uzunluk."""
    t = re.sub(r"[*_`#>]+", "", text or "")
    t = re.sub(r"\s+", " ", t).strip()
    if len(t) > limit:
        cut = t.rfind(".", 0, limit)
        t = t[: cut + 1 if cut > limit // 2 else limit]
    return t


class Speaker:
    def __init__(self, out_dir: Path, cfg: dict):
        self.out_dir = out_dir
        self.out_dir.mkdir(parents=True, exist_ok=True)
        self.cfg = cfg
        self.proc: subprocess.Popen | None = None
        self.lock = threading.Lock()
        self.replies: queue.Queue = queue.Queue()
        self.ready = threading.Event()
        self.error = ""
        self.motor = ""

    def _start(self):
        avail = available(self.cfg)
        paths = avail["yollar"]
        motor = self.cfg.get("motor", "ahenk")
        if motor == "piper" and not avail["piper"]:
            raise RuntimeError("Piper dfki sesi bulunamadı")
        if motor != "piper" and not avail["ahenk"]:
            raise RuntimeError("Ahenk Cep ses dosyaları bulunamadı")
        if not avail["python"]:
            raise RuntimeError("FerIDE Python ortamı bulunamadı: " + paths["python"])
        worker = Path(__file__).with_name("tts_worker.py")
        cmd = [paths["python"], "-I", str(worker), "--motor", "piper" if motor == "piper" else "ahenk",
               "--ahenk", paths["ahenk_klasoru"], "--piper", paths["piper_model"]]
        flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     text=True, encoding="utf-8", bufsize=1, creationflags=flags)
        self.motor = motor
        threading.Thread(target=self._reader, daemon=True).start()
        if not self.ready.wait(180):
            raise RuntimeError("Ses modeli zamanında yüklenemedi")

    def _reader(self):
        proc = self.proc
        for line in proc.stdout:
            try:
                obj = json.loads(line)
            except ValueError:
                continue
            if obj.get("hazir"):
                self.ready.set()
            else:
                self.replies.put(obj)
        self.ready.clear()

    def say(self, text: str, speed: float = 1.0, timeout: float = 120) -> Path:
        text = speakable(text)
        if not text:
            raise ValueError("okunacak metin yok")
        with self.lock:
            if self.proc is None or self.proc.poll() is not None or self.motor != self.cfg.get("motor", "ahenk"):
                self.close()
                self.ready.clear()
                self._start()
            rid = uuid.uuid4().hex[:12]
            out = self.out_dir / f"ses-{rid}.wav"
            self.proc.stdin.write(json.dumps({"id": rid, "metin": text, "hiz": speed, "cikti": str(out)},
                                             ensure_ascii=False) + "\n")
            self.proc.stdin.flush()
            deadline = time.monotonic() + timeout
            while time.monotonic() < deadline:
                try:
                    rep = self.replies.get(timeout=1)
                except queue.Empty:
                    if self.proc.poll() is not None:
                        raise RuntimeError("Ses işçisi kapandı")
                    continue
                if rep.get("id") == rid:
                    if not rep.get("ok"):
                        raise RuntimeError(rep.get("hata") or "ses üretilemedi")
                    self._cleanup()
                    return out
            raise RuntimeError("Ses üretimi zaman aşımına uğradı")

    def _cleanup(self, keep: int = 30):
        files = sorted(self.out_dir.glob("ses-*.wav"), key=lambda p: p.stat().st_mtime)
        for p in files[:-keep]:
            try:
                p.unlink()
            except OSError:
                pass

    def close(self):
        if self.proc is not None:
            try:
                self.proc.stdin.close()
                self.proc.wait(timeout=5)
            except (OSError, subprocess.TimeoutExpired):
                self.proc.kill()
            self.proc = None
