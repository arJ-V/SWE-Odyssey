import unittest

from tests import helpers

helpers.service_path("seeder")
import fleet  # noqa: E402
import generate  # noqa: E402

START = 1773014400      # 2026-03-09T00:00:00Z


class SeedHistory(unittest.TestCase):
    def test_fleet(self):
        devices = fleet.devices()
        self.assertEqual(len(devices), 60)
        self.assertEqual(len({d["model"] for d in devices}), 12)
        self.assertEqual(devices[6]["device_id"], "dev-0007")
        self.assertEqual([d["device_id"] for d in devices if d["status"] == "active"], [f"dev-{n:04d}" for n in range(1, 13)])
        self.assertEqual(len({d["model"] for d in devices if d["status"] == "active"}), 12)

    def test_readings_are_deterministic_and_ordered_by_arrival(self):
        devices = fleet.devices()[:8]
        first = generate.readings(devices, START, START + 7200)
        self.assertEqual(first, generate.readings(devices, START, START + 7200))
        self.assertEqual(len(first), 8 * 24)
        arrivals = [r["received_at"] for r in first]
        self.assertEqual(arrivals, sorted(arrivals))

    def test_buffered_devices_upload_after_midnight(self):
        devices = fleet.devices()[:8]
        late = [r for r in generate.readings(devices, START - 3600, START + 3600) if r["received_at"] - r["ts"] > 60]
        self.assertTrue(late)
        self.assertTrue(all(r["ts"] < START <= r["received_at"] for r in late))
        self.assertEqual({r["device_id"] for r in late}, {f"dev-{n:04d}" for n in range(1, 7)})

    def test_hourly_aggregate(self):
        devices = fleet.devices()[:1]
        records = generate.readings(devices, START, START + 3600)
        hours = generate.aggregate(records, 3600)
        entry = hours[("dev-0001", START, "energy_wh")]
        self.assertEqual(entry["count"], 12)
        self.assertEqual(float(entry["sum"]), round(sum(r["metrics"]["energy_wh"] for r in records), 2))


if __name__ == "__main__":
    unittest.main()
