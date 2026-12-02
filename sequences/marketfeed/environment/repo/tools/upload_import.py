#!/usr/bin/env python3
"""Upload a price file for bulk import.

    python3 tools/upload_import.py prices.csv [--name spring-refresh] [--format-version 1] [--no-wait]

Writes `<name>.manifest.json` (rows, sha256, format_version) for the CSV, uploads the CSV and
then the manifest to s3://mf-imports/incoming/, and waits for the run's record in import_runs.
The manifest's arrival is what starts the import (docs/runbooks/imports.md).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import clients, config  # noqa: E402


def manifest_for(data: bytes, format_version: int) -> dict:
    lines = [line for line in data.decode("utf-8").splitlines() if line.strip()]
    return {"rows": max(len(lines) - 1, 0), "sha256": hashlib.sha256(data).hexdigest(), "format_version": format_version}


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("csv", type=Path)
    parser.add_argument("--name", help="import name (default: the file's stem)")
    parser.add_argument("--format-version", type=int, default=1)
    parser.add_argument("--no-wait", action="store_true")
    parser.add_argument("--timeout", type=int, default=120)
    args = parser.parse_args()

    name = args.name or args.csv.stem
    data = args.csv.read_bytes()
    manifest = manifest_for(data, args.format_version)
    s3 = clients.client("s3")
    s3.put_object(Bucket=config.IMPORT_BUCKET, Key=f"{config.IMPORT_PREFIX}{name}.csv", Body=data)
    s3.put_object(Bucket=config.IMPORT_BUCKET, Key=f"{config.IMPORT_PREFIX}{name}{config.MANIFEST_SUFFIX}",
                  Body=json.dumps(manifest).encode())
    print(f"uploaded {name}: {manifest['rows']} rows, sha256 {manifest['sha256'][:12]}...")
    if args.no_wait:
        return 0
    runs = clients.table(config.IMPORT_RUNS)
    deadline = time.time() + args.timeout
    while time.time() < deadline:
        run = runs.get_item(Key={"import_id": name}, ConsistentRead=True).get("Item")
        if run and run.get("status") != "running":
            print(json.dumps(run, indent=1, default=str))
            return 0 if run.get("status") == "completed" else 1
        time.sleep(2)
    print(f"no run record for {name} after {args.timeout}s", file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
