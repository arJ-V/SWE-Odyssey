#!/usr/bin/env python3
"""Print a function's recent log lines.

    python3 tools/tail_logs.py mf-projector [--minutes 5] [--grep cache_write_failed]
"""

import argparse
import sys
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO))

from common import clients  # noqa: E402


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("function")
    parser.add_argument("--minutes", type=float, default=5)
    parser.add_argument("--grep")
    args = parser.parse_args()
    logs = clients.client("logs")
    request = {"logGroupName": f"/aws/lambda/{args.function}", "startTime": int((time.time() - args.minutes * 60) * 1000)}
    while True:
        page = logs.filter_log_events(**request)
        for event in page.get("events", []):
            line = event["message"].rstrip()
            if not args.grep or args.grep in line:
                print(line)
        if not page.get("nextToken"):
            return 0
        request["nextToken"] = page["nextToken"]


if __name__ == "__main__":
    sys.exit(main())
