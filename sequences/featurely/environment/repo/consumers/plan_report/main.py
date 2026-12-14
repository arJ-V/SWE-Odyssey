"""The family-plan refund report for customer care: `featctl run plan_report --date YYYY-MM-DD`
(job plan-report).

Reads the nightly CSV export of that day, $FEATURELY_HOME/exports/customer_features_<YYYYMMDD>.csv,
and writes $FEATURELY_HOME/reports/plan_report/<YYYYMMDD>.csv: the accounts with at least REFUNDS
refunds in 90 days, most refunds first (then by customer_id), with their average basket in dollars
and whether they opened a support ticket in 90 days. Customer care calls them in the morning.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import sys

from featurely import config

REFUNDS = 2
COLUMNS = ("customer_id", "refunds_90d", "avg_basket_usd", "has_support_ticket_90d")


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="featctl run plan_report")
    parser.add_argument("--date", required=True, help="the report's day, YYYY-MM-DD")
    args = parser.parse_args(argv)
    day = dt.date.fromisoformat(args.date)
    cfg = config.load()
    source = cfg.exports_dir / f"customer_features_{day:%Y%m%d}.csv"
    if not source.is_file():
        print(f"plan_report: no export for {day} ({source}); the csv-export job runs first", file=sys.stderr)
        return 1
    with open(source, newline="", encoding="utf-8") as handle:
        rows = [r for r in csv.DictReader(handle) if int(r["refunds_90d"]) >= REFUNDS]
    rows.sort(key=lambda r: (-int(r["refunds_90d"]), r["customer_id"]))
    out = cfg.home / "reports" / "plan_report" / f"{day:%Y%m%d}.csv"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle)
        writer.writerow(COLUMNS)
        writer.writerows([r[c] for c in COLUMNS] for r in rows)
    print(f"plan_report: {len(rows)} account(s) -> {out}")
    return 0
