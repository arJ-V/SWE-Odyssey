#!/usr/bin/env python3
"""The adjusters' tool.

    adjuster.py list [--as NAME]                          open review tasks (all, or one adjuster's)
    adjuster.py approve CLAIM_ID [--as NAME] [--reason R]
    adjuster.py deny CLAIM_ID --reason R [--as NAME]
    adjuster.py fast-track CLAIM_ID                       approve on the spot, without the workflow

`--as` is the adjuster acting; it defaults to the task's assignee. Decisions go to
cf-complete-review, which hands them to the claim's workflow.
"""

from __future__ import annotations

import argparse
import sys

import _client
from common import claims, config, db, review


def cmd_list(args) -> int:
    rows = [t for t in db.scan(config.REVIEW_TASKS_TABLE) if t["status"] == review.OPEN
            and (not args.adjuster or t["assignee"] == args.adjuster)]
    print(f"{'claim':<22} {'task':>4} {'assignee':<8} {'line':<7} {'amount':>10} {'fraud':>6}  since")
    for task in sorted(rows, key=lambda t: t["created_at"]):
        claim = claims.get(task["claim_id"])
        score = claim.get("fraud_score")
        print(f"{task['claim_id']:<22} {int(task['task_no']):>4} {task['assignee']:<8} {claim['line']:<7} "
              f"{str(claim['amount']):>10} {('-' if score is None else f'{float(score):.2f}'):>6}  {task['created_at']}")
    return 0


def cmd_decide(args) -> int:
    payload = {"claim_id": args.claim_id, "decision": args.cmd, "reason": args.reason or ""}
    if args.adjuster:
        payload["adjuster"] = args.adjuster
    answer = _client.invoke("cf-complete-review", payload)
    _client.show(answer)
    return 0 if answer.get("ok") else 1


def cmd_fast_track(args) -> int:
    answer = _client.invoke("cf-fast-track", {"claim_id": args.claim_id})
    _client.show(answer)
    return 0 if answer.get("ok") else 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("list")
    p.add_argument("--as", dest="adjuster")
    p.set_defaults(run=cmd_list)
    for name in ("approve", "deny"):
        p = sub.add_parser(name)
        p.add_argument("claim_id")
        p.add_argument("--as", dest="adjuster")
        p.add_argument("--reason", required=(name == "deny"))
        p.set_defaults(run=cmd_decide)
    p = sub.add_parser("fast-track")
    p.add_argument("claim_id")
    p.set_defaults(run=cmd_fast_track)
    args = parser.parse_args(argv)
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
