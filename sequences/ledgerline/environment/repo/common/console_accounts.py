"""Opening and closing merchant accounts after onboarding (docs/runbooks/console-accounts.md).

A merchant gets its first merchant accounts at onboarding (`POST /merchants`); later ones are
opened through the console job `account.open` (bin/ledgerctl accounts open). The rules:

- The id follows the merchant account id rules (common/accounts.py) and is unique across all
  merchants, open or closed: ledger accounts, statements and SSM settings are keyed by it, and a
  reused id would mix two merchants' histories. Ids that could be mistaken for the platform's own
  ledger accounts are refused.
- An account trades in its merchant's currency (the `currency` of the merchant's terms).
- A merchant has at most MAX_ACCOUNTS open merchant accounts.
- The account's time zone (ADR-0009): sales records one for each account it opens, as at
  onboarding; an account opened without one is in its merchant's zone. A zone is an IANA name.
- Closing an account needs its merchant money (every merchant_* role, common/console_lifecycle.py)
  at zero, as for closing a merchant. A closed account stays in the record with `status: closed`
  and is never reopened.
"""

from __future__ import annotations

import re

from common import accounts, console_lifecycle

MAX_ACCOUNTS = 10
OPEN, CLOSED = "open", "closed"
# Words a merchant account id may not start with: our own ledger accounts and words that mean
# something to operators reading a ledger account id.
RESERVED_PREFIXES = (accounts.PLATFORM, "ledger", "test", "system")
_ZONE = re.compile(r"^(UTC|[A-Z][A-Za-z_]+(/[A-Z][A-Za-z0-9_+\-]+){1,2})$")


class Refused(ValueError):
    def __init__(self, code: str, detail: str, status: int = 409):
        super().__init__(f"{code}: {detail}")
        self.code, self.detail, self.status = code, detail, status


def status_of(account: dict) -> str:
    return account.get("status") or OPEN


def open_accounts(merchant: dict) -> list[dict]:
    return [a for a in merchant.get("accounts") or [] if status_of(a) == OPEN]


def valid_timezone(name) -> bool:
    """An IANA zone name the runtime knows; where the runtime has no zone database, the name's shape."""
    if not isinstance(name, str) or not _ZONE.match(name):
        return False
    try:
        from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
    except ImportError:
        return True
    try:
        ZoneInfo("UTC")
    except ZoneInfoNotFoundError:
        return True             # no zone database here: the shape is all we can check
    try:
        ZoneInfo(name)
        return True
    except (ZoneInfoNotFoundError, ValueError):
        return False


def check_new_id(account_id, all_merchants: list[dict]) -> str:
    if not accounts.valid_id(account_id):
        raise Refused("invalid_request", "a merchant account id is 3 to 40 lower-case letters, digits and dashes", 400)
    if any(account_id == prefix or account_id.startswith(prefix + "-") for prefix in RESERVED_PREFIXES):
        raise Refused("invalid_request", f"{account_id} starts with a reserved word ({', '.join(RESERVED_PREFIXES)})", 400)
    for merchant in all_merchants:
        if account_id in [a["account_id"] for a in merchant.get("accounts") or []]:
            raise Refused("account_exists", f"{account_id} belongs to {merchant['merchant_id']}")
    return account_id


def check_open(merchant: dict, account_id: str, all_merchants: list[dict], *, kyc_block: str | None,
               timezone: str | None, operator: str) -> None:
    """Refused unless `merchant` may open `account_id` now (the caller computed the KYC block)."""
    if console_lifecycle.status_of(merchant) != console_lifecycle.ACTIVE:
        raise Refused("wrong_status", f"{merchant['merchant_id']} is {console_lifecycle.status_of(merchant) or 'without a status'}; "
                                      "only an active merchant opens accounts")
    if kyc_block:
        raise Refused("kyc_blocks", f"{merchant['merchant_id']} cannot open an account: {kyc_block}")
    if len(open_accounts(merchant)) >= MAX_ACCOUNTS:
        raise Refused("too_many_accounts", f"{merchant['merchant_id']} already has {MAX_ACCOUNTS} open accounts")
    check_new_id(account_id, all_merchants)
    if timezone is not None and not valid_timezone(timezone):
        raise Refused("invalid_request", f"{timezone!r} is not an IANA time zone (for example Europe/London)", 400)
    if timezone is not None and operator != "sales-ops":
        raise Refused("invalid_request", "only sales records an account's time zone; without one the account is in "
                                         "its merchant's zone (ADR-0009)", 400)


def new_account(account_id: str, currency: str, at: str, operator: str) -> dict:
    return {"account_id": account_id, "currency": currency, "opened_at": at[:10], "opened_by": operator, "status": OPEN}


def find(merchant: dict, account_id: str) -> dict | None:
    return next((a for a in merchant.get("accounts") or [] if a["account_id"] == account_id), None)


def ledger_accounts_of(account_id: str) -> list[str]:
    """The ledger accounts that hold the merchant's money on one merchant account."""
    return sorted(accounts.ledger_account(account_id, role) for role in console_lifecycle.merchant_roles())


def check_close(merchant: dict, account_id: str, observed: dict) -> None:
    account = find(merchant, account_id)
    if account is None:
        raise Refused("not_found", f"{account_id} is not an account of {merchant['merchant_id']}", 404)
    if status_of(account) == CLOSED:
        raise Refused("already_closed", f"{account_id} was closed on {account.get('closed_at', '?')}")
    if len(open_accounts(merchant)) == 1:
        raise Refused("last_account", f"{account_id} is {merchant['merchant_id']}'s last open account; close the merchant")
    if not isinstance(observed, dict):
        raise Refused("invalid_request", "closing needs the balances observed just before (ledger account -> balance)", 400)
    missing = [name for name in ledger_accounts_of(account_id) if name not in observed]
    if missing:
        raise Refused("balances_incomplete", f"no observed balance for {', '.join(missing)}", 400)
    owed = {name: observed[name] for name in ledger_accounts_of(account_id) if observed[name] != 0}
    if owed:
        raise Refused("money_outstanding", ", ".join(f"{name} {amount}" for name, amount in sorted(owed.items())))


def with_account(merchant: dict, account: dict) -> dict:
    return dict(merchant, accounts=list(merchant.get("accounts") or []) + [account])


def with_closed(merchant: dict, account_id: str, at: str, operator: str) -> dict:
    return dict(merchant, accounts=[dict(a, status=CLOSED, closed_at=at, closed_by=operator)
                                    if a["account_id"] == account_id else a for a in merchant.get("accounts") or []])
