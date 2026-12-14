import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from common import container  # noqa: E402


class Header(unittest.TestCase):
    def test_round_trip(self):
        data = container.header("video", 754200, 1920, 1080) + b"payload"
        self.assertEqual(container.parse(data), {"media_type": "video", "duration_ms": 754200,
                                                 "width": 1920, "height": 1080})

    def test_image_has_no_duration(self):
        self.assertIsNone(container.parse(container.header("image", 0, 640, 480))["duration_ms"])

    def test_size(self):
        self.assertEqual(len(container.header("audio", 1000)), container.SIZE)

    def test_other_containers_are_refused(self):
        for data in (b"", b"MVS1", b"RIFF" + bytes(12), b"\x00" * 16):
            with self.assertRaises(container.UnsupportedContainer):
                container.parse(data)


if __name__ == "__main__":
    unittest.main()
