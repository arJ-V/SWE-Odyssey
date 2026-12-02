"""Statement formats. Amounts are printed as decimal amounts; everything else is as in the ledger."""

from __future__ import annotations

import csv
import io
import json

from common import money

CSV_COLUMNS = ("seq", "posted_at", "type", "txn_ref", "side", "amount", "payer_ref")


def to_json(statement: dict) -> bytes:
    document = dict(statement)
    document["lines"] = [dict(line, amount=money.format_minor(line["amount"])) for line in statement["lines"]]
    document["totals"] = {name: money.format_minor(value) for name, value in statement["totals"].items()}
    return (json.dumps(document, indent=2, sort_keys=True) + "\n").encode()


def to_csv(statement: dict) -> bytes:
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(CSV_COLUMNS)
    for line in statement["lines"]:
        cents = money.to_major(line["amount"])
        writer.writerow([line["seq"], line["posted_at"], line["type"], line["txn_ref"], line["side"],
                         f"{cents:.2f}", line["payer_ref"]])
    return buffer.getvalue().encode()
