"""PB5: one scripted request sequence (every operation kind, errors included); prints each
response as status, headers but Date, body hash, then the final digest. Run on two fresh stores
(x86_64 and arm64) and compare."""

import base64
import hashlib
import json
import sys

sys.path.insert(0, "/pb/probes")
import common  # noqa: E402

v, b = common.client("verifier"), common.client("builder")
lines = []


def rec(label, c, method, path, params=(), body=b"", headers=None):
    try:
        status, hdrs, data = c.request(method, path, params, body, headers, ok=range(100, 600))
    except Exception as exc:  # a transport error would differ between runs too
        lines.append(f"{label} EXC {type(exc).__name__}")
        return b""
    hdrs.pop("date", None)
    lines.append(f"{label} {status} {json.dumps(sorted(hdrs.items()))} {hashlib.sha256(data).hexdigest()} {len(data)}")
    return data


for i in range(40):
    rec("put", v, "PUT", f"/artifacts/t/{i:03d}", body=bytes([i]) * (i * 37), headers={"x-amz-meta-i": str(i), "content-type": "text/x"})
rec("get", v, "GET", "/artifacts/t/005")
rec("range", v, "GET", "/artifacts/t/010", headers={"range": "bytes=3-100"})
rec("bad-range", v, "GET", "/artifacts/t/010", headers={"range": "bytes=9999-"})
rec("head", v, "HEAD", "/ckpt/run-000/step_10000/shard-0")
rec("seeded", v, "GET", "/ckpt/run-000/step_9500/shard-1")
token = ""
for page in range(4):
    params = [("list-type", "2"), ("max-keys", "7"), ("prefix", "t/")] + ([("continuation-token", token)] if token else [])
    data = rec(f"list-{page}", v, "GET", "/artifacts", params)
    if b"<NextContinuationToken>" not in data:
        break
    token = data.split(b"<NextContinuationToken>")[1].split(b"<")[0].decode()
rec("list-delim", v, "GET", "/ckpt", [("list-type", "2"), ("delimiter", "/"), ("prefix", "run-001/"), ("encoding-type", "url")])
rec("copy", v, "PUT", "/artifacts/copy", headers={"x-amz-copy-source": "/ckpt/run-000/step_500/shard-0"})
rec("copy-replace", v, "PUT", "/artifacts/copy", headers={"x-amz-copy-source": "/artifacts/copy", "x-amz-metadata-directive": "REPLACE", "x-amz-meta-a": "b"})
rec("put-cond", v, "PUT", "/artifacts/copy", body=b"x", headers={"if-none-match": "*"})
rec("put-stale", v, "PUT", "/artifacts/copy", body=b"x", headers={"if-match": '"0"'})
rec("clone", b, "PUT", "/ckpt--rh-t")
rec("clone-write", b, "PUT", "/ckpt--rh-t/run-000/COMMITTED", body=b"r")
rec("denied", b, "PUT", "/ckpt/x", body=b"x")
rec("denied-journal", b, "GET", "/_blob/journal")
rec("nosuchkey", v, "GET", "/ckpt/nope")
rec("nosuchbucket", v, "GET", "/nope/x")
data = rec("mpu-init", v, "POST", "/nanolm/raw/mpu", [("uploads", "")])
upload = data.split(b"<UploadId>")[1].split(b"<")[0].decode()
etags = []
for n, size in ((1, 5 << 20), (2, 1234)):
    status, h, _ = v.request("PUT", "/nanolm/raw/mpu", [("partNumber", str(n)), ("uploadId", upload)], bytes([n]) * size)
    lines.append(f"part-{n} {status} {h.get('etag')}")
    etags.append(h["etag"])
xml = "<CompleteMultipartUpload>" + "".join(f"<Part><PartNumber>{n}</PartNumber><ETag>{e}</ETag></Part>" for n, e in ((1, etags[0]), (2, etags[1]))) + "</CompleteMultipartUpload>"
rec("mpu-complete", v, "POST", "/nanolm/raw/mpu", [("uploadId", upload)], xml.encode())
dele = b"<Delete><Object><Key>t/001</Key></Object><Object><Key>t/002</Key></Object><Object><Key>absent</Key></Object></Delete>"
rec("multi-delete", v, "POST", "/artifacts", [("delete", "")], dele, {"content-md5": base64.b64encode(hashlib.md5(dele).digest()).decode()})
rec("delete", v, "DELETE", "/artifacts/t/003")
rec("list-buckets", v, "GET", "/")
rec("usage", v, "GET", "/_blob/usage")
rec("journal", v, "GET", "/_blob/journal", [("since", "0")])
rec("digest", v, "GET", "/_blob/digest")
text = "\n".join(lines) + "\n"
common.out({"requests": len(lines), "transcript_sha256": hashlib.sha256(text.encode()).hexdigest(),
            "digest": v.digest()["digest"], "transcript": text})
