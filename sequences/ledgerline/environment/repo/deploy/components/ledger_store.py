"""Ledger store: the tables that are the source of truth, and the operators' tables beside them."""

from support import ensure_table, log

ORDER = 20


def deploy() -> None:
    ensure_table("ledger_entries", "account_id", sort="seq", sort_type="N")
    ensure_table("balances", "account_id")
    ensure_table("transactions", "txn_ref", indexes=[
        {"name": "by_account", "key": "account_id", "sort": "posted_at"},
        {"name": "by_processor_ref", "key": "processor_ref"}])
    ensure_table("idempotency", "key", ttl="expires_at")
    ensure_table("recon_findings", "account_id")
    ensure_table("merchants", "merchant_id")
    ensure_table("merchant_terms", "merchant_id")
    ensure_table("payout_holds", "hold_id", indexes=[{"name": "by_merchant", "key": "merchant_id", "sort": "placed_at"}])
    ensure_table("console_audit", "audit_id", indexes=[{"name": "by_subject", "key": "subject", "sort": "at"}])
    ensure_table("ops_applied", "step")
    ensure_table("payout_runs", "run_id")
    ensure_table("gl_journal", "day", sort="line_id")
    ensure_table("risk_signals", "signal_key", sort="window")
    ensure_table("processor_recon", "charge_id")
    log("ledger store ready: 14 tables")
