import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from hermes_bag.anthropic_usage import fetch_hermes_provider_usage, usage_snapshot_from_hermes_usage
from hermes_bag.usage_budget import UsageBand, classify_usage

# Shape observed from `hermes usage --provider anthropic --json` on 2026-11-06.
SAMPLE = {
    "provider": "anthropic",
    "source": "oauth_usage_api",
    "title": "Account limits",
    "plan": None,
    "fetched_at": "2026-11-06T23:05:02.757138+00:00",
    "windows": [
        {"label": "Current week", "used_percent": 22.0, "resets_at": "2026-11-09T13:59:59.669179+00:00", "detail": None},
    ],
    "details": [],
    "unavailable_reason": None,
}


class AnthropicUsageTests(unittest.TestCase):
    def test_maps_hermes_usage_payload_to_abundant_runtime_snapshot(self):
        snapshot = usage_snapshot_from_hermes_usage(SAMPLE)

        self.assertIsNotNone(snapshot)
        self.assertEqual(snapshot.provider, "anthropic")
        self.assertEqual(snapshot.runtime, "anthropic")
        self.assertEqual(snapshot.observed_at, SAMPLE["fetched_at"])
        self.assertEqual(snapshot.windows[0].name, "weekly")
        self.assertEqual(snapshot.windows[0].used_percent, 22.0)
        self.assertEqual(snapshot.windows[0].remaining_percent, 78.0)
        self.assertEqual(classify_usage(snapshot).band, UsageBand.NORMAL)

    def test_abundant_profile_only_throttles_near_the_floor(self):
        for used, expected in ((80.0, UsageBand.NORMAL), (86.0, UsageBand.CAUTION), (96.0, UsageBand.CONSERVE), (99.0, UsageBand.CRITICAL)):
            payload = dict(SAMPLE, windows=[dict(SAMPLE["windows"][0], used_percent=used)])
            with self.subTest(used=used):
                self.assertEqual(classify_usage(usage_snapshot_from_hermes_usage(payload)).band, expected)

    def test_unavailable_payload_yields_no_snapshot(self):
        self.assertIsNone(usage_snapshot_from_hermes_usage(dict(SAMPLE, unavailable_reason="not logged in")))

    def test_window_less_payload_stays_normal_for_abundant_runtime(self):
        snapshot = usage_snapshot_from_hermes_usage(dict(SAMPLE, windows=[]))

        self.assertIsNotNone(snapshot)
        self.assertEqual(snapshot.windows, ())
        self.assertEqual(classify_usage(snapshot).band, UsageBand.NORMAL)

    def test_fetch_uses_hermes_cli_and_degrades_to_none(self):
        self.assertIsNone(fetch_hermes_provider_usage(hermes_bin="/nonexistent/hermes-bin"))
        with TemporaryDirectory() as tmp:
            fake = Path(tmp) / "hermes"
            fake.write_text("#!/bin/sh\nprintf '%s' '" + json.dumps(SAMPLE) + "'\n", encoding="utf-8")
            fake.chmod(0o755)
            snapshot = fetch_hermes_provider_usage(hermes_bin=str(fake))
            self.assertIsNotNone(snapshot)
            self.assertEqual(snapshot.windows[0].name, "weekly")
            self.assertIn("usage --provider anthropic", snapshot.source)
            broken = Path(tmp) / "broken"
            broken.write_text("#!/bin/sh\necho not-json\n", encoding="utf-8")
            broken.chmod(0o755)
            self.assertIsNone(fetch_hermes_provider_usage(hermes_bin=str(broken)))


if __name__ == "__main__":
    unittest.main()
