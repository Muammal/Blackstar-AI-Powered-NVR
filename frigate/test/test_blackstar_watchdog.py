"""Tests for the Black Star system health watchdog."""

import os
import tempfile
import time
import unittest
from unittest.mock import patch

from frigate.blackstar_watchdog import (
    FACE_PROBLEMS,
    UNKNOWN_WITHOUT_NVR,
    AlertState,
    Issue,
    Settings,
    check_system,
    daily_report_text,
    last_backup_age,
    newest_segment_age,
    records_continuously,
    send,
)

NOW = 1_800_000_000.0


def camera(enabled=True, record=True, continuous=7, name=None):
    cam = {
        "enabled": enabled,
        "record": {"enabled": record, "continuous": {"days": continuous}},
    }
    if name:
        cam["friendly_name"] = name
    return cam


def stats_for(**fps):
    return {
        "cameras": {n: {"camera_fps": v} for n, v in fps.items()},
        "gpu_usages": {"NVIDIA RTX": {"vendor": "nvidia", "gpu": "3%", "mem": "40%"}},
    }


def no_disk(_path):
    return 50.0


def fresh_segment(_camera, _now):
    return 20.0


def no_backup(_now):
    return None


class TestChecks(unittest.TestCase):
    def setUp(self):
        self.settings = Settings()

    def check(self, stats, config, **kw):
        kw.setdefault("segment_age", fresh_segment)
        kw.setdefault("disk_percent", no_disk)
        kw.setdefault("backup_age", no_backup)
        return check_system(stats, config, self.settings, NOW, **kw)

    def test_healthy_system_has_no_issues(self):
        config = {"cameras": {"door": camera(), "yard": camera()}}
        self.assertEqual(self.check(stats_for(door=5, yard=5), config), [])

    def test_nvr_down(self):
        issues = self.check(None, None)
        self.assertEqual([i.key for i in issues], ["nvr"])
        self.assertEqual(issues[0].priority, 5)

    def test_offline_camera_uses_friendly_name(self):
        config = {"cameras": {"door": camera(name="Front door"), "yard": camera()}}
        issues = self.check(stats_for(door=0, yard=5), config)
        self.assertEqual([i.key for i in issues], ["camera:door"])
        self.assertIn("Front door", issues[0].title)

    def test_disabled_camera_is_ignored(self):
        config = {"cameras": {"door": camera(enabled=False)}}
        self.assertEqual(self.check(stats_for(door=0), config), [])

    def test_camera_missing_from_stats_is_offline(self):
        config = {"cameras": {"door": camera()}}
        self.assertEqual(
            [i.key for i in self.check({"cameras": {}}, config)], ["camera:door"]
        )

    def test_recording_stall_only_for_24_7_cameras(self):
        config = {
            "cameras": {
                "always": camera(continuous=7),
                "motion": camera(continuous=0),
                "norec": camera(record=False),
            }
        }
        issues = self.check(
            stats_for(always=5, motion=5, norec=5),
            config,
            segment_age=lambda _c, _n: 900.0,
        )
        self.assertEqual([i.key for i in issues], ["recording:always"])
        self.assertIn("15 min", issues[0].message)

    def test_no_recording_found_at_all(self):
        config = {"cameras": {"door": camera()}}
        issues = self.check(stats_for(door=5), config, segment_age=lambda _c, _n: None)
        self.assertEqual([i.key for i in issues], ["recording:door"])
        self.assertIn("over an hour", issues[0].message)

    def test_offline_camera_is_not_also_a_recording_stall(self):
        config = {"cameras": {"door": camera()}}
        issues = self.check(stats_for(door=0), config, segment_age=lambda _c, _n: None)
        self.assertEqual([i.key for i in issues], ["camera:door"])

    def test_gpu_missing(self):
        stats = stats_for(door=5)
        stats["gpu_usages"] = {"nvidia-gpu": {"vendor": "nvidia", "gpu": "", "mem": ""}}
        issues = self.check(stats, {"cameras": {"door": camera()}})
        self.assertEqual([i.key for i in issues], ["gpu"])

    def test_face_recognition(self):
        config = {"cameras": {"door": camera()}}
        for state in (None, "ok", "empty"):  # None: switched off
            stats = stats_for(door=5)
            if state:
                stats["face_recognition"] = {"state": state}
            self.assertEqual(self.check(stats, config), [], state)
        for state in (*FACE_PROBLEMS, "something new"):
            stats["face_recognition"] = {"state": state}
            issues = self.check(stats, config)
            self.assertEqual([i.key for i in issues], ["face"], state)
            self.assertEqual(issues[0].priority, 5)
            self.assertIn("Nobody is recognized", issues[0].message)

    def test_face_recognition_is_unknown_while_the_nvr_is_down(self):
        state = AlertState(grace=0)
        face = Issue("face", "Face recognition not working", "...")
        self.assertEqual(len(state.update([face], NOW)), 1)
        down = self.check(None, None)
        sent = state.update(down, NOW + 60, UNKNOWN_WITHOUT_NVR)
        self.assertEqual([m.title for m in sent], ["NVR not responding"])

    def test_disk_thresholds(self):
        config = {"cameras": {}}
        warn = self.check(stats_for(), config, disk_percent=lambda p: 92.0)
        self.assertEqual({i.key for i in warn}, {"disk:recordings", "disk:config"})
        self.assertTrue(all(i.priority == 4 for i in warn))
        self.assertIn("nearly full", warn[0].title)

        critical = self.check(
            stats_for(),
            config,
            disk_percent=lambda p: 98.0 if "recordings" in p else 10.0,
        )
        self.assertEqual([i.key for i in critical], ["disk:recordings"])
        self.assertEqual(critical[0].priority, 5)
        self.assertIn("full: 98%", critical[0].title)

    def test_backup_overdue_only_once_set_up(self):
        config = {"cameras": {}}
        self.assertEqual(self.check(stats_for(), config), [])  # never run: no alert
        recent = self.check(stats_for(), config, backup_age=lambda n: 20 * 3600.0)
        self.assertEqual(recent, [])
        late = self.check(stats_for(), config, backup_age=lambda n: 50 * 3600.0)
        self.assertEqual([i.key for i in late], ["backup"])
        self.assertIn("50 hours", late[0].message)

    def test_disk_checked_while_nvr_down(self):
        issues = self.check(None, None, disk_percent=lambda p: 95.0)
        self.assertEqual(
            {i.key for i in issues}, {"nvr", "disk:recordings", "disk:config"}
        )


class TestRecordsContinuously(unittest.TestCase):
    def test_layouts(self):
        self.assertTrue(records_continuously(camera(continuous=7)))
        self.assertFalse(records_continuously(camera(continuous=0)))
        self.assertFalse(records_continuously(camera(record=False)))
        self.assertTrue(
            records_continuously({"record": {"enabled": True, "retain": {"days": 3}}})
        )
        self.assertFalse(records_continuously({}))


class TestSegmentAge(unittest.TestCase):
    def test_finds_newest_segment_in_current_or_previous_hour(self):
        with tempfile.TemporaryDirectory() as root:
            now = time.time()
            stamp = time.gmtime(now - 3600)  # previous hour only
            folder = os.path.join(
                root,
                time.strftime("%Y-%m-%d", stamp),
                time.strftime("%H", stamp),
                "door",
            )
            os.makedirs(folder)
            path = os.path.join(folder, "59.50.mp4")
            open(path, "wb").close()
            os.utime(path, (now - 120, now - 120))

            age = newest_segment_age("door", now, root)
            self.assertAlmostEqual(age, 120, delta=2)
            self.assertIsNone(newest_segment_age("yard", now, root))


class TestLastBackupAge(unittest.TestCase):
    def test_marker_file(self):
        with tempfile.TemporaryDirectory() as root:
            marker = os.path.join(root, ".last-backup")
            self.assertIsNone(last_backup_age(NOW, marker))
            with open(marker, "w") as f:
                f.write(f"{int(NOW - 7200)} blackstar-backup-x.tar.gz.enc\n")
            self.assertEqual(last_backup_age(NOW, marker), 7200)
            with open(marker, "w") as f:
                f.write("garbage")
            self.assertIsNone(last_backup_age(NOW, marker))


class TestAlertState(unittest.TestCase):
    def setUp(self):
        self.state = AlertState(grace=180)
        self.issue = Issue("camera:door", "Camera offline: door", "No video.")

    def test_alert_after_grace_once_then_resolved_once(self):
        self.assertEqual(self.state.update([self.issue], NOW), [])
        self.assertEqual(self.state.update([self.issue], NOW + 120), [])

        sent = self.state.update([self.issue], NOW + 180)
        self.assertEqual([m.title for m in sent], ["Camera offline: door"])
        self.assertEqual(sent[0].tags, "warning")

        self.assertEqual(self.state.update([self.issue], NOW + 240), [])
        self.assertEqual(self.state.open_problems(), [self.issue])

        resolved = self.state.update([], NOW + 300)
        self.assertEqual(
            [m.title for m in resolved], ["Resolved: Camera offline: door"]
        )
        self.assertEqual(self.state.update([], NOW + 360), [])

    def test_short_glitch_sends_nothing(self):
        self.state.update([self.issue], NOW)
        self.assertEqual(self.state.update([], NOW + 60), [])
        # the timer restarts after a clear check
        self.assertEqual(self.state.update([self.issue], NOW + 120), [])
        self.assertEqual(self.state.update([self.issue], NOW + 250), [])

    def test_unknown_keys_keep_their_state(self):
        self.state.update([self.issue], NOW)
        self.state.update([self.issue], NOW + 200)  # alerted
        nvr = Issue("nvr", "NVR not responding", "...", 5)

        # NVR goes down: the camera state is unknown, so no false "resolved"
        sent = self.state.update([nvr], NOW + 260, unknown=("camera:",))
        self.assertEqual(sent, [])
        sent = self.state.update([nvr], NOW + 500, unknown=("camera:",))
        self.assertEqual([m.title for m in sent], ["NVR not responding"])

        # NVR back and the camera works again: both resolve
        sent = self.state.update([], NOW + 560)
        self.assertEqual(
            sorted(m.title for m in sent),
            ["Resolved: Camera offline: door", "Resolved: NVR not responding"],
        )


class TestDailyReport(unittest.TestCase):
    def test_all_ok(self):
        config = {"cameras": {"door": camera(), "yard": camera(), "off": camera(False)}}
        msg = daily_report_text(
            stats_for(door=5, yard=5), config, [], no_disk, lambda n: 3 * 3600.0, NOW
        )
        self.assertEqual(msg.title, "Daily check: all OK")
        self.assertIn("Last backup 3 h ago", msg.message)
        self.assertIn("2 of 2", msg.message)
        self.assertIn("50% full", msg.message)

    def test_open_problems_are_listed(self):
        config = {"cameras": {"door": camera()}}
        problem = Issue("camera:door", "Camera offline: door", "...")
        msg = daily_report_text(
            stats_for(door=0), config, [problem], no_disk, no_backup
        )
        self.assertIn("Backups: not set up", msg.message)
        self.assertEqual(msg.title, "Daily check: attention needed")
        self.assertIn("0 of 1", msg.message)
        self.assertIn("Camera offline: door", msg.message)

    def test_face_recognition_line(self):
        config = {"cameras": {"door": camera()}}
        for state, text in (
            ("ok", "Face recognition works."),
            ("empty", "Nobody is enrolled"),
            ("loading", "Face recognition does not work."),
        ):
            stats = {**stats_for(door=5), "face_recognition": {"state": state}}
            msg = daily_report_text(stats, config, [], no_disk, no_backup, NOW)
            self.assertIn(text, msg.message)
        msg = daily_report_text(stats_for(door=5), config, [], no_disk, no_backup, NOW)
        self.assertNotIn("recognition", msg.message)

    def test_nvr_down(self):
        msg = daily_report_text(None, None, [], no_disk)
        self.assertIn("not responding", msg.title)


class TestSettingsAndSend(unittest.TestCase):
    def test_from_env(self):
        s = Settings.from_env(
            {
                "FRIGATE_NTFY_TOKEN": "tk_abc",
                "BLACKSTAR_SITE_NAME": "HQ",
                "BLACKSTAR_WATCHDOG_GRACE": "60",
                "BLACKSTAR_WATCHDOG_DAILY_REPORT": "off",
                "BLACKSTAR_WATCHDOG_DISK_WARN": "85",
            }
        )
        self.assertEqual(s.ntfy_token, "tk_abc")
        self.assertEqual(s.site_name, "HQ")
        self.assertEqual(s.grace, 60)
        self.assertIsNone(s.daily_report)
        self.assertEqual(s.disk_warn, 85.0)

    def test_placeholder_token_is_not_sent(self):
        self.assertIsNone(
            Settings.from_env({"FRIGATE_NTFY_TOKEN": "change-me"}).ntfy_token
        )
        self.assertEqual(Settings.from_env({}).daily_report, "08:00")

    def test_send_headers(self):
        settings = Settings(ntfy_token="tk_abc", site_name="مقر")
        msg = daily_report_text(None, None, [], no_disk)
        with patch("frigate.blackstar_watchdog.requests.post") as post:
            post.return_value.ok = True
            self.assertTrue(send(settings, msg))
        url = post.call_args.args[0]
        headers = post.call_args.kwargs["headers"]
        self.assertEqual(url, "http://ntfy/security-alerts")
        self.assertEqual(headers["Authorization"], "Bearer tk_abc")
        self.assertTrue(headers["Title"].startswith("=?UTF-8?B?"))  # Arabic site name
        self.assertEqual(headers["Priority"], "4")


if __name__ == "__main__":
    unittest.main()
