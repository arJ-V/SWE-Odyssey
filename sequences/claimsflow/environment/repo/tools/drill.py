#!/usr/bin/env python3
"""Failure drills: make a step of a function fail until told otherwise (docs/runbooks/failure-drills.md).

    drill.py fail FUNCTION STEP[,STEP...]     e.g. drill.py fail cf-route queue_payout
    drill.py clear FUNCTION
    drill.py status

Steps: cf-validate validate | cf-fraud score | cf-route review, approve, queue_payout, deny |
cf-notify notify | cf-payout pay. A deploy of the function clears its drill as well.
"""

from __future__ import annotations

import argparse
import sys
import time

import _client
from common import config

VARIABLE = "CF_DRILL_FAIL"


def _set(function: str, steps: str | None) -> None:
    lam = config.client("lambda")
    variables = dict(lam.get_function_configuration(FunctionName=function).get("Environment", {}).get("Variables", {}))
    variables.pop(VARIABLE, None)
    if steps:
        variables[VARIABLE] = steps
    lam.update_function_configuration(FunctionName=function, Environment={"Variables": variables})
    for _ in range(60):
        if lam.get_function_configuration(FunctionName=function).get("LastUpdateStatus") in (None, "Successful"):
            break
        time.sleep(0.5)
    print(f"{function}: {'fails at ' + steps if steps else 'no drill'}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("fail")
    p.add_argument("function")
    p.add_argument("steps")
    sub.add_parser("clear").add_argument("function")
    sub.add_parser("status")
    args = parser.parse_args(argv)
    if args.cmd == "status":
        for function in config.client("lambda").list_functions()["Functions"]:
            steps = function.get("Environment", {}).get("Variables", {}).get(VARIABLE)
            if steps:
                print(f"{function['FunctionName']}: fails at {steps}")
        return 0
    _set(args.function, args.steps if args.cmd == "fail" else None)
    return 0


if __name__ == "__main__":
    sys.exit(main())
