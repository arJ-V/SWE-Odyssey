#!/usr/bin/env python3
"""Upload a file the way a client does: register it, PUT the bytes, optionally wait for the result.

    tools/upload.py --tenant t-aurora --file clip.mov --content-type video/quicktime --wait
    tools/upload.py --tenant t-aurora --random 12000000 --name big.mov --content-type video/mp4 --multipart

--random N uploads N pseudo-random bytes instead of a file. --multipart uploads in 5 MB parts
through the multipart endpoints. --metadata key=value may be repeated. --drill tag=value sets a
drill tag on the upload (single-part only; docs/runbooks/drills.md).

Every original starts with a container header (common/container.py). The tool writes one in front
of the payload, from the content type and --duration-ms / --frame, unless the file already has one.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import sys
import time
from pathlib import Path

import requests

from _client import call, checked
from common import config, container

PART_BYTES = 5 * 1024 * 1024


def upload(tenant: str, name: str, data: bytes, content_type: str, metadata: dict, multipart: bool,
           drill: dict | None = None) -> str:
    registered = checked(call("POST", config.UPLOAD_API, "/assets", tenant, {
        "filename": name, "content_type": content_type, "size_bytes": len(data), "metadata": metadata,
        "drill": drill or {}}))
    asset_id = registered["asset_id"]
    if not multipart:
        put = registered["upload"]
        response = requests.put(put["url"], data=data, headers=put["headers"], timeout=300)
        response.raise_for_status()
        return asset_id
    chunks = [data[i:i + PART_BYTES] for i in range(0, len(data), PART_BYTES)] or [b""]
    started = checked(call("POST", config.UPLOAD_API, f"/assets/{asset_id}/multipart", tenant, {"parts": len(chunks)}))
    parts = []
    for part, chunk in zip(started["parts"], chunks):
        response = requests.put(part["url"], data=chunk, timeout=300)
        response.raise_for_status()
        parts.append({"part_number": part["part_number"], "etag": response.headers["ETag"]})
    checked(call("POST", config.UPLOAD_API, f"/assets/{asset_id}/multipart/complete", tenant,
                 {"upload_id": started["upload_id"], "parts": parts}))
    return asset_id


def with_header(data: bytes, content_type: str, duration_ms: int, frame: str) -> bytes:
    """The payload with a container header in front, unless it already starts with one."""
    if data[:len(container.MAGIC)] == container.MAGIC:
        return data
    media_type = content_type.split("/")[0]
    if media_type not in container.CODES:
        return data         # not media: the probe refuses it either way
    width, height = (int(n) for n in frame.lower().split("x", 1))
    return container.header(media_type, duration_ms if media_type != "image" else 0,
                            width if media_type != "audio" else 0, height if media_type != "audio" else 0) + data


def wait(tenant: str, asset_id: str, seconds: float) -> dict:
    deadline = time.time() + seconds
    while True:
        asset = checked(call("GET", config.UPLOAD_API, f"/assets/{asset_id}", tenant))
        if asset["state"] in ("ready", "partial", "failed") or time.time() > deadline:
            return asset
        time.sleep(1)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tenant", required=True)
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--file", type=Path)
    source.add_argument("--random", type=int, metavar="BYTES")
    parser.add_argument("--name", help="file name sent to the API (default: the file's own name)")
    parser.add_argument("--content-type")
    parser.add_argument("--metadata", action="append", default=[], metavar="KEY=VALUE")
    parser.add_argument("--drill", action="append", default=[], metavar="TAG=VALUE")
    parser.add_argument("--duration-ms", type=int, default=30000, help="video and audio (default 30000)")
    parser.add_argument("--frame", default="1280x720", metavar="WxH", help="video and image (default 1280x720)")
    parser.add_argument("--multipart", action="store_true")
    parser.add_argument("--wait", nargs="?", type=float, const=90, metavar="SECONDS")
    args = parser.parse_args()

    data = args.file.read_bytes() if args.file else os.urandom(args.random)
    name = args.name or (args.file.name if args.file else "random.bin")
    content_type = args.content_type or mimetypes.guess_type(name)[0] or "application/octet-stream"
    data = with_header(data, content_type, args.duration_ms, args.frame)
    metadata = dict(pair.split("=", 1) for pair in args.metadata)
    drill = dict(pair.split("=", 1) for pair in args.drill)
    asset_id = upload(args.tenant, name, data, content_type, metadata, args.multipart, drill)
    result = {"asset_id": asset_id, "tenant_id": args.tenant, "bytes": len(data)}
    if args.wait:
        result.update(wait(args.tenant, asset_id, args.wait))
    print(json.dumps(result, indent=1, ensure_ascii=False))
    return 0 if not args.wait or result.get("state") in ("ready", "partial") else 1


if __name__ == "__main__":
    sys.exit(main())
