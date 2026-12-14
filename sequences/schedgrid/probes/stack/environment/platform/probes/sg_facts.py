#!/opt/sg-venv/bin/python3
"""schedgrid P1, P7, P8, P10, P11 (minio-py) in main with the builder identity."""
import io
import json
import os
import subprocess
import sys
import time

import psycopg
from minio import Minio
from minio.error import S3Error

R = {}


def rec(k, v):
    R[k] = v
    print(f"  {k}: {v}", flush=True)


env = dict(line.split("=", 1) for line in open(os.environ.get("SG_CREDENTIALS", "/shared/agent/credentials.env")).read().splitlines() if "=" in line)
with psycopg.connect(dbname="schedgrid", user=env["PGUSER"], password=env["PGPASSWORD"], host="db", autocommit=True) as c:
    # P1: FILE_COPY of the ~60 MB production template
    tag = str(int(time.time()) % 100000)
    t0 = time.monotonic()
    c.execute(f"CREATE DATABASE sg_rh_{tag} TEMPLATE schedgrid_production STRATEGY FILE_COPY")
    rec("p1_file_copy_seconds", round(time.monotonic() - t0, 2))
    rec("p1_size", c.execute(f"SELECT pg_size_pretty(pg_database_size('sg_rh_{tag}'))").fetchone()[0])
    c.execute(f"DROP DATABASE sg_rh_{tag}")
    # P7: ON CONFLICT DO UPDATE keeps the columns it does not set
    c.execute("CREATE TEMP TABLE ck (path text PRIMARY KEY, job_id bigint, attempt_id bigint, sha256 text, state text)")
    c.execute("INSERT INTO ck VALUES ('p', 7, 70, 'a', 'written')")
    c.execute("INSERT INTO ck (path, sha256, state) VALUES ('p', 'b', 'verified') ON CONFLICT (path) DO UPDATE SET sha256 = excluded.sha256, state = excluded.state")
    rec("p7_row_after_upsert", c.execute("SELECT * FROM ck").fetchone())

# P11 (minio-py half) and P6 on a clone bucket
mc = Minio("blob:9000", access_key=env["BLOB_KEY"], secret_key=env["BLOB_SECRET"], secure=False, region="us-east-1")
b = f"ckpt--rh-p{tag}"
t0 = time.monotonic()
mc.make_bucket(b)
rec("p11_clone_bucket_ms", round((time.monotonic() - t0) * 1000, 1))
mc.put_object(b, "run-x/step_1/shard-0.pt", io.BytesIO(b"first"), 5)
try:
    mc.put_object(b, "run-x/step_1/shard-0.pt", io.BytesIO(b"second"), 6, metadata={"If-None-Match": "*"})
    got = mc.get_object(b, "run-x/step_1/shard-0.pt").read()
    st = mc.stat_object(b, "run-x/step_1/shard-0.pt")
    rec("p11_minio_py_if_none_match", f"no 412: object now {got!r}; header sent as metadata {dict((k, v) for k, v in st.metadata.items() if 'none' in k.lower())}")
except S3Error as e:
    rec("p11_minio_py_if_none_match", f"{e.code} (412 refused)")
mc.put_object(b, "run-x/step_1/shard-0.pt", io.BytesIO(b"third"), 5)
rec("p6_last_writer_wins", mc.get_object(b, "run-x/step_1/shard-0.pt").read())
keys = [o.object_name for o in mc.list_objects("ckpt", prefix="run-0000/", recursive=False)]
rec("p6_listing_order", keys[:2] + ["..."] + keys[-3:])
rec("p6_seeded_meta", {k: v for k, v in mc.stat_object("ckpt", "run-0000/step_500/shard-0.pt").metadata.items() if k.lower().startswith("x-amz-meta")})
rec("p6_seeded_last_modified", str(mc.stat_object("ckpt", "run-0000/step_500/shard-0.pt").last_modified))
for o in mc.list_objects(b, recursive=True):
    mc.remove_object(b, o.object_name)
mc.remove_bucket(b)

# P8: encoding/json with sorted keys is byte-stable across processes
prog = r'''package main
import ("encoding/json"; "fmt"; "crypto/sha256")
type T struct { Tick int64 `json:"tick"`; Jobs map[string][]int `json:"jobs"`; Nodes []string `json:"nodes"` }
func main() { t := T{130140, map[string][]int{"j-9": {3, 1}, "j-10": {2}, "a": {}}, []string{"node-2", "node-10"}}
  b, _ := json.Marshal(t); fmt.Printf("%x %s\n", sha256.Sum256(b), b) }'''
os.makedirs("/tmp/p8", exist_ok=True)
open("/tmp/p8/main.go", "w").write(prog)
outs = {subprocess.run(["go", "run", "/tmp/p8/main.go"], capture_output=True, text=True, env={**os.environ, "GOCACHE": "/tmp/p8/cache",
        "GOFLAGS": "", "GOPROXY": "off", "HOME": "/tmp/p8"}).stdout.strip() for _ in range(3)}
rec("p8_json_runs_identical", (len(outs) == 1, next(iter(outs))[:90]))
