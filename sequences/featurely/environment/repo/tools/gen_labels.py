"""Write a label file the way Growth's label jobs do (docs/runbooks/training-sets.md).

    python3 tools/gen_labels.py --week 2026-W08 --count 500 --out labels/churn_2026w08.csv

One row per label: customer_id (an account owner), label_time and churned_30d (0 or 1). Growth's
jobs write label_time in their own zone, with its offset (-06:00 in winter, -05:00 in summer).
Deterministic for a given --seed.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import random
from pathlib import Path
from zoneinfo import ZoneInfo

GROWTH_ZONE = ZoneInfo("America/Chicago")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--week", required=True, help="ISO week, e.g. 2026-W08")
    parser.add_argument("--count", type=int, default=500)
    parser.add_argument("--owners", type=int, default=2000, help="owner ids c_000001 .. c_<owners>")
    parser.add_argument("--seed", type=int, default=8)
    parser.add_argument("--out", required=True)
    args = parser.parse_args(argv)
    year, week = args.week.split("-W")
    monday = dt.date.fromisocalendar(int(year), int(week), 1)
    rng = random.Random(args.seed)
    rows = []
    for _ in range(args.count):
        day = monday + dt.timedelta(days=rng.randrange(7))
        local = dt.datetime(day.year, day.month, day.day, rng.randrange(7, 23), rng.randrange(60), tzinfo=GROWTH_ZONE)
        rows.append({"customer_id": f"c_{rng.randrange(1, args.owners + 1):06d}",
                     "label_time": local.isoformat(timespec="seconds"),
                     "churned_30d": 1 if rng.random() < 0.18 else 0})
    rows.sort(key=lambda r: (r["label_time"], r["customer_id"]))
    Path(args.out).parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=["customer_id", "label_time", "churned_30d"])
        writer.writeheader()
        writer.writerows(rows)
    print(f"{len(rows)} labels -> {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
