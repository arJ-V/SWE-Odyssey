#!/usr/bin/env python3
"""Submit a claim through the API, as a claimant's app would.

    submit_claim.py --policy POL-HOME-0005 --amount 420.00 [--line home] [--incident-date 2026-01-31]
                    [--field key=value ...] [--attach claim-form.pdf] [--fast-track] [--wait SECONDS]

The line defaults to the policy's. --field adds the fields the line asks for (model/lines.yaml).
--attach uploads the file as the claim form with the upload form the API returns. --wait polls the
claim until it leaves the automatic steps (or the time is up) and prints where it stands.
"""

from __future__ import annotations

import argparse
import sys
import time
from datetime import date
from pathlib import Path

import requests

import _client
from common import policies

SETTLED = ("in_review", "approved", "paid", "denied")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--policy", required=True)
    parser.add_argument("--amount", required=True)
    parser.add_argument("--line")
    parser.add_argument("--incident-date", default=date.today().isoformat())
    parser.add_argument("--description", default="")
    parser.add_argument("--claim-id")
    parser.add_argument("--field", action="append", default=[], metavar="KEY=VALUE")
    parser.add_argument("--attach", type=Path)
    parser.add_argument("--fast-track", action="store_true")
    parser.add_argument("--wait", type=float, default=0)
    args = parser.parse_args(argv)

    body = {"policy_id": args.policy, "line": args.line or policies.get(args.policy)["line"], "amount": args.amount,
            "incident_date": args.incident_date}
    if args.description:
        body["description"] = args.description
    if args.claim_id:
        body["claim_id"] = args.claim_id
    if args.fast_track:
        body["fast_track"] = True
    for pair in args.field:
        key, _, value = pair.partition("=")
        body[key] = value
    response = requests.post(_client.api_url("/claims"), json=body, timeout=60)
    answer = response.json()
    if response.status_code != 201:
        _client.show(answer)
        return 1
    claim_id = answer["claim_id"]
    print(f"{claim_id}: {answer['state']}")
    if args.attach:
        upload = _client.post_form(answer["upload"], args.attach)
        print(f"claim form upload: HTTP {upload.status_code}")
        if upload.status_code >= 300:
            print(upload.text[:500])
            return 1
    deadline = time.time() + args.wait
    while args.wait:
        claim = requests.get(_client.api_url(f"/claims/{claim_id}"), timeout=60).json()
        if claim.get("state") in SETTLED or time.time() >= deadline:
            _client.show(claim)
            break
        time.sleep(1)
    return 0


if __name__ == "__main__":
    sys.exit(main())
