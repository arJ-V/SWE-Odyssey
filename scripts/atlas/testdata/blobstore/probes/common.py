"""Shared by the probe scripts that run in the clients image (blob_client from /blib)."""

import hashlib
import json
import os
import sys

sys.path.insert(0, "/blib")
import blob_client  # noqa: E402


def client(name="verifier"):
    return blob_client.BlobClient("http://blob:9000", os.environ[f"KEY_{name.upper()}"], os.environ[f"SECRET_{name.upper()}"])


def state(c, with_content=True):
    """Every object of every bucket: key, ETag, size, LastModified (and the content's SHA-256)."""
    _, _, body = c.request("GET", "/")
    import xml.etree.ElementTree as ET
    ns = "{http://s3.amazonaws.com/doc/2006-03-01/}"
    buckets = [b.findtext(f"{ns}Name") for b in ET.fromstring(body).iter(f"{ns}Bucket")]
    lines = []
    for b in buckets:
        for o in c.list(b):
            line = f"{b}\t{o['key']}\t{o['etag']}\t{o['size']}\t{o['last_modified']}"
            if with_content:
                line += "\t" + hashlib.sha256(c.get(b, o["key"])).hexdigest()
            lines.append(line)
    return {"buckets": buckets, "objects": len(lines), "sha256": hashlib.sha256("\n".join(lines).encode()).hexdigest()}


def out(obj):
    print(json.dumps(obj), flush=True)
