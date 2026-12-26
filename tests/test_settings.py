"""Settings: storage, validation, and how they change what the commands do."""
import json
import os
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from helpers import AgeTestCase, make_zip
from vinezip import history, settings


class SettingsFile(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._env = mock.patch.dict(os.environ, {"VINEZIP_HOME": self.tmp})
        self._env.start()

    def tearDown(self):
        self._env.stop()
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_defaults_when_no_file(self):
        s = settings.load()
        self.assertEqual((s.log, s.after_pass, s.check, s.theme), ("forever", "ask", "full", "system"))
        self.assertEqual(s.key_path(), Path.home() / "Downloads" / "key.txt")
        self.assertEqual(s.warnings, [])

    def test_save_and_load_round_trip_is_atomic(self):
        s = settings.load()
        self.assertIsNone(settings.set_value(s, "log", "30"))
        self.assertIsNone(settings.set_value(s, "after-pass", "never"))
        settings.save(s)
        again = settings.load()
        self.assertEqual((again.log, again.after_pass), ("30", "never"))
        self.assertEqual([p.name for p in Path(self.tmp).iterdir()], ["settings.json"])  # no temp files left

    def test_invalid_values_are_refused(self):
        s = settings.load()
        self.assertIn("isn't allowed", settings.set_value(s, "log", "7"))
        self.assertIn("unknown setting", settings.set_value(s, "colour", "red"))
        self.assertIn("isn't allowed", settings.set_value(s, "key_dir", "bad\x00path"))
        self.assertEqual(s.log, "forever")

    def test_corrupt_file_falls_back_to_defaults_with_warning(self):
        settings.settings_path().write_text("{not json", encoding="utf-8")
        s = settings.load()
        self.assertEqual(s.log, "forever")
        self.assertTrue(any("damaged" in w for w in s.warnings))

    def test_one_bad_value_only_resets_that_value(self):
        settings.settings_path().write_text(json.dumps({"log": "30", "check": "sometimes", "theme": 5}), encoding="utf-8")
        s = settings.load()
        self.assertEqual(s.log, "30")
        self.assertEqual((s.check, s.theme), ("full", "system"))
        self.assertEqual(len(s.warnings), 2)

    def test_unknown_keys_are_ignored(self):
        settings.settings_path().write_text(json.dumps({"log": "90", "future_option": True}), encoding="utf-8")
        s = settings.load()
        self.assertEqual(s.log, "90")
        self.assertEqual(s.warnings, [])


def write_log(records):
    path = history.log_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("".join(json.dumps(r) + "\n" for r in records), encoding="utf-8")


def ago(days):
    return (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")


class SettingsInAction(AgeTestCase, unittest.TestCase):
    def backup(self):
        return self.age_encrypt(make_zip(self.root / "b.zip", [("a.txt", b"a")]))

    def test_settings_command_shows_and_changes(self):
        code, out = self.run_cli("settings", "log=30", "check=quick")
        self.assertEqual(code, 0, out)
        self.assertIn("Saved.", out)
        self.assertIn("log         = 30", out)
        code, out = self.run_cli("settings", "log=7")
        self.assertEqual(code, 2)
        self.assertIn("isn't allowed", out)
        self.assertEqual(settings.load().log, "30")  # a bad change saves nothing
        code, out = self.run_cli("settings", "reset")
        self.assertEqual(settings.load().log, "forever")

    def test_log_30_days_trims_old_entries(self):
        write_log([{"time": ago(40), "backup": "old.age"}, {"time": ago(10), "backup": "recent.age"}])
        self.run_cli("settings", "log=30")
        self.run_cli("verify", self.backup(), "--key", self.key, "--no-delete")
        names = [r["backup"] for r in history.read_all()]
        self.assertEqual(names, ["recent.age", "b.zip.age"])

    def test_dont_keep_a_log_deletes_it(self):
        write_log([{"time": ago(1), "backup": "x.age"}])
        self.run_cli("settings", "log=none")
        self.run_cli("verify", self.backup(), "--key", self.key, "--no-delete")
        self.assertFalse(history.log_path().exists())

    def test_after_pass_always_deletes_key_without_asking(self):
        self.keep_a_key_copy()
        self.run_cli("settings", "after_pass=always")
        code, out = self.run_cli("verify", self.backup(), "--key", self.key)
        self.assertEqual(code, 0, out)
        self.assertFalse(self.key.exists())

    def test_no_delete_flag_beats_always_setting(self):
        self.run_cli("settings", "after_pass=always")
        self.run_cli("verify", self.backup(), "--key", self.key, "--no-delete")
        self.assertTrue(self.key.exists())

    def test_after_pass_never_keeps_key_and_reminds(self):
        self.run_cli("settings", "after_pass=never")
        code, out = self.run_cli("verify", self.backup(), "--key", self.key)
        self.assertEqual(code, 0, out)
        self.assertTrue(self.key.exists())
        self.assertIn("Reminder:", out)

    def test_delete_after_flag_beats_never_setting(self):
        self.keep_a_key_copy()
        self.run_cli("settings", "after_pass=never")
        self.run_cli("verify", self.backup(), "--key", self.key, "--delete-after")
        self.assertFalse(self.key.exists())

    def test_check_quick_setting_and_full_override(self):
        self.run_cli("settings", "check=quick")
        code, out = self.run_cli("verify", self.backup(), "--key", self.key, "--no-delete")
        self.assertIn("checked in place", out)
        code, out = self.run_cli("verify", self.root / "b.zip.age", "--key", self.key, "--no-delete", "--full")
        self.assertIn("files checked (", out)

    def test_check_ask_runs_full_when_nobody_can_answer(self):
        self.run_cli("settings", "check=ask")
        code, out = self.run_cli("verify", self.backup(), "--key", self.key, "--no-delete")
        self.assertEqual(code, 0, out)
        self.assertIn("files checked (", out)

    def test_key_found_in_key_folder_without_flag(self):
        keys = self.root / "keys"
        keys.mkdir()
        shutil.copy(self.key, keys / "key.txt")
        self.run_cli("settings", f"key_dir={keys}")
        code, out = self.run_cli("verify", self.backup(), "--no-delete")
        self.assertEqual(code, 0, out)

    def test_missing_key_in_key_folder_is_explained(self):
        empty = self.root / "nokeys"
        empty.mkdir()
        self.run_cli("settings", f"key_dir={empty}")
        code, out = self.run_cli("verify", self.backup())
        self.assertEqual(code, 2)
        self.assertIn("Key file not found", out)
        self.assertIn(str(empty / "key.txt"), out)

    def test_corrupt_settings_never_block_a_check(self):
        settings.settings_path().parent.mkdir(parents=True, exist_ok=True)
        settings.settings_path().write_text("garbage", encoding="utf-8")
        code, out = self.run_cli("verify", self.backup(), "--key", self.key, "--no-delete")
        self.assertEqual(code, 0, out)
        self.assertIn("(settings:", out)


if __name__ == "__main__":
    unittest.main()
