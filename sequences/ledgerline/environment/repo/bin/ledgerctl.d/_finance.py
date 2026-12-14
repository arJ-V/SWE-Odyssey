"""What the finance plugin shares (finance.py). Not a plugin (its name starts with "_").

The finance commands read the ledger with the same modules ll-finance-reports runs
(services/finance_reports), so what a command prints is what the nightly run keeps. That directory
is a Lambda package whose modules import each other by their bare names; use() puts it on the
module path, after everything else, the first time a finance command needs it.
"""

from __future__ import annotations

import datetime as dt
import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SERVICE_DIR = REPO / "services" / "finance_reports"
FUNCTION = "ll-finance-reports"


def use() -> None:
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    if str(SERVICE_DIR) not in sys.path:
        sys.path.append(str(SERVICE_DIR))


def day(text: str | None) -> str:
    """A day from the command line; yesterday (UTC) when none is given, as the nightly run does."""
    if not text:
        return (dt.datetime.now(dt.timezone.utc).date() - dt.timedelta(days=1)).isoformat()
    try:
        return dt.date.fromisoformat(text).isoformat()
    except ValueError:
        raise SystemExit(f"{text!r} is not a date (YYYY-MM-DD)") from None


def invoke(payload: dict) -> tuple[bool, dict]:
    """(ok, answer) of a direct invocation of ll-finance-reports."""
    from common import aws
    answer = aws.client("lambda").invoke(FunctionName=FUNCTION, Payload=json.dumps(payload).encode())
    body = json.loads(answer["Payload"].read() or b"{}")
    return not answer.get("FunctionError") and "error" not in body, body


def print_table(rows: list[list[str]], limit: int = 28) -> None:
    """Rows of text (the first is the heading) as aligned columns; the last column is not padded."""
    if not rows:
        return
    widths = [min(limit, max(len(row[n]) for row in rows)) for n in range(len(rows[0]))]
    for row in rows:
        cells = [text[:widths[n]].ljust(widths[n]) if n < len(row) - 1 else text for n, text in enumerate(row)]
        print("  ".join(cells).rstrip())


def refused(answer: dict) -> int:
    print(f"{FUNCTION}: {answer.get('error', 'failed')}: {answer.get('detail') or answer.get('errorMessage', '')}",
          file=sys.stderr)
    for problem in answer.get("problems") or []:
        print(f"  {json.dumps(problem, sort_keys=True, default=str)}", file=sys.stderr)
    return 1
