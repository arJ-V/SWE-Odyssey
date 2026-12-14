"""boto3 against the store (path style, us-east-1): the operations of PB1/PB2 with the SDK's own
defaults. Run under boto3 1.35.99 (botocore < 1.36: Content-MD5, no default checksums) and under
the current release (default CRC32 checksums, trailing over aws-chunked). Env: BLOB_URL, BLOB_KEY,
BLOB_SECRET."""

import hashlib
import io
import random

import boto3
import botocore
from boto3.s3.transfer import TransferConfig
from botocore.config import Config
from botocore.exceptions import ClientError

from suite import Suite, env, expect

s = Suite(f"boto3 {boto3.__version__} / botocore {botocore.__version__}")
c = boto3.client("s3", endpoint_url=env("BLOB_URL"), aws_access_key_id=env("BLOB_KEY"),
                 aws_secret_access_key=env("BLOB_SECRET"), region_name="us-east-1",
                 config=Config(s3={"addressing_style": "path"}, retries={"max_attempts": 1}))
B = "pb-boto3-" + botocore.__version__.replace(".", "-")
rng = random.Random(5)
small = rng.randbytes(200_000)
big = rng.randbytes(12 << 20)


def code(fn):
    try:
        fn()
    except ClientError as exc:
        return exc.response["Error"]["Code"]
    return None


def buckets():
    c.create_bucket(Bucket=B)
    c.head_bucket(Bucket=B)
    expect(B in [b["Name"] for b in c.list_buckets()["Buckets"]], "list_buckets")
    expect(c.get_bucket_location(Bucket=B).get("LocationConstraint") in (None, ""), "location")
    expect(code(lambda: c.create_bucket(Bucket=B)) == "BucketAlreadyOwnedByYou", "re-create")


s.run("create_bucket, head_bucket, list_buckets, get_bucket_location", buckets)


def put():
    r = c.put_object(Bucket=B, Key="dir/a b+c", Body=small, ContentType="application/x-t", Metadata={"kind": "shard"})
    expect(r["ETag"].strip('"') == hashlib.md5(small).hexdigest(), r["ETag"])
    return {k: v for k, v in r.items() if k.startswith("Checksum")}


s.run("put_object (SDK defaults)", put)
# CRC32C and CRC64NVME need botocore[crt] (not installed): the built-in algorithms here.
for alg in ("CRC32", "SHA256", "SHA1"):
    s.run(f"put_object ChecksumAlgorithm={alg}",
          lambda alg=alg: c.put_object(Bucket=B, Key=f"sum/{alg}", Body=small, ChecksumAlgorithm=alg) and None)


def get():
    r = c.get_object(Bucket=B, Key="sum/CRC32", ChecksumMode="ENABLED")
    expect(r["Body"].read() == small, "full read")
    r = c.get_object(Bucket=B, Key="dir/a b+c", Range="bytes=0-99")
    expect(r["Body"].read() == small[:100] and r["ContentRange"] == f"bytes 0-99/{len(small)}", r.get("ContentRange"))
    h = c.head_object(Bucket=B, Key="dir/a b+c")
    expect(h["ContentLength"] == len(small) and h["Metadata"] == {"kind": "shard"}, h["Metadata"])
    expect(code(lambda: c.head_object(Bucket=B, Key="absent")) == "404", "absent head")
    expect(code(lambda: c.get_object(Bucket=B, Key="absent")) == "NoSuchKey", "absent get")


s.run("get_object (checksum mode, range), head_object", get)


def listing():
    keys = [f"list/{i:04d}" for i in range(1100)] + ["list/sp ace", "list/plus+", "list/ünï"]
    for k in keys:
        c.put_object(Bucket=B, Key=k, Body=k.encode())
    got = []
    # botocore adds encoding-type=url itself and decodes the keys (it leaves them encoded when the
    # caller passes EncodingType).
    for page in c.get_paginator("list_objects_v2").paginate(Bucket=B, Prefix="list/"):
        got += [o["Key"] for o in page.get("Contents", [])]
    expect(got == sorted(keys, key=lambda k: k.encode()), f"{len(got)} keys or order/decoding differs: {got[-3:]}")
    d = c.list_objects_v2(Bucket=B, Delimiter="/")
    expect([p["Prefix"] for p in d["CommonPrefixes"]] == ["dir/", "list/", "sum/"], d.get("CommonPrefixes"))


s.run("list_objects_v2 (paginator, url encoding, delimiter)", listing)


def copy():
    c.copy_object(Bucket=B, Key="copy", CopySource={"Bucket": B, "Key": "dir/a b+c"}, MetadataDirective="REPLACE",
                  Metadata={"owner": "x"})
    expect(c.head_object(Bucket=B, Key="copy")["Metadata"] == {"owner": "x"}, "REPLACE")


s.run("copy_object REPLACE", copy)


def multipart():
    cfg = TransferConfig(multipart_threshold=5 << 20, multipart_chunksize=5 << 20)
    c.upload_fileobj(io.BytesIO(big), B, "big", Config=cfg)
    h = c.head_object(Bucket=B, Key="big")
    expect(h["ETag"].endswith('-3"'), h["ETag"])
    out = io.BytesIO()
    c.download_fileobj(B, "big", out, Config=cfg)
    expect(out.getvalue() == big, "download (ranged GETs) differs")
    return h["ETag"]


s.run("upload_fileobj / download_fileobj (multipart)", multipart)


def conditional():
    expect(code(lambda: c.put_object(Bucket=B, Key="copy", Body=b"x", IfNoneMatch="*")) == "PreconditionFailed", "existing")
    c.put_object(Bucket=B, Key="once", Body=b"x", IfNoneMatch="*")


s.run("put_object IfNoneMatch=*", conditional)


def delete():
    c.delete_object(Bucket=B, Key="copy")
    while True:
        objs = c.list_objects_v2(Bucket=B).get("Contents", [])
        if not objs:
            break
        r = c.delete_objects(Bucket=B, Delete={"Objects": [{"Key": o["Key"]} for o in objs], "Quiet": True})
        expect(not r.get("Errors"), r.get("Errors"))
    c.delete_bucket(Bucket=B)


s.run("delete_object, delete_objects, delete_bucket", delete)
s.done()
