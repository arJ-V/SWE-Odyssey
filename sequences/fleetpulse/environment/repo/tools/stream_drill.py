#!/usr/bin/env python3
"""Start, stop or show a stream throttling drill (docs/runbooks/fault-drills.md).

    tools/stream_drill.py --fail-pct 30 --seconds 120    the drill proxy fails 30% of the records of
                                                          every PutRecords call for two minutes
    tools/stream_drill.py --off
    tools/stream_drill.py --show
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import aws  # noqa: E402

PARAMETER = "/fleetpulse/drill/stream"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--fail-pct", type=int, help="share of records to fail, 0-100")
    parser.add_argument("--seconds", type=int, default=120, help="how long the drill lasts (default 120)")
    parser.add_argument("--off", action="store_true")
    parser.add_argument("--show", action="store_true")
    args = parser.parse_args(argv)
    ssm = aws.client("ssm")
    if args.off or args.fail_pct is not None:
        drill = {"fail_pct": 0} if args.off else {"fail_pct": args.fail_pct, "until": int(time.time()) + args.seconds}
        ssm.put_parameter(Name=PARAMETER, Value=json.dumps(drill), Type="String", Overwrite=True)
    print(ssm.get_parameter(Name=PARAMETER)["Parameter"]["Value"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
