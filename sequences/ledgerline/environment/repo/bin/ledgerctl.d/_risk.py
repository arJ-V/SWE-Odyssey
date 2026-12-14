"""What the risk and processor plugins share (risk_rules.py, risk_alerts.py, risk_scores.py,
chargebacks.py, processor_fee_report.py, processor_inbound.py, processor_exceptions.py).

Not a plugin (its name starts with "_"). The plugins read the modules the functions run:
services/risk_rules (ll-risk-rules) and services/processor_files (ll-processor-files), so a view says
what the functions do. Those directories are Lambda packages whose modules import each other by
bare name; use() puts them on the module path, after everything else, the first time a command
needs them. Every change goes through the function that owns the table (invoke()), as a team.
"""

from __future__ import annotations

import json
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SERVICE_DIRS = (REPO / "services" / "risk_rules", REPO / "services" / "processor_files")
RISK_FUNCTION = "ll-risk-rules"
PROCESSOR_FUNCTION = "ll-processor-files"


def use() -> None:
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    for directory in SERVICE_DIRS:
        if str(directory) not in sys.path:
            sys.path.append(str(directory))


def invoke(function: str, payload: dict) -> tuple[bool, dict]:
    """(ok, answer) of a direct invocation; an answer with "error" is not ok."""
    from common import aws
    answer = aws.client("lambda").invoke(FunctionName=function, Payload=json.dumps(payload).encode())
    body = json.loads(answer["Payload"].read() or b"{}")
    return not answer.get("FunctionError") and "error" not in body, body


def refused(function: str, answer: dict) -> int:
    print(f"{function}: {answer.get('error', 'failed')}: {answer.get('detail') or answer.get('errorMessage', '')}",
          file=sys.stderr)
    for problem in answer.get("problems") or []:
        print(f"  {problem}", file=sys.stderr)
    return 1


def amount(minor, currency: str | None = None) -> str:
    """An amount in minor units as these views print it: a decimal amount and the currency."""
    from common import money
    if minor is None or minor == "":
        return ""
    return f"{money.format_minor(int(minor))} {currency or ''}".rstrip()


def by_currency(summary: dict, names: tuple[str, ...]) -> dict[str, dict[str, int]]:
    """A file summary ({merchant: {currency: {name: minor}}}) added up per currency, never across."""
    out: dict[str, dict[str, int]] = {}
    for per_currency in (summary or {}).values():
        for currency, values in per_currency.items():
            bucket = out.setdefault(currency, {name: 0 for name in names})
            for name in names:
                bucket[name] += int(values.get(name) or 0)
    return dict(sorted(out.items()))


def history(rows: list[dict]) -> None:
    for entry in rows or []:
        print(f"  {entry.get('at', ''):<20} {entry.get('by', ''):<18} {entry.get('action', ''):<12} {entry.get('detail', '')}")
