#!/usr/bin/env python3
"""Plant, show or clear a fault drill for a tenant (docs/runbooks/fault-drills.md).

    tools/fault_drill.py set TENANT_ID --op OP [--kind KIND] [--mode fail|delay] [--at after|before]
                                       [--times N] [--seconds S]
    tools/fault_drill.py show TENANT_ID
    tools/fault_drill.py clear TENANT_ID
"""

from __future__ import annotations

import argparse
import json
import sys

import _api  # noqa: F401 - puts the repository on sys.path
from common import aws
from tenancy import names


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("action", choices=("set", "show", "clear"))
    parser.add_argument("tenant")
    parser.add_argument("--op")
    parser.add_argument("--kind")
    parser.add_argument("--mode", choices=("fail", "delay"), default="fail")
    parser.add_argument("--at", choices=("after", "before"))
    parser.add_argument("--times", type=int, default=1)
    parser.add_argument("--seconds", type=float, default=5)
    args = parser.parse_args()
    ssm, name = aws.client("ssm"), names.fault_parameter(args.tenant)
    if args.action == "set":
        if not args.op:
            parser.error("set needs --op")
        drill = {"op": args.op, "kind": args.kind, "mode": args.mode, "times": args.times,
                 "at": args.at or ("after" if args.kind else "before")}
        if args.mode == "delay":
            drill["seconds"] = args.seconds
        ssm.put_parameter(Name=name, Value=json.dumps(drill), Type="String", Overwrite=True)
        print(json.dumps(drill))
        return 0
    try:
        if args.action == "clear":
            ssm.delete_parameter(Name=name)
            print("cleared")
        else:
            print(ssm.get_parameter(Name=name)["Parameter"]["Value"])
    except Exception as exc:
        if aws.error_code(exc) != "ParameterNotFound":
            raise
        print("no drill")
    return 0


if __name__ == "__main__":
    sys.exit(main())
