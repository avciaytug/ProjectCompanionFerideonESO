"""Oyunu yormayan çeviri: toplu işler oyun öndeyken bekler, bozuk çıkan kalıplar oturumlar arası sayılır,
model sunucusu oyunla paylaşılan ekran kartına uygun ayarlarla başlar."""
from __future__ import annotations

import re
import sys
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
import yalitim  # noqa: E402,F401 - gerçek ESO klasörüne dokunulmasın
sys.path.insert(0, str(ROOT / "tests"))

from fakellm import FakeLLM  # noqa: E402


def wait_for(cond, timeout=10.0):
    deadline = time.time() + timeout
    while time.time() < deadline:
        if cond():
            return True
        time.sleep(0.02)
    return False


def _reply(body):
    user = body["messages"][-1]["content"]
    if "numaralı" in user:
        return "\n".join(f"{m.group(1)}) TR {m.group(2)}" for m in re.finditer(r"(?m)^(\d+)\) (.*)$", user))
    if "<<<" in user:
        src = user.split("<<<", 1)[1].rsplit(">>>", 1)[0].strip()
        if src.startswith("Bad"):
            return "<<<Kötü {1}>>>"  # {2} kayboldu
        return "<<<TR " + src + ">>>"
    return "Merhaba gezgin."


class TranslatorCase(unittest.TestCase):
    def setUp(self):
        from feride_yoldas.config import Settings
        from feride_yoldas.translate import TranslationCache

        self.tmp = tempfile.TemporaryDirectory()
        self.fake = FakeLLM(_reply).__enter__()
        self.settings = Settings(Path(self.tmp.name) / "ayarlar.json")
        self.settings.update({"llm": {"profiller": [self.fake.profile(ad="ceviri")], "sohbet_profili": 0,
                                      "ceviri_profili": 0, "zaman_asimi": 5}})
        self.cache = TranslationCache(Path(self.tmp.name) / "c.sqlite")
        self.translators = []

    def tearDown(self):
        for tr in self.translators:
            if tr.ident is not None:  # başlatılmamış (yalnızca kuyruk denetimi) olanlar atlanır
                tr.stop()
                tr.join(10)
        self.fake.__exit__(None, None, None)
        self.cache.db.close()
        self.tmp.cleanup()

    def translator(self, start=True):
        from feride_yoldas.llm import ServerLocks
        from feride_yoldas.translate import Translator

        addon = Path(self.tmp.name) / "addon"
        addon.mkdir(exist_ok=True)
        tr = Translator(self.settings, self.cache, ServerLocks(), {}, addon_dir_fn=lambda: addon)
        self.translators.append(tr)
        if start:
            tr.start()
        return tr


class BulkGateTests(TranslatorCase):
    def test_bulk_waits_while_game_is_in_front_but_urgent_work_runs(self):
        tr = self.translator()
        self.allowed = False
        tr.bulk_gate = lambda: self.allowed
        self.assertEqual(tr.request_templates(["Deals {1} Flame Damage.", "Ring of Hunger"], "esya"), 2)  # öncelik 45
        self.assertTrue(wait_for(lambda: tr.bulk_paused))
        time.sleep(0.4)
        self.assertEqual(self.fake.requests, [])  # oyun önde: modele hiç gitmedi
        self.assertEqual(tr.bulk_left(), 1)  # iki kalıp tek toplu işte
        tr.request("Hail, traveler.", "konusma", prio=1)  # konuşma beklemez
        self.assertTrue(wait_for(lambda: self.cache.get("Hail, traveler.")))
        self.assertEqual(len(self.fake.requests), 1)
        self.assertIsNone(self.cache.get_template("Ring of Hunger"))
        self.allowed = True  # oyun simge durumunda / kapandı
        self.assertTrue(wait_for(lambda: self.cache.get_template("Ring of Hunger")))
        self.assertTrue(wait_for(lambda: tr.bulk_left() == 0))
        self.assertFalse(tr.bulk_paused)

    def test_running_bulk_job_is_dropped_when_game_comes_to_front(self):
        slow = FakeLLM(lambda body: "\n".join(f"{i}) TR satır {i} " + "uzun " * 30 for i in range(1, 3)),
                       chunk=4, delay=0.05).__enter__()
        try:
            self.settings.update({"llm": {"profiller": [slow.profile(ad="yavas")]}})
            tr = self.translator()
            self.allowed = True
            tr.bulk_gate = lambda: self.allowed
            tr.request_templates(["Ring of Hunger", "Ring of Thirst"], "esya")
            self.assertTrue(wait_for(lambda: tr.current is not None and slow.requests))
            time.sleep(0.3)
            self.allowed = False  # oyuncu oyuna döndü
            self.assertTrue(wait_for(lambda: tr.current is None and tr.bulk_paused, timeout=5))
            self.assertEqual(tr.bulk_left(), 1)  # iş kaybolmadı: sırada bekliyor
            self.assertIsNone(self.cache.get_template("Ring of Hunger"))
            asked = len(slow.requests)
            time.sleep(1.5)
            self.assertEqual(len(slow.requests), asked)  # oyun öndeyken yeniden denenmez
        finally:
            for t in self.translators:
                t.stop()
                t.join(10)
            self.translators.clear()
            slow.__exit__(None, None, None)

    def test_hover_requests_are_not_bulk(self):
        tr = self.translator()
        tr.bulk_gate = lambda: False
        tr.request_templates(["Increases your Critical Damage by {1}%."], "yetenek", prio=3)  # bakılan bilgi kutusu
        self.assertTrue(wait_for(lambda: self.cache.get_template("Increases your Critical Damage by {1}%.")))

    def test_gate_error_does_not_stop_translation(self):
        tr = self.translator()

        def broken():
            raise RuntimeError("pencere okunamadı")

        tr.bulk_gate = broken
        tr.request_templates(["Ring of Hunger"], "esya")
        self.assertTrue(wait_for(lambda: self.cache.get_template("Ring of Hunger")))


class FailureMemoryTests(TranslatorCase):
    def test_broken_template_is_counted_and_dropped_after_three_sessions(self):
        from feride_yoldas.translate import MAX_TEMPLATE_FAILURES

        bad = "Bad {1} and {2}"
        tr = self.translator()
        tr.request_templates([bad], "yetenek")
        self.assertTrue(wait_for(lambda: self.cache.failures(bad) == 1))
        self.assertIsNone(self.cache.get_template(bad))
        self.assertEqual(tr.request_templates([bad], "yetenek"), 0)  # bu oturumda yeniden denenmez
        # sonraki oturumlar: sayaç saklanır
        self.assertEqual(self.translator(start=False).request_templates([bad], "yetenek"), 1)
        for _ in range(MAX_TEMPLATE_FAILURES - 1):
            self.cache.note_failure(bad, "yetenek")
        self.assertEqual(self.cache.failures(bad), MAX_TEMPLATE_FAILURES)
        later = self.translator(start=False)
        self.assertEqual(later.request_templates([bad, "Ring of Hunger"], "yetenek"), 1)  # yalnızca sağlamı
        self.assertEqual(self.cache.failures("Ring of Hunger"), 0)


class ServerArgsTests(unittest.TestCase):
    def test_model_server_starts_with_game_friendly_args(self):
        from feride_yoldas import models

        args = models.GAME_FRIENDLY_ARGS
        pairs = dict(zip(args[::2], args[1::2]))
        self.assertEqual(pairs, {"-np": "1", "--prio": "-1", "--poll": "0", "-t": "4", "-ub": "256"})
        self.assertFalse(models.lower_gpu_priority(0))  # geçersiz süreç: sessizce False

    def test_gpu_priority_on_own_process(self):
        import os

        from feride_yoldas import models

        if sys.platform != "win32":
            self.skipTest("yalnızca Windows")
        # kendi sürecimizde dener; sürücü desteklemiyorsa False döner ama hata vermez
        self.assertIn(models.lower_gpu_priority(os.getpid()), (True, False))


if __name__ == "__main__":
    unittest.main()
