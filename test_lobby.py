"""Offline tests. Never call Steam, UAC, or the real hosts file."""

import contextlib
import io
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import pubg_lobby as app


class HostsTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "hosts"
        self.base = b"# local settings\r\n127.0.0.1 localhost"
        self.file.write_bytes(self.base)
        self.ips = dict.fromkeys(app.DOMAINS, "1.1.1.1")  # fixture only, no DNS requests
        out = contextlib.redirect_stdout(io.StringIO())
        out.__enter__()
        self.addCleanup(out.__exit__, None, None, None)

    def test_roundtrip_and_backup(self):
        app.install(self.file, self.ips)
        self.assertEqual(self.file.read_bytes(), self.base + app.block(self.ips))
        saved = next(self.file.parent.glob("hosts.pubg-*.bak"))
        self.assertEqual(saved.read_bytes(), self.base)
        self.assertTrue(app.remove_entries(self.file))
        self.assertFalse(app.remove_entries(self.file))
        self.assertEqual(self.file.read_bytes(), self.base)

    def test_preserve_new_entries(self):
        app.install(self.file, self.ips)
        tail = b"127.0.0.1 my.test\r\n"
        with self.file.open("ab") as f:
            f.write(tail)
        app.remove_entries(self.file)
        self.assertEqual(self.file.read_bytes(), self.base + tail)

    def test_leave_manual_entry_alone(self):
        manual = self.base + b"\r\n127.0.0.1 " + app.FRONT.upper().encode() + b". # custom"
        self.file.write_bytes(manual)
        with self.assertRaises(RuntimeError):
            app.install(self.file, self.ips)
        self.assertEqual(self.file.read_bytes(), manual)

    def test_refuse_damaged_marker(self):
        damaged = self.base + app.PREFIX + b"bad"
        self.file.write_bytes(damaged)
        with self.assertRaises(RuntimeError):
            app.remove_entries(self.file)
        self.assertEqual(self.file.read_bytes(), damaged)

    def test_invalid_ipv4_and_unexpected_domain(self):
        for value in ("127.0.0.1", "10.0.0.1", "198.18.1.1", "::1", "1.1.1.1\nbad", 123):
            with self.subTest(value=value), self.assertRaises(ValueError):
                app.install(self.file, {**self.ips, app.FRONT: value})
        with self.assertRaises(ValueError):
            app.install(self.file, {**self.ips, "other.test": "1.1.1.1"})
        self.assertEqual(self.file.read_bytes(), self.base)

    def test_corrupted_backup_stops_install(self):
        saved = app.backup(self.file, self.base)
        saved.write_bytes(b"damaged")
        with self.assertRaises(RuntimeError):
            app.install(self.file, self.ips)
        self.assertEqual(self.file.read_bytes(), self.base)

    def test_console_exit_after_dns_failure(self):
        with (
            patch.object(app, "HOSTS", self.file),
            patch.object(app.S, "IsUserAnAdmin", return_value=True),
            patch.object(app, "select_ips", return_value=self.ips),
            patch.object(app, "check_network"),
            patch.object(app, "wait_dns", side_effect=RuntimeError("test DNS failure")),
            patch.object(app, "notify") as notify,
            self.assertRaisesRegex(RuntimeError, "test DNS failure"),
        ):
            app.run_session("test", False)
        notify.assert_not_called()
        self.assertEqual(self.file.read_bytes(), self.base)


class LobbyTests(unittest.TestCase):
    def test_small_response_is_not_a_lobby(self):
        replies = [b"/app/pc-1/index.html", app.ENTRY.encode() + b' src="main.abc.js"', b"x"]
        with patch.object(app, "request", side_effect=replies), self.assertRaises(ValueError):
            app.inspect_server(app.FRONT, "1.1.1.1")

    def test_valid_versioned_lobby(self):
        replies = [
            b"/app/pc-1/index.html",
            app.ENTRY.encode() + b' src="main.abc.js"',
            b"x" * 260000,
        ]
        with patch.object(app, "request", side_effect=replies) as request:
            _, note = app.inspect_server(app.FRONT, "1.1.1.1")
        self.assertIn("pc-1", note)
        self.assertEqual(request.call_args.args[2], "/app/pc-1/main.abc.js")

    def test_check_does_not_launch(self):
        with (
            patch.object(app.sys, "argv", ["pubg_lobby.py", "check"]),
            patch.object(app.S, "IsUserAnAdmin", return_value=False),
            patch.object(app, "check_network"),
            patch.object(app, "select_ips") as probe,
            patch.object(app, "launch") as launch,
            patch.object(app, "install") as install,
        ):
            app.main()
            probe.assert_called_once()
            launch.assert_not_called()
            install.assert_not_called()


if __name__ == "__main__":
    unittest.main()
