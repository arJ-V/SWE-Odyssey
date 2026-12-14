"""Scene detection on simulated video: cuts where the picture changes, scenes no shorter than two
seconds, the threshold a client may set, the scene list capped."""

from __future__ import annotations

import unittest

from tests.analyze import analyze_env
from tests.analyze.analyze_env import blocks, spread


class Scenes(unittest.TestCase):
    def setUp(self):
        self.stack = analyze_env.Stack()
        self.scenes = self.stack.scenes

    def tearDown(self):
        self.stack.close()

    def test_a_steady_picture_is_one_scene(self):
        found = self.scenes.detect(spread(20000), 30000)
        self.assertEqual(found, {"count": 1, "scenes": [{"index": 0, "start_ms": 0, "end_ms": 30000}]})

    def test_cuts_fall_where_the_picture_changes(self):
        # three pictures of 10 s each in a 30 s video
        found = self.scenes.detect(blocks((10, 6000), (130, 6000), (250, 6000)), 30000)
        self.assertEqual(found["count"], 3)
        starts = [s["start_ms"] for s in found["scenes"]]
        self.assertEqual(starts, [0, 10000, 20000])
        self.assertEqual([s["end_ms"] for s in found["scenes"]], [10000, 20000, 30000])
        self.assertNotIn("cut", found["scenes"][0])
        self.assertTrue(all(0.35 <= s["cut"] <= 1 for s in found["scenes"][1:]))

    def test_no_scene_is_shorter_than_two_seconds(self):
        # a one-second flash in the middle of a 30 s video, and one at the very end
        payload = blocks((10, 9000), (250, 600), (10, 8400), (250, 300))
        found = self.scenes.detect(payload, 30000)
        lengths = [s["end_ms"] - s["start_ms"] for s in found["scenes"]]
        self.assertTrue(all(length >= self.scenes.MIN_SCENE_MS for length in lengths), lengths)
        self.assertEqual(sum(lengths), 30000)

    def test_the_threshold_decides_what_is_a_cut(self):
        # two pictures that share half their brightness: a weak cut
        payload = blocks((10, 5000), (40, 5000)) + blocks((10, 5000), (200, 5000))
        weak = spread(10000, 0, 63) + spread(10000, 32, 95)
        low = self.scenes.detect(weak, 20000, 0.2)
        high = self.scenes.detect(weak, 20000, 0.9)
        self.assertEqual(low["count"], 2)
        self.assertEqual(high["count"], 1)
        self.assertGreaterEqual(self.scenes.detect(payload, 20000)["count"], 2)

    def test_threshold_settings(self):
        self.assertEqual(self.scenes.threshold(None), self.scenes.DEFAULT_THRESHOLD)
        self.assertEqual(self.scenes.threshold(0.5), 0.5)
        for bad in (0, 1.5, "0.4", True, [0.4]):
            with self.assertRaises(self.scenes.BadSetting):
                self.scenes.threshold(bad)

    def test_the_same_original_gives_the_same_scenes(self):
        payload = blocks((10, 3000), (250, 3000)) * 5
        self.assertEqual(self.scenes.detect(payload, 60000), self.scenes.detect(payload, 60000))

    def test_short_samples_use_fewer_frames(self):
        # 300 bytes cannot give a 60 s video a frame every 500 ms: fewer, wider frames
        frames = self.scenes.windows(spread(300), 60000)
        self.assertEqual(len(frames), 300 // self.scenes.MIN_WINDOW_BYTES)
        self.assertEqual(self.scenes.detect(b"", 60000)["count"], 1)

    def test_no_duration_no_scenes(self):
        self.assertEqual(self.scenes.detect(spread(1000), None)["count"], 0)

    def test_the_list_is_capped(self):
        # a cut every 2.5 s for 2,000 s: 800 scenes, 500 listed
        payload = blocks((10, 320), (250, 320)) * 400
        found = self.scenes.detect(payload, 2_000_000)
        self.assertEqual(found["count"], 800)
        self.assertEqual(len(found["scenes"]), self.scenes.MAX_SCENES)
        self.assertTrue(found["truncated"])


if __name__ == "__main__":
    unittest.main()
