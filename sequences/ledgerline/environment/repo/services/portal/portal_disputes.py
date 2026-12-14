"""GET /accounts/{account_id}/disputes (docs/api-portal.md).

A dispute posting is one whose rule has a leg on the account's `held` ledger account (the role with
suffix `held` in contracts/posting_rules.yaml); with no such role the list answers
`"enabled": false`. Postings are grouped by the entries' `dispute_id` (else `capture_ref`) and read
from their legs: money into held is held; out of held back to pending, released (won); out of held
elsewhere, given up (lost), with a debit of pending in the same posting as the fee.
"""

from __future__ import annotations

import portal_pages
from common import accounts, ledger_read, posting_rules

KIND = "disputes"
HELD_SUFFIX = "held"


def held_role() -> str | None:
    return next((role for role, suffix in accounts.roles().items() if suffix == HELD_SUFFIX), None)


def dispute_types(role: str | None = None) -> list[str]:
    role = role or held_role()
    if role is None:
        return []
    return sorted(name for name, rule in posting_rules.rules().items()
                  if any(leg.get("role") == role for leg in rule.get("legs") or ()))


def _moves(entries: list[dict]) -> dict[str, int]:
    """txn_ref -> credits minus debits on one ledger account."""
    out: dict[str, int] = {}
    for entry in entries:
        sign = 1 if entry["side"] == "credit" else -1
        out[entry["txn_ref"]] = out.get(entry["txn_ref"], 0) + sign * int(entry["amount"])
    return out


def posting_of(entry: dict, held_move: int, pending_move: int) -> dict:
    if held_move > 0:
        stage, moved, fee = "held", held_move, 0
    elif pending_move > 0:
        stage, moved, fee = "released", -held_move, 0
    else:
        stage, moved, fee = "lost", -held_move, max(0, -pending_move)
    return {"txn_ref": entry["txn_ref"], "type": entry["txn_type"], "stage": stage, "amount": moved, "fee": fee,
            "posted_at": entry["posted_at"]}


def disputes_of(account_id: str) -> list[dict] | None:
    """Every dispute with postings on the account, most recently changed first; None when the
    posting rules have no held account."""
    role = held_role()
    if role is None:
        return None
    types = set(dispute_types(role))
    held_entries = [e for e in ledger_read.entries(accounts.ledger_account(account_id, role)) if e.get("txn_type") in types]
    if not held_entries:
        return []
    pending_entries = [e for e in ledger_read.entries(accounts.ledger_account(account_id, "merchant_pending"))
                       if e.get("txn_type") in types]
    held_moves, pending_moves = _moves(held_entries), _moves(pending_entries)
    groups: dict[str, dict] = {}
    seen = set()
    for entry in sorted(held_entries, key=lambda e: (e["posted_at"], int(e["seq"]))):
        if entry["txn_ref"] in seen:
            continue
        seen.add(entry["txn_ref"])
        key = entry.get("dispute_id") or entry.get("capture_ref") or entry["txn_ref"]
        group = groups.setdefault(key, {"dispute_id": entry.get("dispute_id"), "capture_ref": entry.get("capture_ref"),
                                        "postings": []})
        group["postings"].append(posting_of(entry, held_moves.get(entry["txn_ref"], 0), pending_moves.get(entry["txn_ref"], 0)))
    out = []
    for key, group in groups.items():
        postings = group["postings"]
        held = sum(p["amount"] if p["stage"] == "held" else -p["amount"] for p in postings)
        last = postings[-1]
        status = "open" if held > 0 else ("won" if last["stage"] == "released" else "lost")
        out.append({"key": key, "dispute_id": group["dispute_id"], "capture_ref": group["capture_ref"], "status": status,
                    "amount": max((p["amount"] for p in postings if p["stage"] == "held"), default=0), "held": max(held, 0),
                    "fee": sum(p["fee"] for p in postings), "opened_at": postings[0]["posted_at"],
                    "updated_at": last["posted_at"], "decided_at": None if status == "open" else last["posted_at"],
                    "postings": postings})
    return sorted(out, key=lambda d: (d["updated_at"], d["key"]), reverse=True)


def disputes(event, account_id: str, merchant: dict) -> dict:
    currency = portal_pages.currency_of(merchant, account_id)
    found = disputes_of(account_id)
    if found is None:
        return {"account_id": account_id, "currency": currency, "enabled": False, "disputes": [], "open": 0, "held": 0,
                "next_cursor": None}
    status = portal_pages.query(event).get("status")
    if status and status not in ("open", "won", "lost"):
        raise portal_pages.BadRequest("invalid_request", "status is open, won or lost")
    size = portal_pages.limit(event)
    after = portal_pages.read_cursor(event, KIND, account_id)
    rows = [row for row in found if not status or row["status"] == status]
    if after is not None:
        rows = [row for row in rows if [row["updated_at"], row["key"]] < list(after)]
    shown, cursor = portal_pages.page(rows, size, KIND, account_id, lambda row: [row["updated_at"], row["key"]])
    return {"account_id": account_id, "currency": currency, "enabled": True,
            "open": sum(1 for row in found if row["status"] == "open"), "held": sum(row["held"] for row in found),
            "disputes": [{k: v for k, v in row.items() if k != "key"} for row in shown], "next_cursor": cursor}
