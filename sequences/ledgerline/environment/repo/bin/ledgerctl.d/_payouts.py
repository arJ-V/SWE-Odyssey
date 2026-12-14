"""What the payout plugins share (payout_returns.py, payout_recon.py, payout_schedule.py, payout_bank.py).

Not a plugin (its name starts with "_"). The payout plugins read the same modules the payout
functions run: services/payouts (rails, schedules) and services/payout_returns (the rails' files,
returns, reconciliation), so a view says what the functions will do. Those directories are
Lambda packages, whose modules import each other by their bare names; use() puts them on the
module path, after everything else, the first time a payout command needs them.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SERVICE_DIRS = (REPO / "services" / "payouts", REPO / "services" / "payout_returns")
RETURNS_FUNCTION = "ll-payout-returns"


def use() -> None:
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    for directory in SERVICE_DIRS:
        if str(directory) not in sys.path:
            sys.path.append(str(directory))


def invoke(function: str, payload: dict) -> tuple[bool, dict]:
    """(ok, answer) of a direct invocation."""
    from common import aws
    answer = aws.client("lambda").invoke(FunctionName=function, Payload=json.dumps(payload).encode())
    body = json.loads(answer["Payload"].read() or b"{}")
    return not answer.get("FunctionError") and "error" not in body, body


def amount(minor, currency: str | None = None) -> str:
    """An amount in minor units as the payout views print it: a decimal amount and the currency."""
    from common import money
    if minor is None:
        return ""
    return f"{money.format_minor(int(minor))} {currency or ''}".rstrip()


def totals(rows: list[dict], key: str = "amount") -> dict[str, int]:
    """Amounts in minor units added up per currency (never across currencies)."""
    out: dict[str, int] = {}
    for row in rows:
        currency = row.get("currency") or "USD"
        out[currency] = out.get(currency, 0) + int(row.get(key) or 0)
    return dict(sorted(out.items()))


def refused(answer: dict) -> int:
    print(f"{RETURNS_FUNCTION}: {answer.get('error', 'failed')}: {answer.get('detail') or answer.get('errorMessage', '')}",
          file=sys.stderr)
    return 1
