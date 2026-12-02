import unittest

from tests import helpers

helpers.service_path("aggregator")
from common import keys, timeutil  # noqa: E402

TS = 1773042157     # 2026-03-09T07:42:37Z


class TimeBuckets(unittest.TestCase):
    def test_labels(self):
        self.assertEqual(timeutil.day(TS), "2026-03-09")
        self.assertEqual(timeutil.minute_label(TS), "07:42")
        self.assertEqual(timeutil.hour_label(TS), "07")
        self.assertEqual(timeutil.date_path(TS), "2026/03/09")
        self.assertEqual(timeutil.iso(TS), "2026-03-09T07:42:37Z")

    def test_starts(self):
        self.assertEqual(timeutil.minute_start(TS) % 60, 0)
        self.assertEqual(timeutil.hour_start(TS) % 3600, 0)
        self.assertEqual(TS - timeutil.minute_start(TS), 37)

    def test_keys(self):
        self.assertEqual(keys.partition("dev-0007", TS), "dev-0007#2026-03-09")
        self.assertEqual(keys.minute_sort(TS, "rssi"), "07:42#rssi")
        self.assertEqual(keys.hour_sort(TS, "rssi"), "07#rssi")
        self.assertEqual(keys.metric_of("07:42#energy_wh"), "energy_wh")


if __name__ == "__main__":
    unittest.main()
