"""PB6: a wrong secret, a tampered aws-chunked chunk, and (mode `dropped`) a key removed by a
keys.json rewrite."""

import datetime as dt
import hashlib
import hmac
import http.client
import sys

sys.path.insert(0, "/pb/probes")
import common  # noqa: E402
from blob_client import BlobClient, BlobError, signing_key  # noqa: E402


def code(fn):
    try:
        fn()
    except BlobError as exc:
        return exc.code
    return "OK"


v = common.client("verifier")
if sys.argv[1] == "dropped":
    # GET, not HEAD: an error answer to HEAD has no body (as on S3), so no code to read.
    common.out({"dropped_key": code(lambda: common.client("builder").get("ckpt", "run-000/step_500/COMMITTED")),
                "kept_key": code(lambda: v.get("ckpt", "run-000/step_500/COMMITTED"))})
    sys.exit(0)

wrong = BlobClient("http://blob:9000", v.access_key, v.secret_key + "x")


def chunked_put(key, chunks, tamper):
    """A STREAMING-AWS4-HMAC-SHA256-PAYLOAD upload signed with the verifier's key."""
    now = dt.datetime.now(dt.timezone.utc)
    amz, date = now.strftime("%Y%m%dT%H%M%SZ"), now.strftime("%Y%m%d")
    scope = f"{date}/us-east-1/s3/aws4_request"
    mode = "STREAMING-AWS4-HMAC-SHA256-PAYLOAD"
    headers = {"host": "blob:9000", "x-amz-date": amz, "x-amz-content-sha256": mode, "content-encoding": "aws-chunked",
               "x-amz-decoded-content-length": str(sum(len(c) for c in chunks))}
    from blob_client import signature
    signed, seed = signature(v.secret_key, amz, "PUT", f"/artifacts/{key}", "", headers, mode)
    k = signing_key(v.secret_key, date)
    body, prev = b"", seed
    for c in chunks + [b""]:
        sts = "\n".join(["AWS4-HMAC-SHA256-PAYLOAD", amz, scope, prev, hashlib.sha256(b"").hexdigest(), hashlib.sha256(c).hexdigest()])
        sig = hmac.new(k, sts.encode(), hashlib.sha256).hexdigest()
        data = (b"X" + c[1:]) if (tamper and c) else c
        body += f"{len(c):x};chunk-signature={sig}\r\n".encode() + (data + b"\r\n" if c else b"")
        prev = sig
    body += b"\r\n"
    send = {k2: v2 for k2, v2 in headers.items() if k2 != "host"}
    send["authorization"] = f"AWS4-HMAC-SHA256 Credential={v.access_key}/{scope}, SignedHeaders={signed}, Signature={seed}"
    send["content-length"] = str(len(body))
    conn = http.client.HTTPConnection("blob", 9000, timeout=30)
    conn.request("PUT", f"/artifacts/{key}", body=body, headers=send)
    res = conn.getresponse()
    data = res.read()
    return res.status, (data.split(b"<Code>")[1].split(b"<")[0].decode() if b"<Code>" in data else "")


common.out({"wrong_secret": code(lambda: wrong.get("ckpt", "run-000/step_500/COMMITTED")),
            "good_chunked": chunked_put("pb6-good", [b"a" * 70000, b"b" * 100], False),
            "tampered_chunked": chunked_put("pb6-bad", [b"a" * 70000, b"b" * 100], True),
            "tampered_object_absent": v.head("artifacts", "pb6-bad") is None,
            "builder_before_drop": code(lambda: common.client("builder").get("ckpt", "run-000/step_500/COMMITTED"))})
