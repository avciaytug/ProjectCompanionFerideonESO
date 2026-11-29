"""SavedVariables izleyici: oyun /reloadui ya da çıkışta dosyayı yazınca okur."""
from __future__ import annotations

import logging
import threading
from pathlib import Path
from typing import Callable

from . import luasv

log = logging.getLogger("feride.kayit")


class SavedVarsWatcher(threading.Thread):
    def __init__(self, path_fn: Callable[[], Path | None], on_load: Callable[[dict], None], interval: float = 2.0):
        super().__init__(name="feride-kayit", daemon=True)
        self.path_fn = path_fn
        self.on_load = on_load
        self.interval = interval
        self.stop_event = threading.Event()
        self.last_mtime = None
        self.last_error = ""
        self.last_path = ""
        self.loaded_at = 0.0

    def check(self) -> bool:
        path = self.path_fn()
        if not path:
            return False
        self.last_path = str(path)
        try:
            mtime = path.stat().st_mtime
        except OSError:
            return False
        if mtime == self.last_mtime:
            return False
        try:
            data = luasv.load_file(path)
        except (OSError, luasv.LuaParseError) as e:
            # oyun dosyayı yazarken yakalandıysak bir sonraki turda yeniden dener
            self.last_error = str(e)
            return False
        self.last_mtime = mtime
        self.last_error = ""
        root = data.get("FerideYoldasSV")
        if isinstance(root, dict):
            self.loaded_at = mtime
            self.on_load(root)
            return True
        return False

    def stop(self):
        self.stop_event.set()

    def run(self):
        while not self.stop_event.is_set():
            try:
                self.check()
            except Exception as e:  # noqa: BLE001
                self.last_error = str(e)
                log.exception("kayıt okunamadı")
            self.stop_event.wait(self.interval)
