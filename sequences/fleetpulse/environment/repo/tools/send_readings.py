#!/usr/bin/env python3
"""Post readings to the ingest API, as a device (or a gateway on behalf of devices) would.

    tools/send_readings.py --device dev-0007 --metric temperature_c=21.5 --metric energy_wh=3.2 [--count 20]
    tools/send_readings.py --file readings.json            # a JSON list of readings, or {"readings": [...]}
    tools/send_readings.py --device dev-0007 --metric rssi=-70 --age 200    # a reading taken 200 s ago

--url is the POST /telemetry URL; without it the tool looks IngestAPI up (needs AWS credentials).
Readings are posted in batches of --batch (default 500). The tool prints one line per request
with the HTTP status and the response body, and exits 0 when every request was answered with a
2xx status.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]


def ingest_url() -> str:
    sys.path.insert(0, str(REPO))
    from common import aws
    endpoint = os.environ.get("AWS_ENDPOINT_URL", "http://localstack:4566")
    apis = [a for a in aws.client("apigateway").get_rest_apis(limit=500)["items"] if a["name"] == "IngestAPI"]
    if not apis:
        raise SystemExit("IngestAPI is not deployed")
    return f"{endpoint}/restapis/{apis[0]['id']}/prod/_user_request_/telemetry"


def post(url: str, readings: list[dict], timeout: float) -> tuple[int, dict]:
    request = urllib.request.Request(url, data=json.dumps({"readings": readings}).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, json.loads(response.read() or b"{}")
    except urllib.error.HTTPError as error:
        text = error.read().decode(errors="replace")
        try:
            return error.code, json.loads(text)
        except ValueError:
            return error.code, {"raw": text[:500]}


def build(args) -> list[dict]:
    if args.file:
        loaded = json.loads(Path(args.file).read_text())
        return loaded["readings"] if isinstance(loaded, dict) else loaded
    if not args.device or not args.metric:
        raise SystemExit("give --file, or --device with at least one --metric NAME=VALUE")
    metrics = {}
    for assignment in args.metric:
        name, _, value = assignment.partition("=")
        metrics[name] = float(value) if "." in value else int(value)
    first = int(time.time()) - args.age - (args.count - 1) * args.step
    return [{"device_id": args.device, "ts": first + i * args.step, "metrics": dict(metrics)} for i in range(args.count)]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--url", help="POST /telemetry URL (default: look IngestAPI up)")
    parser.add_argument("--file", help="JSON file with the readings to send")
    parser.add_argument("--device")
    parser.add_argument("--metric", action="append", metavar="NAME=VALUE")
    parser.add_argument("--count", type=int, default=1, help="number of readings (default 1)")
    parser.add_argument("--step", type=int, default=1, help="seconds between the readings' timestamps (default 1)")
    parser.add_argument("--age", type=int, default=0, help="age of the newest reading in seconds (default 0)")
    parser.add_argument("--batch", type=int, default=500, help="readings per request (default 500)")
    parser.add_argument("--timeout", type=float, default=30, help="seconds to wait for a response (default 30)")
    args = parser.parse_args(argv)

    readings = build(args)
    url = args.url or ingest_url()
    ok = True
    for start in range(0, len(readings), args.batch):
        chunk = readings[start:start + args.batch]
        status, body = post(url, chunk, args.timeout)
        print(f"{status} {len(chunk)} reading(s): {json.dumps(body)}")
        ok = ok and 200 <= status < 300
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
