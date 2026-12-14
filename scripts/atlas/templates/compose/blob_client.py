"""A standard-library client of the platform blob store, for graders (shipped to /tests/atlas/).

    import os, sys; sys.path.insert(0, os.environ["ATLAS_LIB"])
    import blob_client, compose_grader as cg

    blob = blob_client.BlobClient.from_env(cg.identity("verifier"))   # AWS_* names of credentials.env
    blob.get("ckpt", "run-7/step_9500/shard-0")            # bytes (raises BlobError, e.g. .code == "NoSuchKey")
    blob.get("ckpt", "run-7/index", byte_range=(0, 1023))  # one range
    blob.head("ckpt", "run-7/COMMITTED")                   # {"etag", "size", "last_modified", "content_type", "meta"} or None
    list(blob.list("ckpt", prefix="run-7/"))               # every object of every page, in byte order
    blob.list_page("ckpt", prefix="run-7/", delimiter="/") # one page: {"contents", "common_prefixes", "next_token"}
    blob.put("artifacts", "probe", b"...")                 # the ETag; if_none_match=True for a create-only put
    blob.delete("artifacts", "probe")
    blob.usage()                                           # GET /_blob/usage (no signature)
    blob.digest()                                          # {"digest", "seed_digest", "at_seed"} (journal grant)
    blob.journal(since=0)                                  # {"entries": [...], "last": n} (journal grant)

Requests are signed with AWS Signature Version 4 (region us-east-1, service s3, path style, the
payload's SHA-256), with nothing but the Python standard library, so graders do not depend on a
sequence's S3 SDK. See docs/design/PLATFORM-BLOBSTORE.md.
"""

from __future__ import annotations

import datetime as _dt
import hashlib
import hmac
import http.client
import json
import urllib.parse
import xml.etree.ElementTree as ET

REGION = "us-east-1"
EMPTY_SHA256 = hashlib.sha256(b"").hexdigest()
_NS = "{http://s3.amazonaws.com/doc/2006-03-01/}"


class BlobError(Exception):
    """An error answer: HTTP status, S3 error code and message."""

    def __init__(self, status: int, code: str, message: str):
        super().__init__(f"{status} {code}: {message}")
        self.status, self.code, self.message = status, code, message


def uri_encode(value: str, keep_slash: bool = False) -> str:
    """AWS's URI encoding: everything but A-Z a-z 0-9 - _ . ~ (and '/' if kept) as %XX."""
    return urllib.parse.quote(value, safe="-_.~" + ("/" if keep_slash else ""))


def canonical_query(params) -> str:
    pairs = sorted((uri_encode(str(k)), uri_encode(str(v))) for k, v in params)
    return "&".join(f"{k}={v}" for k, v in pairs)


def signing_key(secret: str, date: str, region: str = REGION, service: str = "s3") -> bytes:
    key = ("AWS4" + secret).encode()
    for part in (date, region, service, "aws4_request"):
        key = hmac.new(key, part.encode(), hashlib.sha256).digest()
    return key


def signature(secret: str, amz_date: str, method: str, canonical_uri: str, query: str, headers: dict,
              payload_hash: str, region: str = REGION, service: str = "s3") -> tuple[str, str]:
    """(signed header names, hex signature) of a request; headers maps lower-case names to values."""
    names = sorted(headers)
    canonical_headers = "".join(f"{n}:{' '.join(str(headers[n]).split())}\n" for n in names)
    signed = ";".join(names)
    request = "\n".join([method, canonical_uri, query, canonical_headers, signed, payload_hash])
    scope = f"{amz_date[:8]}/{region}/{service}/aws4_request"
    to_sign = "\n".join(["AWS4-HMAC-SHA256", amz_date, scope, hashlib.sha256(request.encode()).hexdigest()])
    key = signing_key(secret, amz_date[:8], region, service)
    return signed, hmac.new(key, to_sign.encode(), hashlib.sha256).hexdigest()


class BlobClient:
    def __init__(self, endpoint: str, access_key: str, secret_key: str, timeout: float = 60):
        parsed = urllib.parse.urlsplit(endpoint)
        if parsed.scheme != "http" or not parsed.hostname:
            raise ValueError(f"the store's endpoint is http://host:port, not {endpoint!r}")
        self.host, self.port = parsed.hostname, parsed.port or 80
        self.netloc = parsed.netloc
        self.access_key, self.secret_key, self.timeout = access_key, secret_key, timeout

    @classmethod
    def from_env(cls, env: dict, **kwargs) -> "BlobClient":
        """From an identity's variables: AWS_ACCESS_KEY_ID, AWS_SECRET_ACCESS_KEY and the endpoint in
        AWS_ENDPOINT_URL_S3, AWS_ENDPOINT_URL or BLOB_ENDPOINT."""
        endpoint = env.get("AWS_ENDPOINT_URL_S3") or env.get("AWS_ENDPOINT_URL") or env.get("BLOB_ENDPOINT")
        if not endpoint:
            raise KeyError("no AWS_ENDPOINT_URL_S3, AWS_ENDPOINT_URL or BLOB_ENDPOINT in the identity")
        return cls(endpoint, env["AWS_ACCESS_KEY_ID"], env["AWS_SECRET_ACCESS_KEY"], **kwargs)

    # --- the request --------------------------------------------------------------------------

    def request(self, method: str, path: str, params=(), body: bytes = b"", headers: dict | None = None,
                sign: bool = True, ok=(200, 204, 206)) -> tuple[int, dict, bytes]:
        """One signed request; returns (status, lower-case headers, body) or raises BlobError."""
        uri = uri_encode(path, keep_slash=True)
        query = canonical_query(params)
        hdrs = {k.lower(): str(v) for k, v in (headers or {}).items()}
        if sign:
            amz_date = _dt.datetime.now(_dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
            payload = hashlib.sha256(body).hexdigest()
            hdrs.update({"host": self.netloc, "x-amz-date": amz_date, "x-amz-content-sha256": payload})
            signed, sig = signature(self.secret_key, amz_date, method, uri, query, hdrs, payload)
            hdrs["authorization"] = (f"AWS4-HMAC-SHA256 Credential={self.access_key}/{amz_date[:8]}/{REGION}/s3/"
                                     f"aws4_request, SignedHeaders={signed}, Signature={sig}")
        conn = http.client.HTTPConnection(self.host, self.port, timeout=self.timeout)
        try:
            send = {k: v for k, v in hdrs.items() if k != "host"}
            if body or method in ("PUT", "POST"):
                send["content-length"] = str(len(body))
            conn.request(method, uri + (f"?{query}" if query else ""), body=body or None, headers=send)
            res = conn.getresponse()
            data = res.read()
            out = {k.lower(): v for k, v in res.getheaders()}
        finally:
            conn.close()
        if res.status not in ok:
            code, message = f"HTTP{res.status}", data.decode("utf-8", "replace")[:300]
            try:
                root = ET.fromstring(data)
                code = root.findtext("Code") or code
                message = root.findtext("Message") or message
            except ET.ParseError:
                pass
            raise BlobError(res.status, code, message)
        return res.status, out, data

    # --- objects ------------------------------------------------------------------------------

    def get(self, bucket: str, key: str, byte_range: tuple[int, int] | None = None) -> bytes:
        headers = {"range": f"bytes={byte_range[0]}-{byte_range[1]}"} if byte_range else None
        return self.request("GET", f"/{bucket}/{key}", headers=headers)[2]

    def head(self, bucket: str, key: str) -> dict | None:
        try:
            _, h, _ = self.request("HEAD", f"/{bucket}/{key}")
        except BlobError as exc:
            if exc.status == 404:
                return None
            raise
        return {"etag": h.get("etag", "").strip('"'), "size": int(h.get("content-length", 0)),
                "last_modified": h.get("last-modified"), "content_type": h.get("content-type"),
                "meta": {k[len("x-amz-meta-"):]: v for k, v in h.items() if k.startswith("x-amz-meta-")}}

    def put(self, bucket: str, key: str, data: bytes, content_type: str = "application/octet-stream",
            metadata: dict | None = None, if_none_match: bool = False) -> str:
        headers = {"content-type": content_type}
        headers.update({f"x-amz-meta-{k}": v for k, v in (metadata or {}).items()})
        if if_none_match:
            headers["if-none-match"] = "*"
        return self.request("PUT", f"/{bucket}/{key}", body=data, headers=headers)[1].get("etag", "").strip('"')

    def delete(self, bucket: str, key: str) -> None:
        self.request("DELETE", f"/{bucket}/{key}")

    def list_page(self, bucket: str, prefix: str = "", delimiter: str = "", start_after: str = "",
                  token: str = "", max_keys: int = 1000) -> dict:
        params = [("list-type", "2"), ("max-keys", str(max_keys))]
        for name, value in (("prefix", prefix), ("delimiter", delimiter), ("start-after", start_after),
                            ("continuation-token", token)):
            if value:
                params.append((name, value))
        root = ET.fromstring(self.request("GET", f"/{bucket}", params)[2])
        contents = [{"key": c.findtext(f"{_NS}Key"), "etag": (c.findtext(f"{_NS}ETag") or "").strip('"'),
                     "size": int(c.findtext(f"{_NS}Size") or 0), "last_modified": c.findtext(f"{_NS}LastModified")}
                    for c in root.findall(f"{_NS}Contents")]
        prefixes = [p.findtext(f"{_NS}Prefix") for p in root.findall(f"{_NS}CommonPrefixes")]
        truncated = root.findtext(f"{_NS}IsTruncated") == "true"
        return {"contents": contents, "common_prefixes": prefixes,
                "next_token": root.findtext(f"{_NS}NextContinuationToken") if truncated else None}

    def list(self, bucket: str, prefix: str = "", start_after: str = ""):
        """Every object under prefix, across pages, in ascending byte order of keys."""
        token = ""
        while True:
            page = self.list_page(bucket, prefix=prefix, start_after=start_after, token=token)
            yield from page["contents"]
            if not page["next_token"]:
                return
            token = page["next_token"]

    # --- house extensions ---------------------------------------------------------------------

    def usage(self) -> dict:
        return json.loads(self.request("GET", "/_blob/usage", sign=False)[2])

    def digest(self) -> dict:
        return json.loads(self.request("GET", "/_blob/digest")[2])

    def journal(self, since: int = 0) -> dict:
        return json.loads(self.request("GET", "/_blob/journal", [("since", str(since))])[2])
