"""shipctl history <service>: the service's release records, newest first."""

from __future__ import annotations

from cli import emit


def register(sub) -> None:
    p = sub.add_parser("history", help="the service's release records, newest first")
    p.add_argument("service")
    p.add_argument("--limit", type=int, default=20)
    p.add_argument("--json", action="store_true")
    p.set_defaults(run=run)


def lines(rows: list[dict]):
    for row in rows:
        yield (f"{row['release_id']}  #{row.get('release_number', '-'):<3} {row.get('kind', 'deploy'):8} "
               f"{row['status']:11} version {row.get('version', '-'):>3}  "
               + (f"failed at {row['failed_stage']}" if row.get("failed_stage") else row.get("deployed_by", "")))


def run(args) -> int:
    from pipeline import records

    emit(records.history(args.service, args.limit), args.json, lines)
    return 0
