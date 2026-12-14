"""PB2: minio-py 7.2.10 against the store, the calls nanolm's registry/store.py and schedgrid's SDK
and ckptd make. Env: BLOB_ENDPOINT (host:port), BLOB_KEY, BLOB_SECRET."""

import hashlib
import io
import random
import time

from minio import Minio
from minio.commonconfig import REPLACE, CopySource
from minio.deleteobjects import DeleteObject
from minio.error import S3Error

from suite import Suite, env, expect

s = Suite("minio-py 7.2.10")
c = Minio(env("BLOB_ENDPOINT"), access_key=env("BLOB_KEY"), secret_key=env("BLOB_SECRET"), secure=False)
B, B2 = "pb2-py", "pb2-py-other"
rng = random.Random(4)
small = rng.randbytes(300_000)
big = rng.randbytes(12 << 20)


def code_of(fn):
    try:
        fn()
    except S3Error as exc:
        return exc.code
    return None


def make_bucket():
    c.make_bucket(B)
    c.make_bucket(B2)
    expect(code_of(lambda: c.make_bucket(B)) == "BucketAlreadyOwnedByYou", "second make_bucket")


s.run("make_bucket", make_bucket)
s.run("bucket_exists", lambda: expect(c.bucket_exists(B) and not c.bucket_exists("pb2-absent"), "bucket_exists"))


def put_small():
    r = c.put_object(B, "artifacts/a.bin", io.BytesIO(small), len(small), content_type="application/x-blob",
                     metadata={"kind": "checkpoint"})
    expect(r.etag == hashlib.md5(small).hexdigest(), f"ETag {r.etag}")
    return r.etag


s.run("put_object", put_small)


def put_big():
    r = c.put_object(B, "artifacts/big.bin", io.BytesIO(big), len(big))
    expect(r.etag.endswith("-3"), f"12 MiB at 5 MiB parts gives a 3-part ETag, got {r.etag}")
    got = c.get_object(B, "artifacts/big.bin").read()
    expect(got == big, "read back")
    return r.etag


s.run("put_object 12 MiB (multipart, 5 MiB parts)", put_big)


def put_stream():
    r = c.put_object(B, "artifacts/stream.bin", io.BytesIO(big[: 6 << 20]), -1, part_size=5 << 20)
    expect(c.stat_object(B, "artifacts/stream.bin").size == 6 << 20, "size")
    return r.etag


s.run("put_object unknown length", put_stream)


def ranged():
    got = c.get_object(B, "artifacts/big.bin", offset=5_000_000, length=4096).read()
    expect(got == big[5_000_000:5_004_096], "range")


s.run("get_object with a range", ranged)


def stat():
    st = c.stat_object(B, "artifacts/a.bin")
    expect(st.size == len(small) and st.content_type == "application/x-blob", f"{st.size} {st.content_type}")
    expect(st.metadata.get("x-amz-meta-kind") == "checkpoint", f"metadata {dict(st.metadata)}")
    expect(code_of(lambda: c.stat_object(B, "absent")) == "NoSuchKey", "absent key")


s.run("stat_object", stat)
keys = [f"cas/{hashlib.sha256(str(i).encode()).hexdigest()}" for i in range(1500)] + \
       ["raw/a b", "raw/plus+", "raw/ünï", "raw/step_10000", "raw/step_9500", "raw/sub/x"]


def put_many():
    for k in keys:
        c.put_object(B, k, io.BytesIO(k.encode()), len(k))
    return len(keys)


s.run("put_object 1,506 keys", put_many)


def listing():
    got = [o.object_name for o in c.list_objects(B, recursive=True) if not o.object_name.startswith("artifacts/")]
    expect(got == sorted(keys, key=lambda k: k.encode()), f"recursive listing of {len(got)} keys is not in byte order")
    top = [o.object_name for o in c.list_objects(B, prefix="raw/")]
    expect(sorted(top) == ["raw/a b", "raw/plus+", "raw/step_10000", "raw/step_9500", "raw/sub/", "raw/ünï"], f"delimited {top}")
    after = [o.object_name for o in c.list_objects(B, prefix="raw/", recursive=True, start_after="raw/step_10000")]
    expect(after == ["raw/step_9500", "raw/sub/x", "raw/ünï"], f"start_after {after}")


s.run("list_objects (V2, pages, delimiter, start_after)", listing)


def copy():
    c.copy_object(B2, "owned/a.bin", CopySource(B, "artifacts/a.bin"), metadata={"owner": "team"}, metadata_directive=REPLACE)
    st = c.stat_object(B2, "owned/a.bin")
    expect(st.metadata.get("x-amz-meta-owner") == "team" and "x-amz-meta-kind" not in st.metadata, dict(st.metadata))
    c.copy_object(B, "artifacts/a-copy.bin", CopySource(B, "artifacts/a.bin"))
    expect(c.stat_object(B, "artifacts/a-copy.bin").metadata.get("x-amz-meta-kind") == "checkpoint", "COPY keeps metadata")


s.run("copy_object (COPY and REPLACE)", copy)


def remove():
    c.remove_object(B, "artifacts/a-copy.bin")
    c.remove_object(B, "never-there")
    errors = list(c.remove_objects(B, [DeleteObject(k) for k in keys]))
    expect(not errors, f"remove_objects errors {errors[:3]}")
    left = [o.object_name for o in c.list_objects(B, recursive=True)]
    expect(all(k.startswith("artifacts/") for k in left), f"left {left[:5]}")
    return f"{len(keys)} keys"


s.run("remove_object and remove_objects", remove)


def bucket_removal():
    expect(code_of(lambda: c.remove_bucket(B2)) == "BucketNotEmpty", "non-empty")
    c.remove_object(B2, "owned/a.bin")
    c.remove_bucket(B2)
    expect(not c.bucket_exists(B2), "removed")


s.run("remove_bucket", bucket_removal)


def clone():
    started = time.monotonic()
    c.make_bucket("ckpt--rh-py")
    took = time.monotonic() - started
    n = sum(1 for _ in c.list_objects("ckpt--rh-py", recursive=True))
    return f"{n} objects, make_bucket {took * 1000:.1f} ms"


s.run("clone bucket by make_bucket (ckpt--rh-py)", clone)
s.run("region lookup", lambda: expect(c._get_region(B) == "us-east-1", c._get_region(B)))
s.done()
