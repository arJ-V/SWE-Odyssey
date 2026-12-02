#!/usr/bin/env python3
"""Ask the delivery API for a link and fetch it, as a client would.

    tools/download.py --tenant t-aurora --asset ast-... --kind preview [--out file]

Prints the HTTP status, content type and size of what the link returned.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import requests

from _client import call
from common import config


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tenant", required=True)
    parser.add_argument("--asset", required=True)
    parser.add_argument("--kind", required=True, help="a rendition kind, or `original`")
    parser.add_argument("--out", type=Path)
    args = parser.parse_args()
    answer = call("GET", config.DELIVERY_API, f"/assets/{args.asset}/renditions/{args.kind}", args.tenant)
    if answer.status_code != 200:
        print(json.dumps({"api_status": answer.status_code, "api_body": answer.text[:500]}, indent=1))
        return 1
    link = answer.json()
    fetched = requests.get(link["url"], timeout=120)
    if args.out and fetched.ok:
        args.out.write_bytes(fetched.content)
    print(json.dumps({"api": link, "status": fetched.status_code, "content_type": fetched.headers.get("Content-Type"),
                      "bytes": len(fetched.content), "error": None if fetched.ok else fetched.text[:300]}, indent=1))
    return 0 if fetched.ok else 1


if __name__ == "__main__":
    sys.exit(main())
