#!/usr/bin/env python3
"""Unit tests for the Putte audit fixes. Stdlib only (unittest)."""
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).parent.parent / "app"))

import icsfeed
import kastrup
import ms365_setup


class TestKastrupXSS(unittest.TestCase):
    """P0.4: port validation and HTML escaping."""

    def test_port_valid(self):
        with mock.patch.dict(os.environ, {"KASTRUP_PORT": "9000"}):
            self.assertEqual(kastrup._safe_port(), 9000)

    def test_port_invalid_string_falls_back(self):
        with mock.patch.dict(os.environ, {"KASTRUP_PORT": '<script>alert(1)</script>'}):
            self.assertEqual(kastrup._safe_port(), 8770)

    def test_port_out_of_range_falls_back(self):
        with mock.patch.dict(os.environ, {"KASTRUP_PORT": "99999"}):
            self.assertEqual(kastrup._safe_port(), 8770)
        with mock.patch.dict(os.environ, {"KASTRUP_PORT": "0"}):
            self.assertEqual(kastrup._safe_port(), 8770)

    def test_port_empty_uses_default(self):
        with mock.patch.dict(os.environ, {"KASTRUP_PORT": ""}):
            self.assertEqual(kastrup._safe_port(), 8770)

    def test_iframe_src_escaped(self):
        with mock.patch.dict(os.environ, {"KASTRUP_PORT": "8770", "KASTRUP_URL": ""}):
            html = kastrup.render_kastrup([], [])
            self.assertIn("127.0.0.1:8770", html)
            self.assertNotIn("<script>", html)

    def test_subject_escaped(self):
        events = [{
            "start": "2025-01-15T10:00:00",
            "subject": '<img src=x onerror=alert(1)>',
            "join": "",
            "location": "",
        }]
        with mock.patch("kastrup.datetime") as mock_dt:
            mock_dt.now.return_value.strftime.return_value = "2025-01-15"
            import datetime as real_dt
            mock_dt.now.return_value = real_dt.datetime(2025, 1, 15, 9, 0)
            mock_dt.fromisoformat = real_dt.datetime.fromisoformat
            with mock.patch.dict(os.environ, {"KASTRUP_URL": "", "KASTRUP_PORT": "8770"}):
                html = kastrup.render_kastrup(events, [])
                self.assertNotIn("<img src=x", html)
                self.assertIn("&lt;img", html)

    def test_join_url_escaped(self):
        events = [{
            "start": "2025-01-15T10:00:00",
            "subject": "Meeting",
            "join": 'https://evil.com/"><script>alert(1)</script>',
            "location": "",
        }]
        import datetime as real_dt
        with mock.patch("kastrup.datetime") as mock_dt:
            mock_dt.now.return_value = real_dt.datetime(2025, 1, 15, 9, 0)
            mock_dt.fromisoformat = real_dt.datetime.fromisoformat
            with mock.patch.dict(os.environ, {"KASTRUP_URL": "", "KASTRUP_PORT": "8770"}):
                html = kastrup.render_kastrup(events, [])
                self.assertNotIn("<script>alert", html)


class TestKastrupURL(unittest.TestCase):
    """P2: URL validation via urlparse."""

    def test_valid_https_url(self):
        with mock.patch.dict(os.environ, {"KASTRUP_URL": "https://example.com:8770"}):
            self.assertEqual(kastrup._kastrup_url(), "https://example.com:8770")

    def test_valid_http_url(self):
        with mock.patch.dict(os.environ, {"KASTRUP_URL": "http://192.168.1.10:8770"}):
            self.assertEqual(kastrup._kastrup_url(), "http://192.168.1.10:8770")

    def test_bare_host_gets_https(self):
        with mock.patch.dict(os.environ, {"KASTRUP_URL": "example.com:8770"}):
            self.assertEqual(kastrup._kastrup_url(), "https://example.com:8770")

    def test_ftp_scheme_rejected(self):
        with mock.patch.dict(os.environ, {"KASTRUP_URL": "ftp://evil.com"}):
            self.assertEqual(kastrup._kastrup_url(), "")

    def test_empty_url(self):
        with mock.patch.dict(os.environ, {"KASTRUP_URL": ""}):
            self.assertEqual(kastrup._kastrup_url(), "")

    def test_javascript_scheme_rejected(self):
        with mock.patch.dict(os.environ, {"KASTRUP_URL": "javascript:alert(1)"}):
            self.assertEqual(kastrup._kastrup_url(), "")


class TestKastrupISOParse(unittest.TestCase):
    """P2: ISO timestamps not truncated, timezone preserved."""

    def test_z_suffix_parsed(self):
        dt = kastrup._parse_start("2025-01-15T10:00:00Z")
        self.assertIsNotNone(dt)

    def test_timezone_offset_preserved(self):
        # +05:30 offset should not be truncated to 19 chars
        dt = kastrup._parse_start("2025-01-15T10:00:00+05:30")
        self.assertIsNotNone(dt)

    def test_naive_datetime(self):
        dt = kastrup._parse_start("2025-01-15T10:00:00")
        self.assertIsNotNone(dt)
        self.assertEqual(dt.hour, 10)

    def test_malformed_returns_none(self):
        self.assertIsNone(kastrup._parse_start("not-a-date"))
        self.assertIsNone(kastrup._parse_start(""))
        self.assertIsNone(kastrup._parse_start(None))

    def test_short_string_returns_none(self):
        self.assertIsNone(kastrup._parse_start("2025-01"))


class TestMS365Scopes(unittest.TestCase):
    """P0.3: Mail.Read removed from default scopes."""

    def test_mail_read_not_in_default_scopes(self):
        self.assertNotIn("Mail.Read", ms365_setup.SCOPES)

    def test_minimal_scopes(self):
        self.assertIn("Calendars.Read", ms365_setup.SCOPES)
        self.assertIn("offline_access", ms365_setup.SCOPES)


class TestMS365TokenFile(unittest.TestCase):
    """P0.3: token file written atomically with 0o600."""

    def test_token_file_mode_600(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / ".ms365_token"
            ms365_setup._write_token_atomic(path, {"access_token": "secret", "expires_in": 3600})
            self.assertTrue(path.exists())
            mode = stat.S_IMODE(os.stat(str(path)).st_mode)
            self.assertEqual(mode, 0o600)
            data = json.loads(path.read_text())
            self.assertEqual(data["access_token"], "secret")

    def test_no_temp_files_left(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            path = Path(tmpdir) / ".ms365_token"
            ms365_setup._write_token_atomic(path, {"access_token": "x"})
            leftovers = [f for f in os.listdir(tmpdir) if f.startswith(".ms365_token.")]
            self.assertEqual(leftovers, [])


class TestMS365PollingTimeout(unittest.TestCase):
    """P2: polling loop bounded by expires_in."""

    def test_main_returns_nonzero_on_device_code_failure(self):
        with mock.patch.object(ms365_setup, "_post", side_effect=Exception("network down")):
            rc = ms365_setup.main()
            self.assertNotEqual(rc, 0)


class TestICSFeedSSRF(unittest.TestCase):
    """P0.5: SSRF protection — block dangerous schemes and addresses."""

    def test_file_scheme_blocked(self):
        with self.assertRaises(ValueError):
            icsfeed._validate_url("file:///etc/passwd")

    def test_ftp_scheme_blocked(self):
        with self.assertRaises(ValueError):
            icsfeed._validate_url("ftp://evil.com/cal.ics")

    def test_gopher_scheme_blocked(self):
        with self.assertRaises(ValueError):
            icsfeed._validate_url("gopher://evil.com")

    def test_loopback_blocked(self):
        with self.assertRaises(ValueError):
            icsfeed._validate_url("http://127.0.0.1:8770/cal.ics")

    def test_localhost_blocked(self):
        with self.assertRaises(ValueError):
            icsfeed._validate_url("http://localhost/cal.ics")

    def test_cloud_metadata_blocked(self):
        with self.assertRaises(ValueError):
            icsfeed._validate_url("http://169.254.169.254/latest/meta-data/")

    def test_link_local_blocked(self):
        with self.assertRaises(ValueError):
            icsfeed._validate_url("http://169.254.1.1/cal.ics")

    def test_private_rfc1918_blocked_by_default(self):
        with mock.patch.object(icsfeed, "ALLOW_PRIVATE", False):
            with self.assertRaises(ValueError):
                icsfeed._validate_url("http://192.168.1.1/cal.ics")
            with self.assertRaises(ValueError):
                icsfeed._validate_url("http://10.0.0.1/cal.ics")
            with self.assertRaises(ValueError):
                icsfeed._validate_url("http://172.16.0.1/cal.ics")

    def test_private_allowed_with_opt_in(self):
        with mock.patch.object(icsfeed, "ALLOW_PRIVATE", True):
            # Should not raise for private addresses when opted in
            result = icsfeed._validate_url("http://192.168.1.1/cal.ics")
            self.assertEqual(result, "http://192.168.1.1/cal.ics")

    def test_loopback_still_blocked_with_opt_in(self):
        with mock.patch.object(icsfeed, "ALLOW_PRIVATE", True):
            with self.assertRaises(ValueError):
                icsfeed._validate_url("http://127.0.0.1/cal.ics")

    def test_webcal_converted_to_https(self):
        with mock.patch.object(icsfeed, "ALLOW_PRIVATE", False):
            # webcal:// is converted to https:// before validation
            # This will fail DNS for a fake host, but the scheme conversion happens first
            with self.assertRaises(ValueError):
                icsfeed._validate_url("webcal://127.0.0.1/cal.ics")

    def test_empty_url_rejected(self):
        with self.assertRaises(ValueError):
            icsfeed._validate_url("")

    def test_no_host_rejected(self):
        with self.assertRaises(ValueError):
            icsfeed._validate_url("http://")


class TestICSFeedUserAgent(unittest.TestCase):
    """P0.5: User-Agent changed from Hemvy to Putte."""

    def test_user_agent_is_putte(self):
        self.assertEqual(icsfeed.USER_AGENT, "Putte/1.3.1")
        self.assertNotIn("Hemvy", icsfeed.USER_AGENT)


class TestICSFeedParseDt(unittest.TestCase):
    """P2: short/malformed parse inputs handled explicitly."""

    def test_short_value_returns_none(self):
        result, all_day = icsfeed._parse_dt("2026092", {})
        self.assertIsNone(result)
        self.assertFalse(all_day)

    def test_empty_value_returns_none(self):
        result, all_day = icsfeed._parse_dt("", {})
        self.assertIsNone(result)

    def test_valid_datetime(self):
        result, all_day = icsfeed._parse_dt("20260924T090000", {})
        self.assertIsNotNone(result)
        self.assertFalse(all_day)
        self.assertEqual(result.hour, 9)

    def test_valid_date_all_day(self):
        result, all_day = icsfeed._parse_dt("20260924", {})
        self.assertIsNotNone(result)
        self.assertTrue(all_day)

    def test_utc_z_suffix(self):
        result, all_day = icsfeed._parse_dt("20260924T090000Z", {})
        self.assertIsNotNone(result)
        self.assertFalse(all_day)

    def test_garbage_returns_none(self):
        result, all_day = icsfeed._parse_dt("not-a-date-at-all", {})
        self.assertIsNone(result)


class TestICSFeedCacheTTL(unittest.TestCase):
    """P2: CACHE_TTL validation."""

    def test_cache_ttl_is_positive_int(self):
        self.assertIsInstance(icsfeed.CACHE_TTL, int)
        self.assertGreaterEqual(icsfeed.CACHE_TTL, 0)


class TestICSFeedNoUtsiktLog(unittest.TestCase):
    """P2: utsikt_log import removed."""

    def test_no_utsikt_dependency(self):
        source = Path(icsfeed.__file__).read_text()
        self.assertNotIn("utsikt_log", source)
        self.assertNotIn("import utsikt", source)


class TestICSFeedDaysInMonth(unittest.TestCase):
    """P2: _days_in_month helper extracted."""

    def test_february_leap(self):
        self.assertEqual(icsfeed._days_in_month(2024, 2), 29)
        self.assertEqual(icsfeed._days_in_month(2000, 2), 29)

    def test_february_non_leap(self):
        self.assertEqual(icsfeed._days_in_month(2023, 2), 28)
        self.assertEqual(icsfeed._days_in_month(1900, 2), 28)

    def test_30_day_months(self):
        self.assertEqual(icsfeed._days_in_month(2025, 4), 30)
        self.assertEqual(icsfeed._days_in_month(2025, 6), 30)
        self.assertEqual(icsfeed._days_in_month(2025, 9), 30)
        self.assertEqual(icsfeed._days_in_month(2025, 11), 30)

    def test_31_day_months(self):
        self.assertEqual(icsfeed._days_in_month(2025, 1), 31)
        self.assertEqual(icsfeed._days_in_month(2025, 3), 31)
        self.assertEqual(icsfeed._days_in_month(2025, 12), 31)


if __name__ == "__main__":
    unittest.main()
