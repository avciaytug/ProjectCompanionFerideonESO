"""Ayarlar: veri/ayarlar.json (ilk çalıştırmada varsayılanlarla oluşur)."""
from __future__ import annotations

import copy
import json
import os
import threading
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
ADDON_SOURCE = ROOT / "addon" / "FerideYoldas"


def data_dir() -> Path:
    p = Path(os.environ.get("FERIDE_YOLDAS_VERI") or (ROOT / "veri"))
    p.mkdir(parents=True, exist_ok=True)
    return p


DEFAULTS: dict = {
    "llm": {
        "profiller": [
            {"ad": "Qwen3.8 27B (8080)", "base_url": "http://127.0.0.1:8080/v1", "model": "huihui-qwen3.8-27b",
             "api_key": "", "dusunme_kapali": True},
            {"ad": "Hızlı model (8082)", "base_url": "http://127.0.0.1:8082/v1", "model": "",
             "api_key": "", "dusunme_kapali": True},
        ],
        "sohbet_profili": 0,
        "ceviri_profili": 0,
        "sicaklik": 0.6,
        "ceviri_sicaklik": 0.2,
        "max_tokens": 700,
        "zaman_asimi": 900,
    },
    "eso": {"live_klasoru": ""},
    "kopru": {"acik": True, "yakalama_hz": 12, "yontem": "otomatik"},
    # yetenek_esya: oyundaki yetenek ve eşya bilgi kutularının Türkçesi (kalıp çevirisi)
    # oyunda_bekle: toplu çeviri (tüm yetenek/eşya/set/CP metinleri) oyun önde açıkken bekler (oyun takılmasın)
    # oyun_sonrasi_dk: "oyunla" kipinde oyun kapanınca bekleyen toplu çeviri en çok bu kadar dakika sürer
    "ceviri": {"otomatik_konusma": True, "otomatik_gorev": True, "oyuna_yaz": True, "kitaplar": False,
               "ipucu": True, "yetenek_esya": True, "oyunda_bekle": True, "oyun_sonrasi_dk": 60},
    "ses": {"acik": False, "motor": "ahenk", "hiz": 1.0, "otomatik_oku": False, "oyundan_soru_oku": True,
            "python": "", "ahenk_klasoru": "", "piper_model": ""},
    "arayuz": {"port": 8777, "tarayici": "edge"},
    # oyundan sorulan sorunun yanıtını panoya da kopyala (yanıt zaten oyun içi panelin üstünde görünür)
    "oyun": {"panoya": False},
    # oyunun üstünde canlı Türkçe altyazı ve oyun içi panelin üstünde sohbet (tıklamaları geçiren pencereler)
    "katman": {"acik": True, "sohbet": True, "konum": "alt", "boyut": 1.0, "saydamlik": 0.9,
               "sadece_oyunda": True, "gorev_olaylari": True},
    # FerIDE modelleri için başlatılan sunucuların ayarları
    # otomatik: sohbet modeli kapalıysa başlatılacak model (ad ya da yol; kur.ps1 doldurur)
    # ceviri_modeli: oyun açılınca çeviri sunucusu kapalıysa başlatılacak model (çeviri profilinin portunda)
    # kapat_dk: oyun kapandıktan bu kadar dakika sonra Feride'nin kendi başlattığı modeller kapatılır (0: kapatma)
    # ceviri_yedek: ceviri_modeli belleğe sığmazsa (ya da açılamazsa) başlatılacak daha küçük model
    "modeller": {"baglam": 16384, "ek_klasorler": [], "otomatik": "", "ceviri_modeli": "", "ceviri_yedek": "",
                 "kapat_dk": 3},
    "persona": {"ek": ""},
}


def _merge(base: dict, extra: dict) -> dict:
    out = copy.deepcopy(base)
    for k, v in (extra or {}).items():
        if isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = _merge(out[k], v)
        else:
            out[k] = v
    return out


class Settings:
    def __init__(self, path: Path | None = None):
        self.path = path or (data_dir() / "ayarlar.json")
        self.lock = threading.RLock()
        self.data = copy.deepcopy(DEFAULTS)
        self.load()

    def load(self):
        with self.lock:
            if self.path.is_file():
                try:
                    self.data = _merge(DEFAULTS, json.loads(self.path.read_text(encoding="utf-8")))
                except (OSError, ValueError):
                    self.data = copy.deepcopy(DEFAULTS)
            else:
                self.save()

    def save(self):
        with self.lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
            os.replace(tmp, self.path)

    def get(self, dotted: str, default=None):
        with self.lock:
            cur = self.data
            for part in dotted.split("."):
                if not isinstance(cur, dict) or part not in cur:
                    return default
                cur = cur[part]
            return copy.deepcopy(cur)

    def update(self, patch: dict):
        with self.lock:
            self.data = _merge(self.data, patch)
            self.save()

    def snapshot(self) -> dict:
        with self.lock:
            return copy.deepcopy(self.data)

    def profile(self, which: str) -> dict:
        """which: 'sohbet' ya da 'ceviri'."""
        with self.lock:
            profiles = self.data["llm"]["profiller"]
            idx = int(self.data["llm"].get(f"{which}_profili", 0) or 0)
            if not profiles:
                return copy.deepcopy(DEFAULTS["llm"]["profiller"][0])
            return copy.deepcopy(profiles[max(0, min(idx, len(profiles) - 1))])
