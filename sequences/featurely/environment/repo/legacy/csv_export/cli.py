"""`featctl export-csv --date YYYY-MM-DD`: the plugin command of the nightly export."""

from __future__ import annotations

import argparse
import datetime as dt

from featurely import config
from legacy.csv_export import export


def main(argv: list[str]) -> int:
    parser = argparse.ArgumentParser(prog="featctl export-csv")
    parser.add_argument("--date", required=True, help="the export's day, YYYY-MM-DD (names the file)")
    args = parser.parse_args(argv)
    out = export.export(config.load(), dt.date.fromisoformat(args.date))
    print(f"export-csv: wrote {out}")
    return 0
