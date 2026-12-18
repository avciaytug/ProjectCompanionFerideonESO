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


class PriorityUpgradeTests(TranslatorCase):
    def test_hovered_item_jumps_ahead_of_waiting_bulk_work(self):
        tr = self.translator()
        self.allowed = False
        tr.bulk_gate = lambda: self.allowed  # oyun önde: toplu iş bekler
        bonus = "({1} items) Reduces the costs of your Stamina abilities by {2}%."
        self.assertEqual(tr.request_templates([bonus, "Ring of Hunger"], "esya", prio=46), 2)  # taramadan (kayıt)
        self.assertTrue(wait_for(lambda: tr.bulk_paused))
        self.assertEqual(self.fake.requests, [])
        # oyuncu bu eşyanın bilgi kutusuna baktı: aynı kalıp acil istenir, oyun öndeyken de hemen çevrilir
        self.assertEqual(tr.request_templates([bonus], "esya", prio=3), 1)
        self.assertTrue(wait_for(lambda: self.cache.get_template(bonus)))
        self.assertIsNone(self.cache.get_template("Ring of Hunger"))  # gerisi yine oyun arkaya alınınca
        self.assertEqual(tr.request_templates([bonus], "esya", prio=3), 0)  # çevrildi: yeniden istenmez
        asked = len(self.fake.requests)
        self.allowed = True
        self.assertTrue(wait_for(lambda: self.cache.get_template("Ring of Hunger")))
        self.assertTrue(wait_for(lambda: tr.bulk_left() == 0))
        later = self.fake.requests[asked:]
        self.assertEqual(len(later), 1)  # eski toplu iş yalnızca eksik kalanı çevirdi
        self.assertNotIn("Reduces the costs", later[0]["messages"][-1]["content"])

    def test_same_or_lower_priority_is_not_queued_twice(self):
        tr = self.translator(start=False)
        self.assertEqual(tr.request_templates(["Ring of Hunger"], "esya", prio=46), 1)
        self.assertEqual(tr.request_templates(["Ring of Hunger"], "esya", prio=46), 0)
        self.assertEqual(tr.request_templates(["Ring of Hunger"], "esya", prio=47), 0)
        self.assertEqual(tr.request_templates(["Ring of Hunger"], "esya", prio=3), 1)  # öne alındı
        self.assertEqual(tr.request_templates(["Ring of Hunger"], "esya", prio=3), 0)
        self.assertEqual(tr.template_queue(), 1)
        # görev ve konuşma metinleri de öne alınır (odağa giren görev, kayıttan sonra ekranda açılan konuşma)
        tr.request_batch(["Find the Dragon"], "gorev", prio=18)
        tr.request_batch(["Find the Dragon"], "gorev", prio=18)
        tr.request_batch(["Find the Dragon"], "gorev", prio=8)
        tr.request("Hail.", "konusma", prio=12)
        tr.request("Hail.", "konusma", prio=1)
        tr.request("Hail.", "konusma", prio=12)
        self.assertEqual(tr.queue_size(), 6)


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

    def test_prompt_cache_is_disabled_only_when_server_knows_the_option(self):
        from unittest import mock

        from feride_yoldas import models

        with mock.patch.object(models, "server_help", lambda exe: "-cram, --cache-ram N  set the maximum cache size"):
            args = models.game_friendly_args("llama-server.exe")
        self.assertEqual(args, models.GAME_FRIENDLY_ARGS + ["--cache-ram", "0"])
        with mock.patch.object(models, "server_help", lambda exe: "--prio N  process priority"):
            self.assertEqual(models.game_friendly_args("eski/llama-server.exe"), models.GAME_FRIENDLY_ARGS)

    def test_context_checkpoints_are_limited_only_when_server_knows_the_option(self):
        from unittest import mock

        from feride_yoldas import models

        both = ("-ctxcp, --ctx-checkpoints, --swa-checkpoints N  max number of context checkpoints\n"
                "-cram, --cache-ram N  set the maximum cache size")
        with mock.patch.object(models, "server_help", lambda exe: both):
            args = models.game_friendly_args("llama-server.exe")
        self.assertEqual(args, models.GAME_FRIENDLY_ARGS + ["--cache-ram", "0", "--ctx-checkpoints", "2"])
        only = "-ctxcp, --ctx-checkpoints, --swa-checkpoints N  max number of context checkpoints"
        with mock.patch.object(models, "server_help", lambda exe: only):
            args = models.game_friendly_args("llama-server.exe")
        self.assertEqual(args, models.GAME_FRIENDLY_ARGS + ["--ctx-checkpoints", "2"])

    def test_server_help_runs_once_per_program_and_survives_errors(self):
        import shutil
        import subprocess
        from unittest import mock

        from feride_yoldas import models

        tmp = Path(tempfile.mkdtemp(prefix="feride-help-"))
        try:
            exe = tmp / "llama-server.exe"
            exe.write_bytes(b"x")
            calls = []

            def fake_run(cmd, **kw):
                calls.append(cmd)
                return subprocess.CompletedProcess(cmd, 0, stdout="-cram, --cache-ram N", stderr="")

            with mock.patch.object(models.subprocess, "run", fake_run):
                self.assertIn("--cache-ram", models.server_help(exe))
                self.assertIn("--cache-ram", models.server_help(exe))
            self.assertEqual(calls, [[str(exe), "--help"]])  # program başına bir kez
            self.assertEqual(models.server_help(tmp / "yok.exe"), "")
            bad = tmp / "bozuk.exe"
            bad.write_bytes(b"x")

            def broken(cmd, **kw):
                raise OSError("açılamadı")

            with mock.patch.object(models.subprocess, "run", broken):
                self.assertEqual(models.server_help(bad), "")
        finally:
            shutil.rmtree(tmp, ignore_errors=True)

    def test_installed_server_knows_cache_ram(self):
        from feride_yoldas import models

        exe = models.llama_server_path()
        if exe is None:
            self.skipTest("bu bilgisayarda llama-server yok")
        args = models.game_friendly_args(exe)
        self.assertIn("--cache-ram", args)
        self.assertEqual(args[args.index("--ctx-checkpoints") + 1], "2")

    def test_gpu_priority_on_own_process(self):
        import os

        from feride_yoldas import models

        if sys.platform != "win32":
            self.skipTest("yalnızca Windows")
        # kendi sürecimizde dener; sürücü desteklemiyorsa False döner ama hata vermez
        self.assertIn(models.lower_gpu_priority(os.getpid()), (True, False))


if __name__ == "__main__":
    unittest.main()
