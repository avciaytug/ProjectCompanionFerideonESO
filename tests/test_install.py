"""Kurulum: kopyalama, yedekleme, çeviri dosyasının korunması, eski eklentinin silinmeden taşınması."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


class InstallTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="feride-kur-"))
        os.environ["FERIDE_YOLDAS_VERI"] = str(self.tmp / "veri")
        self.live = self.tmp / "Elder Scrolls Online" / "live"
        (self.live / "AddOns").mkdir(parents=True)

    def tearDown(self):
        os.environ.pop("FERIDE_YOLDAS_VERI", None)
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_install_update_and_keep_veri(self):
        from feride_yoldas import install

        self.assertIsNone(install.installed_version(self.live))
        target = install.install(self.live)
        manifest = (ROOT / "addon" / "FerideYoldas" / "FerideYoldas.txt").read_text(encoding="utf-8")
        expected = next(ln.split(":", 1)[1].strip() for ln in manifest.splitlines() if ln.startswith("## Version:"))
        self.assertEqual(install.installed_version(self.live), expected)
        for name in ("FerideYoldas.txt", "Bindings.xml", "src/Main.lua", "FerideYoldas_Veri.lua"):
            self.assertTrue((target / name).is_file(), name)
        (target / "FerideYoldas_Veri.lua").write_text("FerideYoldas_Veri = { surum = 1, ceviri = { a = 'b' } }\n",
                                                      encoding="utf-8")
        install.install(self.live)  # güncelleme
        self.assertIn("a = 'b'", (target / "FerideYoldas_Veri.lua").read_text(encoding="utf-8"))
        backups = list((self.tmp / "veri" / "yedek").glob("FerideYoldas-*"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(install.find_live_dir(str(self.live)), self.live)

    def test_move_old_addon_without_deleting(self):
        from feride_yoldas import install

        old = self.live / "AddOns" / "FerIDEAssistant"
        old.mkdir()
        (old / "FerIDEAssistant.txt").write_text("## Title: eski\n", encoding="utf-8")
        dest = install.move_old_addon(self.live)
        self.assertFalse(old.exists())
        self.assertTrue((dest / "FerIDEAssistant.txt").is_file())


if __name__ == "__main__":
    unittest.main()
