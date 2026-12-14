#!/usr/bin/env python3
"""schedgrid probe seed (P4): the platform store in generator mode, written by the fleet's
minio-go (checkpoints, sg-ckpt-writer) and the SDK's minio-py (artifacts), then a canonical
snapshot and `blobstore seed check`. Deterministic: seeded content, explicit x-blob-time.

    gen_seed.py --out /out/blob-seed
"""
import argparse
import datetime as dt
import io
import json
import os
import random
import secrets
import subprocess
import sys
import threading
import time

import urllib3
from minio import Minio

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import blob_client  # noqa: E402

EPOCH = "2026-09-01T00:00:00.000Z"
STATIC_KEYS = [{"access_key": "sg-fleet", "secret": "probe-fleet-static-secret",
                "grants": {"read": ["ckpt*", "artifacts*"], "list": ["ckpt*", "artifacts*"], "write": ["ckpt*", "artifacts*"]}}]
_local = threading.local()


class TimedPool(urllib3.PoolManager):
    """minio-py has no per-request header option on put_object: add x-blob-time here, after signing."""

    def urlopen(self, method, url, redirect=True, **kw):
        at = getattr(_local, "at", None)
        if at and method == "PUT":
            headers = dict(kw.get("headers") or {})
            headers["x-blob-time"] = at
            kw["headers"] = headers
        return super().urlopen(method, url, redirect=redirect, **kw)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--port", type=int, default=9100)
    args = ap.parse_args()
    admin = ("generator", secrets.token_hex(16))
    work = f"/tmp/blob-gen-{os.getpid()}"
    os.makedirs(work)
    env = dict(os.environ, BLOBSTORE_ADMIN_KEY=f"{admin[0]}:{admin[1]}")
    store = subprocess.Popen(["blobstore", "serve", "--generator", "--data", work, "--keys", "", "--data-budget",
                              str(2 << 30), "--listen", f"127.0.0.1:{args.port}", "--epoch", EPOCH], env=env)
    try:
        client = blob_client.BlobClient(f"http://127.0.0.1:{args.port}", *admin)
        for _ in range(200):
            try:
                client.usage()
                break
            except OSError:
                time.sleep(0.05)
        for b in ("ckpt", "artifacts"):
            client.request("PUT", f"/{b}", headers={"x-blob-time": "2026-08-25T00:00:00.000Z"})
        t0 = time.monotonic()
        subprocess.run(["/usr/local/bin/sg-ckpt-writer", f"127.0.0.1:{args.port}", *admin, "40", "20", "5"], check=True)
        t1 = time.monotonic()
        mc = Minio(f"127.0.0.1:{args.port}", access_key=admin[0], secret_key=admin[1], secure=False, region="us-east-1",
                   http_client=TimedPool(num_pools=4, maxsize=4))
        rng = random.Random(20261201)
        base = dt.datetime(2026, 9, 1, tzinfo=dt.timezone.utc)
        n = 0
        for job in range(1000, 1700):
            for attempt in range(1, 5):
                body = (f"job J-{job:05d} attempt {attempt}\n" + "".join(
                    f"tick {t} loss {rng.random():.6f} gpu {rng.randint(0, 7)}\n" for t in range(rng.randint(40, 90)))).encode()
                _local.at = (base + dt.timedelta(minutes=n * 31)).strftime("%Y-%m-%dT%H:%M:%S.000Z")
                mc.put_object("artifacts", f"logs/J-{job:05d}/attempt-{attempt}.log", io.BytesIO(body), len(body),
                              content_type="text/plain", metadata={"sg-job": f"J-{job:05d}", "sg-attempt": str(attempt)})
                n += 1
        _local.at = None
        t2 = time.monotonic()
        usage = client.usage()
        body = json.dumps({"dir": args.out, "epoch": EPOCH, "capacity_bytes": 64 << 20, "keys": STATIC_KEYS}).encode()
        _, _, answer = client.request("POST", "/_blob/admin/snapshot", body=body)
        print(f"gen_seed: minio-go {t1 - t0:.1f}s, minio-py {n} objects {t2 - t1:.1f}s; usage {json.dumps(usage)}; {answer.decode().strip()}")
    finally:
        store.terminate()
        store.wait()


if __name__ == "__main__":
    main()
