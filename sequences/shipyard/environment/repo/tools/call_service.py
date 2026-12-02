#!/usr/bin/env python3
"""Call a service through EdgeAPI, the way its users do.

    python3 tools/call_service.py cart items=3 unit=1250
    python3 tools/call_service.py search q=kettle size=2
    python3 tools/call_service.py pricing --info          what the running version was released with

The first argument is a route of edge/routes.yaml without the slash (or the service's name).
Prints the status line and the JSON answer; exits 0 on a 2xx. Like every client of the edge it
tries a second time when the first answer is a 5xx.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
for entry in (REPO / "deploy", REPO):
    if str(entry) not in sys.path:
        sys.path.insert(0, str(entry))

import requests  # noqa: E402
import yaml  # noqa: E402

import support  # noqa: E402


def route_for(name: str, spec: dict) -> str:
    for route in spec["routes"]:
        if name in (route["path"].lstrip("/"), route["service"]):
            return route["path"]
    raise SystemExit(f"no route for {name}; known: {', '.join(r['path'].lstrip('/') for r in spec['routes'])}")


def call(name: str, params: dict[str, str]) -> requests.Response:
    spec = yaml.safe_load((REPO / "edge" / "routes.yaml").read_text())
    api_id = support.rest_api_id(spec["api"])
    if api_id is None:
        raise SystemExit(f"{spec['api']} is not deployed")
    url = support.stage_url(api_id, spec["stage"], route_for(name, spec))
    response = requests.get(url, params=params, timeout=30)
    if response.status_code >= 500:
        time.sleep(0.2)
        response = requests.get(url, params=params, timeout=30)
    return response


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("name")
    parser.add_argument("params", nargs="*", metavar="key=value")
    parser.add_argument("--info", action="store_true", help="show the running version and its configuration")
    args = parser.parse_args()
    params = dict(item.split("=", 1) for item in args.params)
    if args.info:
        params["info"] = "1"
    response = call(args.name, params)
    print(f"HTTP {response.status_code}")
    try:
        print(json.dumps(response.json(), indent=1, sort_keys=True))
    except ValueError:
        print(response.text)
    return 0 if response.ok else 1


if __name__ == "__main__":
    sys.exit(main())
