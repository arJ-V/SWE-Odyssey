"""Configuration: the data key and the operator settings in SSM Parameter Store."""

from support import ensure_kms_alias, ensure_parameter, log

ORDER = 10

DATA_KEY_ALIAS = "alias/ledgerline-data"
PARAMETERS = {
    # How long ll-poster answers a repeated request from its record (seconds).
    "/ledgerline/posting/dedup_window_seconds": "300",
    # How long idempotency records are kept (the table's TTL).
    "/ledgerline/posting/idempotency_retention_days": "150",
    # The teams that may use the operator console.
    "/ledgerline/console/operators": "finance-ops,risk,sales-ops,legal,onboarding,support",
}


def deploy() -> None:
    ensure_kms_alias(DATA_KEY_ALIAS, "ledgerline data key")
    for name, value in PARAMETERS.items():
        ensure_parameter(name, value)
    log(f"config ready: {DATA_KEY_ALIAS}, {len(PARAMETERS)} settings")
