"""Resource names and operator settings.

Names are fixed here and used by the deploy components, the services and the tools alike.
Values an operator may change without a deploy live in SSM Parameter Store under /ledgerline/
and are read through parameter(); a missing parameter falls back to the default given here.
"""

from __future__ import annotations

import time

from botocore.exceptions import ClientError

from common import aws

ENTRIES_TABLE = "ledger_entries"
BALANCES_TABLE = "balances"
TRANSACTIONS_TABLE = "transactions"
IDEMPOTENCY_TABLE = "idempotency"
FINDINGS_TABLE = "recon_findings"
MERCHANTS_TABLE = "merchants"
TERMS_TABLE = "merchant_terms"
HOLDS_TABLE = "payout_holds"
AUDIT_TABLE = "console_audit"
OPS_TABLE = "ops_applied"
PAYOUT_RUNS_TABLE = "payout_runs"
GL_JOURNAL_TABLE = "gl_journal"
RISK_SIGNALS_TABLE = "risk_signals"
PROCESSOR_RECON_TABLE = "processor_recon"

# Secondary indexes (deploy/components/ledger_store.py, console.py).
TRANSACTIONS_BY_ACCOUNT = "by_account"
TRANSACTIONS_BY_PROCESSOR_REF = "by_processor_ref"
HOLDS_BY_MERCHANT = "by_merchant"
AUDIT_BY_SUBJECT = "by_subject"

POSTING_QUEUE = "ledger.fifo"
POSTING_DLQ = "ledger-dlq.fifo"

EVENT_BUS = "ledger-bus"
EVENT_SOURCE = "ledgerline"

STATEMENTS_BUCKET = "ll-statements"
PAYOUT_FILES_BUCKET = "ll-payout-files"
FINANCE_EXPORTS_BUCKET = "ll-finance-exports"
PROCESSOR_INBOUND_BUCKET = "ll-processor-inbound"

API_NAME = "LedgerAPI"
ADMIN_API_NAME = "AdminAPI"
MERCHANT_API_NAME = "MerchantAPI"
API_STAGE = "prod"
DATA_KEY_ALIAS = "alias/ledgerline-data"

SETTLEMENT_MACHINE = "SettlementMachine"

PARAMETER_ROOT = "/ledgerline"
DEDUP_WINDOW_PARAMETER = f"{PARAMETER_ROOT}/posting/dedup_window_seconds"
RETENTION_PARAMETER = f"{PARAMETER_ROOT}/posting/idempotency_retention_days"
OPERATORS_PARAMETER = f"{PARAMETER_ROOT}/console/operators"
DEFAULT_DEDUP_WINDOW_SECONDS = 300
DEFAULT_RETENTION_DAYS = 150
DEFAULT_TIMEZONE = "UTC"


_recent: dict[str, tuple[float, str | None]] = {}


def parameter(name: str, default: str | None = None, max_age: float = 0.0) -> str | None:
    """The value of an SSM parameter, or `default` when it does not exist.

    max_age (seconds) lets a caller that asks very often reuse the last answer for a moment;
    the default is to ask every time.
    """
    known = _recent.get(name)
    if max_age > 0 and known and time.monotonic() - known[0] < max_age:
        return known[1] if known[1] is not None else default
    try:
        value = aws.client("ssm").get_parameter(Name=name, WithDecryption=True)["Parameter"]["Value"]
    except ClientError as exc:
        if aws.error_code(exc) != "ParameterNotFound":
            raise
        value = None
    _recent[name] = (time.monotonic(), value)
    return value if value is not None else default


def remember_parameter(name: str, value: str | None) -> None:
    """Tell parameter() what the value is now (after writing it)."""
    _recent[name] = (time.monotonic(), value)


def dedup_window_seconds() -> int:
    return int(parameter(DEDUP_WINDOW_PARAMETER, str(DEFAULT_DEDUP_WINDOW_SECONDS), max_age=1.0))


def retention_days() -> int:
    return int(parameter(RETENTION_PARAMETER, str(DEFAULT_RETENTION_DAYS), max_age=60.0))


def timezone_parameter(account_id: str) -> str:
    return f"{PARAMETER_ROOT}/accounts/{account_id}/tz"


def account_timezone(account_id: str) -> str:
    """The IANA time zone recorded for a merchant account (UTC when none is recorded)."""
    return parameter(timezone_parameter(account_id), DEFAULT_TIMEZONE)


def queue_url(name: str) -> str:
    return aws.client("sqs").get_queue_url(QueueName=name)["QueueUrl"]
