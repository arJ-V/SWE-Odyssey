"""A merchant's status and how it changes (docs/runbooks/console-lifecycle.md).

The `status` of a merchant record says whether we do business with the merchant:

    active      onboarded; payments are posted, settled and paid out
    suspended   payouts stop until the team that suspended the merchant reinstates it
    closed      the relationship has ended; nothing is owed either way, and it does not reopen

`ll-payouts` pays active merchants only, so a suspension stops payouts the way a payout hold
does, for every account at once. The posting path does not read the status: captures of a
suspended merchant are still accepted and posted, and settlement and statements carry on. A
suspension is the right tool when the whole relationship is in question (a merchant under
investigation, a contract being terminated); a payout hold (ADR-0011) is the right tool when a
particular payout must wait.

The rules here are what `ll-console` enforces and what `bin/ledgerctl lifecycle` checks before it
asks: which change each team may make, from which status, and what a change must carry. Nothing
here talks to AWS except `merchant_money()`, which reads balances for the closure check.
"""

from __future__ import annotations

from common import accounts

ACTIVE, SUSPENDED, CLOSED = "active", "suspended", "closed"
STATUSES = (ACTIVE, SUSPENDED, CLOSED)

# change -> (statuses it may start from, status it leads to, teams that may make it)
CHANGES = {
    "suspend": ((ACTIVE,), SUSPENDED, ("risk", "finance-ops")),
    "reinstate": ((SUSPENDED,), ACTIVE, ("risk", "finance-ops")),
    "close": ((ACTIVE, SUSPENDED), CLOSED, ("finance-ops",)),
}

# The shortest reason we accept. A reason is read later by somebody who was not there; "fraud" or
# "per call" does not tell them when the change can be undone.
MIN_REASON_WORDS = 4


class Refused(ValueError):
    """A change the rules do not allow. `code` is the console's error code; `status` its HTTP status."""

    def __init__(self, code: str, detail: str, status: int = 409):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail, self.status = code, detail, status


def status_of(merchant: dict) -> str:
    """The merchant's status as recorded (onboarding writes `active`); "" when the record has none,
    which no rule starts from and the payout run does not pay."""
    return merchant.get("status") or ""


def is_payable(merchant: dict) -> bool:
    """Whether the payout run considers the merchant at all, as services/payouts/handler.py decides
    it (its holds are checked after this)."""
    return status_of(merchant) == ACTIVE


def check_reason(reason) -> str:
    if not isinstance(reason, str) or not reason.strip():
        raise Refused("invalid_request", "a status change needs a reason", 400)
    text = " ".join(reason.split())
    if len(text.split(" ")) < MIN_REASON_WORDS:
        raise Refused("invalid_request", f"say why in at least {MIN_REASON_WORDS} words: whoever undoes this "
                                         "change reads the reason, not the ticket", 400)
    return text


def check_change(merchant: dict, change: str, operator: str) -> str:
    """The status the change leads to, or Refused: an unknown change, a team that may not make it,
    or a merchant whose status the change does not start from."""
    if change not in CHANGES:
        raise Refused("invalid_request", f"unknown status change {change!r}; one of {', '.join(sorted(CHANGES))}", 400)
    starts, leads_to, teams = CHANGES[change]
    if operator not in teams:
        raise Refused("forbidden", f"{operator} may not {change} a merchant ({', '.join(teams)} may)", 403)
    current = status_of(merchant)
    if current not in starts:
        raise Refused("wrong_status", f"{merchant.get('merchant_id')} is {current or 'without a status'}; {change} starts from "
                                      f"{' or '.join(starts)}")
    if change == "reinstate":
        suspended_by = (merchant.get("suspension") or {}).get("by")
        if suspended_by and suspended_by != operator:
            raise Refused("forbidden", f"{suspended_by} suspended {merchant.get('merchant_id')}; the team that "
                                       "suspended a merchant decides when it is reinstated", 403)
    return leads_to


def merchant_roles() -> list[str]:
    """The account roles that hold the merchant's own money (posting_rules.yaml roles named
    merchant_*): what has to be zero before the relationship can end."""
    return sorted(role for role in accounts.roles() if role.startswith("merchant_"))


def money_ledger_accounts(merchant: dict) -> list[str]:
    """Every ledger account that holds the merchant's money, over all of its merchant accounts."""
    out = []
    for account in merchant.get("accounts") or []:
        out += [accounts.ledger_account(account["account_id"], role) for role in merchant_roles()]
    return sorted(out)


def merchant_money(merchant: dict, read_balance=None) -> dict[str, int]:
    """ledger account -> balance for every account money_ledger_accounts() names. A ledger account
    with no postings has no balance row and counts as 0."""
    if read_balance is None:
        from common import ledger_read
        read_balance = ledger_read.balance_row
    out = {}
    for ledger_account in money_ledger_accounts(merchant):
        row = read_balance(ledger_account) or {}
        out[ledger_account] = int(row.get("balance", 0))
    return out


def check_closure(merchant: dict, observed: dict) -> None:
    """Refused unless `observed` (ledger account -> balance, as `bin/ledgerctl` read it) covers
    every ledger account that holds the merchant's money and every one of them is zero."""
    if not isinstance(observed, dict):
        raise Refused("invalid_request", "closing needs the balances observed just before (ledger account -> balance)", 400)
    expected = money_ledger_accounts(merchant)
    missing = [name for name in expected if name not in observed]
    if missing:
        raise Refused("balances_incomplete", f"no observed balance for {', '.join(missing)}", 400)
    owed = {name: observed[name] for name in expected if observed[name] != 0}
    if owed:
        listed = ", ".join(f"{name} {amount}" for name, amount in sorted(owed.items()))
        raise Refused("money_outstanding", f"the merchant's money is not all paid out or returned: {listed}")


def apply_change(merchant: dict, change: str, operator: str, at: str, reason: str, case: str | None = None) -> dict:
    """The merchant record after the change (the caller has checked it). Keeps every earlier change
    in `status_history`; `suspension` describes the current suspension, if any."""
    leads_to = CHANGES[change][1]
    entry = {"at": at, "by": operator, "change": change, "from": status_of(merchant), "to": leads_to, "reason": reason}
    if case:
        entry["case"] = case
    updated = dict(merchant, status=leads_to, status_changed_at=at, status_changed_by=operator,
                   status_history=list(merchant.get("status_history") or []) + [entry])
    if change == "suspend":
        updated["suspension"] = {"at": at, "by": operator, "reason": reason, **({"case": case} if case else {})}
    elif "suspension" in updated:
        del updated["suspension"]
    if change == "close":
        updated["closed_at"] = at
        updated["accounts"] = [dict(a, status="closed", closed_at=a.get("closed_at") or at)
                               for a in merchant.get("accounts") or []]
    return updated


def timeline(merchant: dict) -> list[dict]:
    """The merchant's status over time, oldest first, starting with onboarding."""
    out = [{"at": merchant.get("onboarded_at", ""), "by": merchant.get("channel", ""), "change": "onboarded",
            "to": ACTIVE}]
    return out + list(merchant.get("status_history") or [])
