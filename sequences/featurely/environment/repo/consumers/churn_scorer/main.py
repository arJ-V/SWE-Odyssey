"""Nightly churn scores: `featctl run churn_scorer --date YYYY-MM-DD` (job churn-score).

Reads the nightly CSV export of that day, $FEATURELY_HOME/exports/customer_features_<YYYYMMDD>.csv
(`featctl export-csv`, job csv-export), scores every row with models/churn_v4.json and writes
$FEATURELY_HOME/scores/churn/<YYYYMMDD>.jsonl: one {"customer_id", "score", "model"} per line,
sorted by customer_id.
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import json
import sys

from consumers.churn_scorer import model as churn_model
from featurely import config

MODEL = "models/churn_v4.json"


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="featctl run churn_scorer")
    parser.add_argument("--date", required=True, help="the scoring day, YYYY-MM-DD")
    args = parser.parse_args(argv)
    day = dt.date.fromisoformat(args.date)
    cfg = config.load()
    source = cfg.exports_dir / f"customer_features_{day:%Y%m%d}.csv"
    if not source.is_file():
        print(f"churn_scorer: no export for {day} ({source}); the csv-export job runs first", file=sys.stderr)
        return 1
    model = churn_model.load(cfg.repo / MODEL)
    with open(source, newline="", encoding="utf-8") as handle:
        rows = list(csv.DictReader(handle))
    out = cfg.scores_dir / "churn" / f"{day:%Y%m%d}.jsonl"
    out.parent.mkdir(parents=True, exist_ok=True)
    with open(out, "w", encoding="utf-8") as handle:
        for row in sorted(rows, key=lambda r: r["customer_id"]):
            handle.write(json.dumps({"customer_id": row["customer_id"], "score": model.score(row),
                                     "model": model.name}) + "\n")
    print(f"churn_scorer: {len(rows)} customer(s) scored with {model.name} -> {out}")
    return 0
