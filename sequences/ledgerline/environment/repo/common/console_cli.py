"""What the console's `bin/ledgerctl` plugins share (bin/ledgerctl.d/README.md): output, dates, and
calling the console as a team.

Reading commands print a table, or JSON with --json. Commands that change something act as a
console team (--as) and print the console's answer as JSON; a refusal exits non-zero with the
console's error code and detail on stderr.
"""

from __future__ import annotations

import datetime as dt
import json
import sys

TEAMS = ("finance-ops", "risk", "sales-ops", "legal", "onboarding", "support")


class ConsoleRefused(SystemExit):
    """The console answered with an error: exits with status 1 and prints the error."""

    def __init__(self, status: int, body: dict):
        super().__init__(1)
        self.status, self.body = status, body

    def __str__(self) -> str:
        return f"console: {self.status} {self.body.get('error', '')}: {self.body.get('detail', '')}".rstrip(": ")


def emit(args, data, table=None) -> None:
    """JSON with --json (or when there is no table), the table otherwise."""
    if getattr(args, "json", False) or table is None:
        print(json.dumps(data, indent=1, sort_keys=True, default=str))
    else:
        table(data)


def columns(rows: list[dict], spec: list[tuple[str, str, int]]) -> None:
    """A plain table: spec is [(key, heading, width)]; the last column is not padded."""
    print(" ".join(f"{heading:<{width}}" if n < len(spec) - 1 else heading for n, (_, heading, width) in enumerate(spec)))
    for row in rows:
        cells = []
        for n, (key, _, width) in enumerate(spec):
            value = row.get(key)
            text = "" if value is None else (" ".join(value) if isinstance(value, list) else str(value))
            cells.append(f"{text[:width]:<{width}}" if n < len(spec) - 1 else text)
        print(" ".join(cells))


def add_json(parser) -> None:
    parser.add_argument("--json", action="store_true", help="print JSON instead of a table")


def add_team(parser, help_text: str = "the console team acting") -> None:
    parser.add_argument("--as", dest="operator", required=True, choices=TEAMS, help=help_text)


def day(text: str | None, default: dt.date | None = None) -> dt.date:
    if not text:
        return default or dt.datetime.now(dt.timezone.utc).date()
    try:
        return dt.date.fromisoformat(text)
    except ValueError:
        raise SystemExit(f"{text!r} is not a date (YYYY-MM-DD)") from None


def api(method: str, path: str, body: dict | None, operator: str) -> dict:
    """One AdminAPI call as `operator`; ConsoleRefused on an error answer."""
    from common import console_client
    status, answer = console_client.call(method, path, body, operator=operator)
    if status >= 400:
        raise ConsoleRefused(status, answer)
    return answer


def job(name: str, body: dict, operator: str) -> dict:
    """One console job as `operator` (common/console_jobs.py); ConsoleRefused on an error answer."""
    from common import console_jobs
    status, answer = console_jobs.call(name, body, operator=operator)
    if status >= 400:
        raise ConsoleRefused(status, answer)
    return answer


def run(command, args) -> int:
    """Run a plugin command, turning a console refusal into its message and exit status 1."""
    try:
        return command(args) or 0
    except ConsoleRefused as refused:
        print(str(refused), file=sys.stderr)
        return 1


def audit_entries(subject: str) -> list[dict]:
    """The console's audit trail of a subject, oldest first (GET /audit, read as support)."""
    return api("GET", f"/audit?subject={subject}", None, "support").get("entries", [])
