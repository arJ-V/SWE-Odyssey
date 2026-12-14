#!/usr/bin/env python3
"""Write the graders' copy of production's ground truth into each ticket's tests/ (production.json).

    python3 sequences/mediavault/testing/make_production_json.py

Runs environment/platform/production/generate.py with the seed the Dockerfile uses. The file is
grader-only: tests/ reaches a trial after the agent's turn, never before.
"""

import subprocess
import sys
from pathlib import Path

SEQ = Path(__file__).resolve().parents[1]
GENERATOR = SEQ / "environment" / "platform" / "production" / "generate.py"
TICKETS = ("MV-02", "MV-03", "MV-04", "MV-05", "MV-06", "MV-07", "MV-08")


def main() -> int:
    first = SEQ / "tickets" / TICKETS[0] / "tests" / "production.json"
    subprocess.run([sys.executable, "-B", str(GENERATOR), "--seed", "20260302", "--facts", str(first)], check=True)
    data = first.read_bytes()
    for ticket in TICKETS[1:]:
        target = SEQ / "tickets" / ticket / "tests" / "production.json"
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
    print(f"production.json ({len(data)} bytes) -> {', '.join(TICKETS)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
