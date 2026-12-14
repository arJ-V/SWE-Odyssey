"""PB12: clones of the 10,000-object bucket `ckpt`: time to answer CreateBucket, usage, isolation."""

import statistics
import sys
import time

sys.path.insert(0, "/pb/probes")
import common  # noqa: E402

b, v = common.client("builder"), common.client("verifier")
before = b.usage()
base = next(x for x in before["buckets"] if x["name"] == "ckpt")
times = []
for i in range(10):
    t0 = time.perf_counter()
    b.request("PUT", f"/ckpt--rh-{i}")
    times.append((time.perf_counter() - t0) * 1000)
after = b.usage()
clone = next(x for x in after["buckets"] if x["name"] == "ckpt--rh-0")
listed = sum(1 for _ in b.list("ckpt--rh-0"))
b.put("ckpt--rh-0", "run-000/step_500/shard-0", b"rehearsal write")
common.out({"base_objects": base["objects"], "clone_objects": clone["objects"], "clone_listed": listed,
            "clone_of": clone["clone_of"], "create_ms": [round(t, 2) for t in times],
            "create_ms_max": round(max(times), 2), "create_ms_median": round(statistics.median(times), 2),
            "used_bytes_before": before["used_bytes"], "used_bytes_after_10_clones": after["used_bytes"],
            "base_unchanged": v.get("ckpt", "run-000/step_500/shard-0") != b"rehearsal write"})
