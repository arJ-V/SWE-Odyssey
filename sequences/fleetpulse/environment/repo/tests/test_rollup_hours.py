import unittest

from tests import helpers

helpers.service_path("rollup")
import handler  # noqa: E402

HOUR = 1773039600       # 2026-03-09T07:00:00Z


class HoursToRoll(unittest.TestCase):
    def test_hour_in_progress(self):
        self.assertEqual(handler.hours_to_roll(HOUR + 1800), [HOUR])

    def test_closing_the_previous_hour(self):
        self.assertEqual(handler.hours_to_roll(HOUR + 120), [HOUR - 3600, HOUR])


if __name__ == "__main__":
    unittest.main()
