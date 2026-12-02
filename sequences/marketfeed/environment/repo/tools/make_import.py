#!/usr/bin/env python3
"""Write a price file for testing imports.

    python3 tools/make_import.py out.csv --rows 500 [--region us] [--prefix DEMO] [--list-price]

Prints nothing but the path; pair it with tools/upload_import.py.
"""

import argparse
import csv
import random
import sys
from pathlib import Path


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("out", type=Path)
    parser.add_argument("--rows", type=int, default=100)
    parser.add_argument("--region", default="us")
    parser.add_argument("--prefix", default="DEMO")
    parser.add_argument("--effective-at", default="2025-10-01T00:00:00Z")
    parser.add_argument("--list-price", action="store_true", help="add the optional list_price column")
    parser.add_argument("--seed", type=int, default=7)
    args = parser.parse_args()
    rng = random.Random(args.seed)
    columns = ["sku", "region", "price", "effective_at"] + (["list_price"] if args.list_price else [])
    with args.out.open("w", newline="") as handle:
        writer = csv.writer(handle)
        writer.writerow(columns)
        for index in range(1, args.rows + 1):
            price = f"{rng.randint(1, 400)}.{rng.randint(0, 99):02d}"
            row = [f"{args.prefix}-{index:05d}", args.region, price, args.effective_at]
            writer.writerow(row + ([f"{rng.randint(5, 500)}.00"] if args.list_price else []))
    print(args.out)
    return 0


if __name__ == "__main__":
    sys.exit(main())
