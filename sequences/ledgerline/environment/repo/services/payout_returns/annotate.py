"""Notes on a returned payout's entries, through the maintenance path (ADR-0018).

A return moves no money, but whoever reads the ledger must see it next to the payout: the payout's
leg on payable and its leg on paidout each get a `note` (the one attribute the `maintenance` rule
lets an amendment set). ll-poster applies the note as a maintenance posting (`annotate`), once per
request identity: the client reference is `pr-<returned reference>-<ledger account suffix>`, so a
returns file read twice, or the same return seen in an acknowledgement and again in a returns file,
asks for the same note under the same identity.

A note replaces the entry's note, so the new note keeps what the entry already said: an earlier note
(support's explanation, an earlier return of the same payout) comes first, then this return. An entry
whose note already names this return is left alone.
"""

from __future__ import annotations

from common import accounts, ledger_read, maintenance

MAX_NOTE = 900
SEPARATOR = " | "


def payout_entries(payout_ref: str, account_id: str) -> list[dict]:
    """The payout's entries: its leg on the account's payable and on its paidout ledger account."""
    found = []
    for role in ("merchant_payable", "payout_clearing"):
        found += [e for e in ledger_read.entries(accounts.ledger_account(account_id, role)) if e["txn_ref"] == payout_ref]
    return found


def note_for(row: dict) -> str:
    what = "rejected" if row.get("kind") == "rejection" else "returned"
    sent = f"sent again as {row['return_id']}, " if row["return_id"] != row["payout_ref"] else ""
    return (f"payout {sent}{what} by {row['rail']} on {row['returned_on']}: {row['reason']} ({row['meaning']}); "
            f"payout_returns {row['return_id']}")


def combined(existing: str | None, addition: str) -> str:
    if not existing:
        return addition[:MAX_NOTE]
    text = f"{existing}{SEPARATOR}{addition}"
    if len(text) <= MAX_NOTE:
        return text
    return ("..." + text[-(MAX_NOTE - 3):])


def requests_for(row: dict, entries: list[dict]) -> list[dict]:
    addition = note_for(row)
    out = []
    for entry in entries:
        if f"payout_returns {row['return_id']}" in (entry.get("note") or ""):
            continue
        suffix = accounts.split(entry["account_id"])[1]
        out.append(maintenance.request("annotate", merchant_id=row["merchant_id"], account_id=row["account_id"],
                                       client_ref=f"pr-{row['return_id']}-{suffix}", ledger_account=entry["account_id"],
                                       seq=int(entry["seq"]), note=combined(entry.get("note"), addition)))
    return out


def payout_returned(row: dict) -> list[str]:
    """Ask the poster to note the return on the payout's entries; the txn_refs of the requests."""
    requests = requests_for(row, payout_entries(row["payout_ref"], row["account_id"]))
    return maintenance.submit(requests) if requests else []
