"""Testler kullanıcının gerçek ESO klasörüne (eklenti, çeviri dosyası, kayıtlar) asla dokunmasın.

Ayarında ESO klasörü verilmeyen her test uygulaması klasörü kendisi arar ve Belgeler'deki gerçek eklentiyi bulur;
çevirmen başlayınca gerçek FerideYoldas_Veri.lua dosyasının üzerine testin boş verisi yazılır (2026-12-17'de oldu).
Bu modülü içe aktaran her test dosyası aramayı var olmayan geçici bir yola yönlendirir.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

YOK = Path(tempfile.gettempdir()) / "feride-test-eso-yok" / "live"  # bilerek oluşturulmaz
os.environ.setdefault("FERIDE_YOLDAS_ESO_LIVE", str(YOK))
