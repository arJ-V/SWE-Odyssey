"""Merchant accounts and their ledger accounts.

A merchant account (`account_id` in the API, for example `example-main`) is what a merchant
trades on. In the ledger it is a family of ledger accounts, one per role a posting rule can
name: `example-main.pending`, `example-main.payable`, `example-main.fees`,
`example-main.clearing`, `example-main.paidout`. The roles and their suffixes are listed in
contracts/posting_rules.yaml. `ledger_entries` and `balances` are keyed by the ledger account
id; SSM settings and statements are keyed by the merchant account id.

The platform's own ledger accounts (treasury, reserves) are named `platform.<name>`; they belong
to no merchant account.
"""

from __future__ import annotations

import re

from common import registry

_ID = re.compile(r"^[a-z0-9][a-z0-9-]{2,39}$")
PLATFORM = "platform"


def roles() -> dict[str, str]:
    """role name -> ledger account suffix."""
    return dict(registry.load_yaml("posting_rules.yaml")["roles"])


def valid_id(value) -> bool:
    """Merchant ids and merchant account ids: lower-case letters, digits and dashes, 3 to 40 characters."""
    return isinstance(value, str) and bool(_ID.match(value))


def ledger_account(account_id: str, role: str) -> str:
    return f"{account_id}.{roles()[role]}"


def family(account_id: str) -> dict[str, str]:
    """role -> ledger account id, for every role."""
    return {role: f"{account_id}.{suffix}" for role, suffix in roles().items()}


def split(ledger_account_id: str) -> tuple[str, str]:
    """'example-main.pending' -> ('example-main', 'pending')."""
    account_id, _, suffix = ledger_account_id.rpartition(".")
    return account_id, suffix


def role_of(ledger_account_id: str) -> str | None:
    suffix = split(ledger_account_id)[1]
    return next((role for role, value in roles().items() if value == suffix), None)


def platform_account(name: str) -> str:
    return f"{PLATFORM}.{name}"


def is_platform(ledger_account_id: str) -> bool:
    return ledger_account_id.startswith(PLATFORM + ".")
