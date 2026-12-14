"""The pre-registry backfill (2024), kept for the notebooks that still read its tables.

    python3 tools/backfill_v0.py --name customer_spend_30d --sql features/customer_spend_30d/v1.sql --days 60

Evaluates a feature query for each of the last --days days (00:00Z) and writes the values to a table
of its own, backfill_v0.<name>(entity_id, day, value), in the offline store. It predates the
landing protocol: the known_* relations it gives the query are the whole staging views, whatever had
landed at the time, and windows are bounded by event time alone.
"""

from __future__ import annotations

import argparse
import datetime as dt
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from featurely import clock, config  # noqa: E402
from featurely.offline import db  # noqa: E402

RELATIONS = {"known_orders": "stg.orders", "known_refunds": "stg.refunds",
             "known_sessions": "stg.sessions", "known_support": "stg.support"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--name", required=True)
    parser.add_argument("--sql", required=True)
    parser.add_argument("--days", type=int, default=60)
    args = parser.parse_args(argv)
    sql = Path(args.sql).read_text(encoding="utf-8").strip().rstrip(";")
    cfg = config.load()
    con = db.connect(cfg)
    con.execute("CREATE SCHEMA IF NOT EXISTS backfill_v0")
    con.execute(f"CREATE TABLE IF NOT EXISTS backfill_v0.{args.name} (entity_id VARCHAR, day TIMESTAMP, value DOUBLE)")
    for relation, view in RELATIONS.items():
        con.execute(f"CREATE OR REPLACE TEMP VIEW {relation} AS SELECT * FROM {view}")
    last = clock.to_naive_utc(clock.day_start(clock.now()))
    for back in range(args.days):
        day = last - dt.timedelta(days=back)
        con.execute(f"DELETE FROM backfill_v0.{args.name} WHERE day = ?", [day])
        con.execute(f"INSERT INTO backfill_v0.{args.name} SELECT q.entity_id, $as_of, q.value FROM ({sql}) q",
                    {"as_of": day})
    rows = con.execute(f"SELECT count(*) FROM backfill_v0.{args.name}").fetchone()[0]
    print(f"backfill_v0.{args.name}: {args.days} day(s), {rows} row(s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
