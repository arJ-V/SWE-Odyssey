"""Loudness on a simulated signal: gated integrated loudness, range, peak, and the gain to a reference."""

from __future__ import annotations

import math
import unittest

from tests.analyze import analyze_env


def tone(level: float, length: int) -> bytes:
    """A square wave at `level` of full scale (0..1): samples of +level and -level."""
    step = round(127 * level)
    return bytes(128 + (step if i % 2 else -step) for i in range(length))


class Loudness(unittest.TestCase):
    def setUp(self):
        self.stack = analyze_env.Stack()
        self.loudness = self.stack.loudness

    def tearDown(self):
        self.stack.close()

    def test_silence_has_no_loudness(self):
        found = self.loudness.measure(bytes([128]) * 10000, 10000)
        self.assertTrue(found["silent"])
        self.assertNotIn("integrated_lufs", found)
        self.assertIsNone(found["sample_peak_dbfs"])

    def test_a_full_scale_square_wave(self):
        found = self.loudness.measure(tone(1.0, 20000), 10000)
        power = (127 / 128) ** 2
        self.assertAlmostEqual(found["integrated_lufs"], round(-0.691 + 10 * math.log10(power), 1), places=1)
        self.assertEqual(found["range_lu"], 0.0)
        self.assertEqual(found["sample_peak_dbfs"], round(20 * math.log10(127 / 128), 1))
        self.assertEqual(found["blocks"], 97)            # 100 steps of 100 ms, 400 ms blocks every 100 ms

    def test_half_the_amplitude_is_six_decibels_lower(self):
        full = self.loudness.measure(tone(1.0, 20000), 10000)["integrated_lufs"]
        half = self.loudness.measure(tone(0.5, 20000), 10000)["integrated_lufs"]
        self.assertAlmostEqual(full - half, 6.0, delta=0.15)

    def test_quiet_passages_are_gated_out(self):
        # 10 s loud, 10 s at a hundredth: the relative gate leaves the quiet half out
        loud = self.loudness.measure(tone(1.0, 10000), 10000)["integrated_lufs"]
        mixed = self.loudness.measure(tone(1.0, 10000) + tone(0.01, 10000), 20000)
        self.assertAlmostEqual(mixed["integrated_lufs"], loud, delta=0.2)
        self.assertLess(mixed["gated_blocks"], mixed["blocks"])

    def test_range_spans_loud_and_moderate_passages(self):
        found = self.loudness.measure(tone(1.0, 15000) + tone(0.5, 15000), 30000)
        self.assertAlmostEqual(found["range_lu"], 6.0, delta=0.6)

    def test_gain_to_the_reference(self):
        found = self.loudness.measure(tone(0.5, 20000), 10000, -16.0)
        self.assertEqual(found["reference_lufs"], -16.0)
        self.assertAlmostEqual(found["gain_db"], -16.0 - found["integrated_lufs"], places=1)
        self.assertEqual(self.loudness.reference(None), -23.0)
        for bad in (-50, 0, "loud", False):
            with self.assertRaises(self.loudness.BadSetting):
                self.loudness.reference(bad)

    def test_nothing_to_measure(self):
        self.assertTrue(self.loudness.measure(b"", 10000)["silent"])
        self.assertTrue(self.loudness.measure(tone(1.0, 100), None)["silent"])


if __name__ == "__main__":
    unittest.main()
