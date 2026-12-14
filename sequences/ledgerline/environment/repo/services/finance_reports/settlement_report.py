"""The settlement report (docs/runbooks/finance-settlement-report.md).

For one settlement day: every merchant account's settlement through that day, its net, and what
the net is made of, by transaction type. The types are the ones settlement moves: the report reads
ll-settlement-compute's own list (`SETTLED_TXN_TYPES` in services/settlement_compute/handler.py,
packaged with this function), so it reports what settlement does, not what someone remembered it
does. A type settlement moves gets its own column; an entry of a type it does not move, posted since
the previous settlement's day, is reported as left on pending.

A merchant account's settlement through a day is the debit on its pending ledger account under
the settlement's client reference `settle-<day>` (ADR-0012). For each account:

    expected   the entries of the settled types posted up to the end of the day, less every earlier
               settlement: what ll-settlement-compute would compute from the entries the
               settlement found (those before it in the account's sequence)
    by type    the same entries less those the previous settlement already covered
               (posted up to its own day, before it in the sequence)
    carried    expected less the sum by type: what earlier settlements left behind or took ahead

    status     settled       the settlement's net is what was expected
               differs       it is not (net and expected both shown)
               due          no settlement through the day, and something was due
               nothing_due  no settlement, and nothing was due
"""

from __future__ import annotations

from common import accounts, ledger_write

from services.settlement_compute import handler as settlement_compute

SETTLEMENT = "settlement"
CLIENT_REF_PREFIX = "settle-"


def settled_types() -> list[str]:
    """Settlement's list, in its order."""
    return list(settlement_compute.SETTLED_TXN_TYPES)


def column_types() -> list[str]:
    """The types with a column: every settled type but the settlement itself."""
    return [name for name in settled_types() if name != SETTLEMENT]


def _settlements(entries: list[dict]) -> list[dict]:
    """The account's settlement debits on pending, in sequence order."""
    return [entry for entry in entries if entry["txn_type"] == SETTLEMENT and entry["side"] == "debit"]


def _through(entry: dict) -> str | None:
    ref = str(entry.get("client_ref") or "")
    return ref[len(CLIENT_REF_PREFIX):] if ref.startswith(CLIENT_REF_PREFIX) else None


def _covered(entries: list[dict], types: set[str], through: str, before_seq: int) -> dict[str, list[dict]]:
    """Entries of `types` posted up to the end of `through` and before `before_seq`, by type."""
    out: dict[str, list[dict]] = {}
    for entry in entries:
        if int(entry["seq"]) >= before_seq:
            break
        if entry["txn_type"] in types and str(entry.get("posted_at", ""))[:10] <= through:
            out.setdefault(entry["txn_type"], []).append(entry)
    return out


def account_row(merchant_id: str, account: str, currency: str, entries: list[dict], day: str,
                types: list[str]) -> tuple[dict, list[dict]]:
    """One merchant account's row for the settlement through `day`, and the entries it is made of."""
    settled = set(types)
    others = settled - {SETTLEMENT}
    debits = _settlements(entries)
    this = next((entry for entry in debits if _through(entry) == day), None)
    if this:
        cut = int(this["seq"])
    else:
        # No settlement through the day: what was due is what the next settlement found.
        following = next((entry for entry in debits if (_through(entry) or "") > day), None)
        cut = int(following["seq"]) if following else (int(entries[-1]["seq"]) + 1 if entries else 1)
    earlier = [entry for entry in debits if int(entry["seq"]) < cut]
    previous = earlier[-1] if earlier else None

    now = _covered(entries, others, day, cut)
    before = _covered(entries, others, _through(previous) or "", int(previous["seq"])) if previous else {}
    before_refs = {(entry["account_id"], entry["seq"]) for found in before.values() for entry in found}

    row = {"merchant_id": merchant_id, "account": account, "currency": currency,
           "settlement_ref": this["txn_ref"] if this else "", "net": int(this["amount"]) if this else None}
    made_of = []
    total_by_type = 0
    for name in [name for name in types if name != SETTLEMENT]:
        amount = 0
        for entry in now.get(name, []):
            if (entry["account_id"], entry["seq"]) not in before_refs:
                amount += ledger_write.signed(entry)
                made_of.append(entry)
        row[f"type:{name}"] = amount
        total_by_type += amount
    expected = sum(ledger_write.signed(entry) for found in now.values() for entry in found) \
        - sum(int(entry["amount"]) for entry in earlier)
    row["expected"] = expected
    row["carried"] = expected - total_by_type
    if this:
        row["status"] = "settled" if int(this["amount"]) == expected else "differs"
    else:
        row["status"] = "due" if expected > 0 else "nothing_due"

    # What came onto pending since the previous settlement's day that this settlement does not move.
    since = (_through(previous) or "") if previous else ""
    left: dict[str, int] = {}
    for entry in entries:
        if int(entry["seq"]) >= cut:
            break
        if entry["txn_type"] not in settled and since < str(entry.get("posted_at", ""))[:10] <= day:
            left[entry["txn_type"]] = left.get(entry["txn_type"], 0) + ledger_write.signed(entry)
    row["left_on_pending"] = {name: value for name, value in sorted(left.items()) if value}
    return row, [{"account": account, "seq": int(entry["seq"]), "posted_at": entry.get("posted_at", ""),
                  "txn_ref": entry["txn_ref"], "txn_type": entry["txn_type"], "side": entry["side"],
                  "amount": int(entry["amount"]), "currency": currency} for entry in made_of]


def build(day: str, view, merchant_id: str | None = None, *, with_entries: bool = True) -> dict:
    """The settlement report of `day` (settlements through that day)."""
    types = settled_types()
    rows, entries_out, headers = [], [], {}
    for merchant, account in view.merchant_accounts(merchant_id):
        currency = view.account_currency(account, merchant)
        entries = view.entries(accounts.ledger_account(account, "merchant_pending"))
        row, made_of = account_row(merchant, account, currency, entries, day, types)
        if row["status"] == "nothing_due" and not row["left_on_pending"]:
            continue
        rows.append(row)
        if with_entries:
            entries_out += made_of
        if row["settlement_ref"]:
            headers.setdefault(row["settlement_ref"], []).append(row)

    problems = []
    for ref, members in sorted(headers.items()):
        header = view.transaction(ref) or {}
        if header.get("through") and header["through"] != day:
            problems.append({"settlement_ref": ref, "problem": f"the transaction says through {header['through']}"})
        posted: dict[str, int] = {}
        for row in members:
            posted[row["currency"]] = posted.get(row["currency"], 0) + int(row["net"])
        recorded = {item["currency"]: int(item["net"]) for item in header.get("nets") or []}
        if header and recorded != posted:
            problems.append({"settlement_ref": ref, "problem": "the nets of the transaction are not its entries",
                             "transaction": recorded, "entries": posted})

    totals: dict[str, dict] = {}
    for row in rows:
        total = totals.setdefault(row["currency"], {"currency": row["currency"], "net": 0, "expected": 0, "accounts": 0})
        total["net"] += int(row["net"] or 0)
        total["expected"] += row["expected"]
        total["accounts"] += 1
    counts: dict[str, int] = {}
    for row in rows:
        counts[row["status"]] = counts.get(row["status"], 0) + 1
    return {
        "report": "settlement",
        "day": day,
        "merchant": merchant_id,
        "settled_types": types,
        "columns": column_types(),
        "rows": rows,
        "entries": entries_out,
        "problems": problems,
        "statuses": dict(sorted(counts.items())),
        "totals": [totals[currency] for currency in sorted(totals)],
    }


def tables(report: dict) -> dict:
    return {"settlement": (report["rows"], report["columns"]), "settlement_entries": (report["entries"], None)}


def clean(report: dict) -> bool:
    """True when nothing in the report needs finance: every row settled or nothing due, no problem."""
    return not report["problems"] and all(row["status"] in ("settled", "nothing_due") for row in report["rows"])
