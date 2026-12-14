"""The processor's daily files in s3://ll-processor-inbound/ (docs/runbooks/processor-files.md).

One file per kind and day, `<prefix><YYYY-MM-DD>.csv`, UTF-8, with a header line; columns in any
order, extra columns kept. A file missing a column we read is refused whole (`missing_columns`); a
row that cannot be read is reported with its line number and skipped. Settlement reports carry
minor units; fee and dispute reports decimal amounts in the charge's currency. Dispute statuses are
the processor's (STATUSES).
"""

from __future__ import annotations

import csv
import io
import re

KINDS = {
    "reports/": {"kind": "settlement", "columns": ("charge_id", "amount", "currency", "captured_at")},
    "fees/": {"kind": "fees", "columns": ("charge_id", "currency", "interchange", "scheme_fee", "processing_fee",
                                          "total_fee")},
    "disputes/": {"kind": "disputes", "columns": ("dispute_id", "charge_id", "amount", "currency", "reason", "status",
                                                  "opened_on", "decided_on")},
}
# The processor's dispute statuses, and what each means for us.
STATUSES = {"warning_needs_response": "open", "needs_response": "open", "under_review": "open",
            "won": "won", "lost": "lost", "warning_closed": "closed"}
_NAME = re.compile(r"^(?P<prefix>[a-z]+/)(?P<day>\d{4}-\d{2}-\d{2})\.csv$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_CURRENCY = re.compile(r"^[A-Za-z]{3}$")


class FileRefused(ValueError):
    def __init__(self, code: str, detail: str):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail = code, detail


def kind_of(key: str) -> tuple[str, str]:
    """(prefix, day) of a processor file key; FileRefused for a key that is not one."""
    match = _NAME.match(key or "")
    if not match or match.group("prefix") not in KINDS:
        raise FileRefused("unknown_file", f"{key!r} is not <{'|'.join(p.rstrip('/') for p in KINDS)}>/<YYYY-MM-DD>.csv")
    return match.group("prefix"), match.group("day")


def read(prefix: str, body: str) -> tuple[list[dict], list[dict]]:
    """(rows with their line numbers, problems). Rows keep every column, trimmed."""
    if body.startswith("﻿"):
        body = body[1:]
    reader = csv.DictReader(io.StringIO(body))
    header = [name.strip() for name in reader.fieldnames or []]
    missing = [name for name in KINDS[prefix]["columns"] if name not in header]
    if missing:
        raise FileRefused("missing_columns", f"the file has no {', '.join(missing)} column")
    rows, problems = [], []
    for number, raw in enumerate(reader, start=2):
        row = {str(k).strip(): (v or "").strip() for k, v in raw.items() if k is not None}
        if not any(row.values()):
            continue
        if None in raw:
            problems.append({"line": number, "problem": "more fields than the header names"})
            continue
        problem = row_problem(prefix, row)
        if problem:
            problems.append({"line": number, "problem": problem, "ref": row.get("dispute_id") or row.get("charge_id", "")})
            continue
        row["currency"] = row["currency"].upper()
        row["line"] = number
        rows.append(row)
    return rows, problems


def row_problem(prefix: str, row: dict) -> str | None:
    if not row.get("charge_id"):
        return "no charge_id"
    if not _CURRENCY.match(row.get("currency", "")):
        return f"currency {row.get('currency')!r} is not an ISO code"
    if prefix == "disputes/":
        if not row.get("dispute_id"):
            return "no dispute_id"
        if row.get("status") not in STATUSES:
            return f"status {row.get('status')!r} is not one the processor documents"
        if not _DAY.match(row.get("opened_on", "")):
            return "opened_on is not a day"
        if STATUSES[row["status"]] in ("won", "lost") and not _DAY.match(row.get("decided_on", "")):
            return "a decided dispute needs decided_on"
    if prefix == "reports/" and not re.match(r"^-?\d+$", row.get("amount", "")):
        return "amount is not a whole number of minor units"
    return None


def dispute_outcome(status: str) -> str:
    return STATUSES.get(status, "unknown")


def write(prefix: str, rows: list[dict]) -> str:
    """A file of `prefix`'s kind (the processor's own layout): for tests and `simulate`."""
    columns = KINDS[prefix]["columns"]
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(columns), extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    for row in rows:
        writer.writerow({name: row.get(name, "") for name in columns})
    return out.getvalue()
