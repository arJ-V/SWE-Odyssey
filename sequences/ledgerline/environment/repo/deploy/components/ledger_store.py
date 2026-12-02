"""Ledger store: the tables that are the source of truth."""

from support import ensure_table, log

ORDER = 20


def deploy() -> None:
    ensure_table("ledger_entries", "account_id", sort="seq", sort_type="N")
    ensure_table("balances", "account_id")
    ensure_table("transactions", "txn_ref")
    ensure_table("idempotency", "key", ttl="expires_at")
    ensure_table("recon_findings", "account_id")
    log("ledger store ready: ledger_entries, balances, transactions, idempotency, recon_findings")
