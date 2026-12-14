"""Copy the nightly CSV exports to Analytics' notebook share (job analytics-sync).

    python3 tools/sync_exports.py --to DIR [--days N]

Copies $FEATURELY_HOME/exports/customer_features_<YYYYMMDD>.csv of the last N days (default 7) to
DIR, where Analytics' notebooks read them. Analytics moved to the warehouse; the job is off.
"""

from __future__ import annotations

import argparse
import shutil
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from featurely import config  # noqa: E402


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--to", required=True, type=Path)
    parser.add_argument("--days", type=int, default=7)
    args = parser.parse_args(argv)
    exports = sorted(config.load().exports_dir.glob("customer_features_*.csv"))[-args.days:]
    args.to.mkdir(parents=True, exist_ok=True)
    for path in exports:
        shutil.copy2(path, args.to / path.name)
    print(f"sync_exports: {len(exports)} file(s) to {args.to}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
