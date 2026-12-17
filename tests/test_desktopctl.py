#!/usr/bin/env python3
"""Unit tests for the stop explanations, panel and storage logic.

Run: python3 tests/test_desktopctl.py
"""
import importlib.util
import io
import json
import os
import sys
import tempfile
import time
import unittest
from argparse import Namespace
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
TMP = tempfile.mkdtemp()
os.environ["DESKTOP_DATA"] = TMP
os.environ["DESKTOP_RUN"] = os.path.join(TMP, "run")
spec = importlib.util.spec_from_file_location("desktopctl", ROOT / ".devcontainer/desktop/lib/desktopctl.py")
ctl = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ctl)

H = 3600
GB = 1000 ** 3
START = 1_800_000_000.0


def prev(**kw):
    base = {"id": "a", "boot_id": "boot-1", "container_id": "c-1",
            "container_started_at": START, "codespace_started_at": START}
    base.update(kw)
    return base


def cur(**kw):
    base = {"id": "b", "boot_id": "boot-2", "container_id": "c-1"}
    base.update(kw)
    return base


def hb(t, **kw):
    base = {"time": START + t, "session": "a", "mem_total": 16 * GB, "mem_available": 9 * GB,
            "disk_free": 15 * GB, "rdp_connections": 1, "desktop_idle": 20, "presence_task": True}
    base.update(kw)
    return base


GUARD = 2 * GB


class Classify(unittest.TestCase):
    def test_twelve_hour_limit_graceful(self):
        r = ctl.classify(prev(), hb(11.95 * H), {"time": START + 12 * H}, cur(), GUARD)
        self.assertEqual(r["reason"], "lifetime")
        self.assertEqual(r["confidence"], "certain")

    def test_twelve_hour_limit_without_signal(self):
        r = ctl.classify(prev(), hb(11.9 * H), None, cur(), GUARD)
        self.assertEqual(r["reason"], "lifetime")

    def test_rebuild_on_new_machine(self):
        r = ctl.classify(prev(), hb(2 * H), {"time": START + 2 * H}, cur(container_id="c-2"), GUARD)
        self.assertEqual(r["reason"], "rebuild")

    def test_rebuild(self):
        r = ctl.classify(prev(), hb(2 * H), {"time": START + 2 * H}, cur(boot_id="boot-1", container_id="c-2"), GUARD)
        self.assertEqual(r["reason"], "rebuild")

    def test_container_restart_still_analysed(self):
        r = ctl.classify(prev(), hb(2 * H, presence_task=False), {"time": START + 2 * H}, cur(boot_id="boot-1"), GUARD)
        self.assertEqual(r["reason"], "idle-timeout-not-visible")
        self.assertIn("only the container", " ".join(r["details"]))

    def test_idle_timeout_nobody_using_desktop(self):
        r = ctl.classify(prev(), hb(3 * H, desktop_idle=40 * 60), {"time": START + 3 * H}, cur(), GUARD, 30)
        self.assertEqual(r["reason"], "idle-timeout")
        self.assertEqual(r["confidence"], "likely")

    def test_idle_timeout_no_session(self):
        r = ctl.classify(prev(), hb(1 * H, desktop_idle=None, rdp_connections=0), {"time": START + H}, cur(), GUARD)
        self.assertEqual(r["reason"], "idle-timeout")

    def test_idle_timeout_while_working_tab_closed(self):
        r = ctl.classify(prev(), hb(4 * H, presence_task=False), {"time": START + 4 * H}, cur(), GUARD, 30)
        self.assertEqual(r["reason"], "idle-timeout-not-visible")

    def test_stopped_by_github_while_visible(self):
        r = ctl.classify(prev(), hb(4 * H), {"time": START + 4 * H}, cur(), GUARD, 30)
        self.assertEqual(r["reason"], "stopped-by-github")

    def test_short_idle_with_tab_open_is_not_idle_timeout(self):
        # Desktop idle 10 min, tab open, idle timeout 30 min: GitHub saw activity
        # 10 minutes ago, so the 30-minute idle timeout cannot have fired.
        r = ctl.classify(prev(), hb(4 * H, desktop_idle=600), {"time": START + 4 * H}, cur(), GUARD, 30)
        self.assertEqual(r["reason"], "stopped-by-github")

    def test_out_of_memory_abrupt(self):
        r = ctl.classify(prev(), hb(5 * H, mem_available=1.5 * GB), None, cur(), GUARD)
        self.assertEqual(r["reason"], "memory")

    def test_abrupt_with_resources(self):
        r = ctl.classify(prev(), hb(5 * H), None, cur(), GUARD, 30)
        self.assertEqual(r["reason"], "abrupt")
        self.assertFalse(r["graceful"])

    def test_disk_full(self):
        r = ctl.classify(prev(), hb(5 * H, disk_free=100 * 1000 ** 2), None, cur(), GUARD)
        self.assertEqual(r["reason"], "disk-full")

    def test_no_heartbeat(self):
        r = ctl.classify(prev(), None, None, cur(), GUARD)
        self.assertEqual(r["reason"], "unknown")

    def test_details_mention_runtime(self):
        r = ctl.classify(prev(), hb(2 * H), {"time": START + 2 * H}, cur(), GUARD)
        self.assertIn("2h 00m", " ".join(r["details"]))


class Formatting(unittest.TestCase):
    def test_bytes(self):
        self.assertEqual(ctl.fmt_bytes(17.64 * GB), "17.6 GB")
        self.assertEqual(ctl.fmt_bytes(512 * 1000 ** 2), "512 MB")
        self.assertEqual(ctl.fmt_bytes(117 * GB), "117 GB")

    def test_duration(self):
        self.assertEqual(ctl.fmt_duration(11 * H + 42 * 60), "11h 42m")
        self.assertEqual(ctl.fmt_duration(59), "0m")
        self.assertEqual(ctl.fmt_duration(-5), "0m")

    def test_guard_threshold(self):
        self.assertEqual(ctl.guard_threshold(16 * 1024 ** 3), int(16 * 1024 ** 3 * 0.15))
        self.assertEqual(ctl.guard_threshold(8 * 1024 ** 3), 2048 * 1024 * 1024)


class StateFiles(unittest.TestCase):
    def setUp(self):
        for name in ("state", "logs"):
            Path(TMP, name).mkdir(parents=True, exist_ok=True)

    def test_settings_parsing(self):
        Path(TMP, "settings.env").write_text("# c\nCODESPACE_IDLE_TIMEOUT_MINUTES = 45\nX='y'\n")
        self.assertEqual(ctl.idle_timeout_minutes(), 45)
        self.assertEqual(ctl.settings()["X"], "y")
        Path(TMP, "settings.env").unlink()

    def test_fresh_status_without_cache_write_access(self):
        cache = Path(TMP, "state/usage.json")
        self.addCleanup(cache.unlink, missing_ok=True)
        ctl.write_json(cache, {"home": GB})
        out = io.StringIO()
        with patch.object(ctl, "measure_usage", return_value={"home": 2 * GB}), \
                patch.object(ctl, "write_json", side_effect=PermissionError), \
                patch.object(ctl, "desktop_idle_seconds", return_value=None), redirect_stdout(out):
            self.assertEqual(ctl.cmd_status(Namespace(fresh=True)), 0)
        self.assertRegex(out.getvalue(), r"your home folder:\s+2\.0 GB")
        self.assertEqual(ctl.read_json(cache), {"home": GB})

    def test_panel_output(self):
        ctl.write_json(Path(TMP, "state/codespace.json"), {"boot_id": "x", "started_at": time.time() - 2 * H})
        out = io.StringIO()
        with redirect_stdout(out):
            ctl.cmd_panel(None)
        text = out.getvalue()
        self.assertIn("<txt>", text)
        self.assertIn("left", text)
        self.assertIn("9h 5", text)  # about 9h 59m / 9h 58m left
        self.assertIn("<tool>", text)
        self.assertIn("free", text)

    def test_jsonl_rotation_bounded(self):
        path = Path(TMP, "logs/test.jsonl")
        for i in range(500):
            ctl.append_jsonl(path, {"i": i, "pad": "x" * 100}, max_bytes=10_000)
        total = path.stat().st_size + path.with_suffix(".jsonl.1").stat().st_size
        self.assertLess(total, 25_000)
        rows = ctl.read_jsonl(path, 1000)
        self.assertEqual(rows[-1]["i"], 499)

    def test_why_stopped_text(self):
        exp = ctl.classify(prev(), hb(11.99 * H), {"time": START + 12 * H}, cur(), GUARD)
        text = ctl.explain_text(exp)
        self.assertIn("12-hour", text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
