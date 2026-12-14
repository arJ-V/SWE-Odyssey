"""What one run of a report reads from the ledger, read once.

A report run (a day's reports, or a period close over a month of days) reads the same ledger
accounts and transactions many times. A LedgerView reads each ledger account's entries once, the
transactions of a range of days once, and each transaction row once, through common/ledger_read.py,
and keeps them for the run. It is never kept across invocations: every run sees the ledger as it
is when the run starts.
"""

from __future__ import annotations

from common import accounts, journal, ledger_read, money


class LedgerView:
    def __init__(self, rows: list[dict] | None = None):
        self._rows = rows
        self._entries: dict[str, list[dict]] = {}
        self._txns: dict[str, dict | None] = {}
        self._range: tuple[str, str] | None = None
        self._by_day: dict[str, list[dict]] = {}

    # --- balances rows ---------------------------------------------------------------------------
    def rows(self) -> list[dict]:
        if self._rows is None:
            self._rows = ledger_read.balance_rows()
        return self._rows

    def merchant_accounts(self, merchant_id: str | None = None) -> list[tuple[str, str]]:
        """(merchant_id, merchant account) of every merchant account the ledger knows, in order."""
        found = {(row["merchant_id"], row["account"]) for row in self.rows()
                 if row.get("account") and row.get("merchant_id") and row["merchant_id"] != accounts.PLATFORM
                 and not accounts.is_platform(row["account_id"])}
        return sorted(pair for pair in found if merchant_id is None or pair[0] == merchant_id)

    def platform_accounts(self) -> list[str]:
        return sorted(row["account_id"] for row in self.rows() if accounts.is_platform(row["account_id"]))

    def account_currency(self, account: str, merchant_id: str) -> str:
        """The currency a merchant account's balances rows record, else its merchant's."""
        for row in self.rows():
            if row.get("account") == account and row.get("currency"):
                return row["currency"]
        return journal.merchant_currency(merchant_id)

    def platform_currency(self, ledger_account: str) -> str:
        for row in self.rows():
            if row["account_id"] == ledger_account and row.get("currency"):
                return row["currency"]
        return money.DEFAULT_CURRENCY

    # --- entries ---------------------------------------------------------------------------------
    def entries(self, ledger_account: str) -> list[dict]:
        """Every entry of one ledger account, in sequence order."""
        if ledger_account not in self._entries:
            self._entries[ledger_account] = sorted(ledger_read.entries(ledger_account), key=lambda entry: int(entry["seq"]))
        return self._entries[ledger_account]

    # --- transactions ----------------------------------------------------------------------------
    def load_days(self, first: str, last: str) -> None:
        """Read the transactions of every day from `first` to `last` at once."""
        if self._range and self._range[0] <= first and last <= self._range[1]:
            return
        txns = journal.transactions_between(first, last, journal.ledger_keys(self.rows()))
        self._range, self._by_day = (first, last), {}
        for txn in txns:
            self._by_day.setdefault(str(txn.get("posted_at", ""))[:10], []).append(txn)
            self._txns[txn["txn_ref"]] = txn

    def transactions_on(self, day: str) -> list[dict]:
        if not self._range or not self._range[0] <= day <= self._range[1]:
            self.load_days(day, day)
        return list(self._by_day.get(day, []))

    def transaction(self, txn_ref: str) -> dict | None:
        if txn_ref not in self._txns:
            self._txns[txn_ref] = ledger_read.transaction(txn_ref)
        return self._txns[txn_ref]
