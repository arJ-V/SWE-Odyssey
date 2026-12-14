"""Build the probe seed: drive the store in generator mode, then snapshot it (PLATFORM-BLOBSTORE 4-5).

    python3 gen_seed.py --objects 20000 --total-mb 150 --out /out/blob-seed

Runs in the image's `production` stage (ruling 2: production is generated at build, never
committed). Content comes from a seeded PRNG, so the seed is byte-identical on every build and
architecture (PB5). Buckets: `ckpt` (half the objects; schedgrid-like run-*/step_*/shard-*, with
step_10000 sorting before step_9500), `nanolm` (cas/<sha256> and raw/...), `artifacts` (logs).
"""

from __future__ import annotations

import argparse
import concurrent.futures
import datetime as dt
import hashlib
import json
import os
import random
import secrets
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import blob_client  # noqa: E402

EPOCH = dt.datetime(2026, 11, 1, tzinfo=dt.timezone.utc)
# Static platform identities baked into the seed (probe values, not secrets of any real system).
STATIC_KEYS = [{"access_key": "sg-fleet", "secret": "probe-fleet-static-secret",
                "grants": {"read": ["ckpt*", "artifacts*"], "list": ["ckpt*", "artifacts*"],
                           "write": ["ckpt*", "artifacts*"]}}]


def plan(objects: int, total_mb: int):
    """[(bucket, key, size, meta)] in a fixed order; sizes scaled to total_mb."""
    rng = random.Random(20261206)
    n_ckpt, n_nano = objects // 2, objects * 3 // 10
    n_art = objects - n_ckpt - n_nano
    items = []
    run, steps = 0, [500 * i for i in range(1, 21)]  # ..., 9500, 10000: the byte-order trap
    while len([i for i in items if i[0] == "ckpt"]) < n_ckpt:
        for step in steps:
            for shard in range(4):
                items.append(("ckpt", f"run-{run:03d}/step_{step}/shard-{shard}", {"step": str(step), "run": str(run)}))
            items.append(("ckpt", f"run-{run:03d}/step_{step}/COMMITTED", {"step": str(step)}))
        run += 1
    items = [i for i in items if i[0] == "ckpt"][:n_ckpt]
    items += [("nanolm", f"raw/shard-{i:05d}.jsonl" if i % 3 else None, {"kind": "raw"}) for i in range(n_nano)]
    items += [("artifacts", f"logs/job-{i // 10:04d}/attempt-{i % 10}.log", {}) for i in range(n_art)]
    weights = [rng.paretovariate(2.5) for _ in items]
    scale = total_mb * 1024 * 1024 / sum(weights)
    out = []
    for (bucket, key, meta), w in zip(items, weights):
        size = 0 if key and key.endswith("COMMITTED") else max(1, int(w * scale))
        out.append([bucket, key, min(size, 8 << 20), meta])
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--objects", type=int, default=20000)
    ap.add_argument("--total-mb", type=int, default=150)
    ap.add_argument("--out", required=True)
    ap.add_argument("--port", type=int, default=9100)
    args = ap.parse_args()

    admin = ("generator", secrets.token_hex(16))  # lives only in this process's environment
    work = f"/tmp/blob-gen-{os.getpid()}"
    os.makedirs(work)
    env = dict(os.environ, BLOBSTORE_ADMIN_KEY=f"{admin[0]}:{admin[1]}")
    store = subprocess.Popen(["blobstore", "serve", "--generator", "--data", work, "--keys", "", "--data-budget",
                              str(4 << 30), "--listen", f"127.0.0.1:{args.port}", "--epoch", EPOCH.isoformat()],
                             env=env)
    try:
        client = blob_client.BlobClient(f"http://127.0.0.1:{args.port}", *admin)
        for _ in range(200):
            try:
                client.usage()
                break
            except OSError:
                time.sleep(0.05)
        for i, bucket in enumerate(("artifacts", "ckpt", "nanolm")):
            client.request("PUT", f"/{bucket}", headers={"x-blob-time": (EPOCH - dt.timedelta(days=90 - i)).isoformat()})
        items = plan(args.objects, args.total_mb)
        rng = random.Random(7)
        payloads = []
        for n, (bucket, key, size, meta) in enumerate(items):
            data = rng.randbytes(size)
            if key is None:  # content-addressed
                key = f"cas/{hashlib.sha256(data).hexdigest()}"
            at = (EPOCH - dt.timedelta(seconds=len(items) - n)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
            headers = {"x-blob-time": at, "content-type": "application/octet-stream"}
            headers.update({f"x-amz-meta-{k}": v for k, v in meta.items()})
            payloads.append((bucket, key, data, headers))

        def put(p):
            bucket, key, data, headers = p
            client.request("PUT", f"/{bucket}/{key}", body=data, headers=headers)

        started = time.monotonic()
        with concurrent.futures.ThreadPoolExecutor(8) as pool:
            list(pool.map(put, payloads))
        total = sum(len(p[2]) for p in payloads)
        body = json.dumps({"dir": args.out, "epoch": EPOCH.strftime("%Y-%m-%dT%H:%M:%S.000Z"),
                           "capacity_bytes": int(total / 0.6), "keys": STATIC_KEYS}).encode()
        _, _, answer = client.request("POST", "/_blob/admin/snapshot", body=body)
        print(f"gen_seed: {len(payloads)} objects, {total} bytes in {time.monotonic() - started:.1f}s: {answer.decode().strip()}")
    finally:
        store.terminate()
        store.wait()
    return 0


if __name__ == "__main__":
    sys.exit(main())
