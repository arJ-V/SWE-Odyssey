"""Configuration: the data key and the operator settings in SSM Parameter Store."""

import yaml

from support import REPO, ensure_kms_alias, ensure_parameter, log

ORDER = 10

DATA_KEY_ALIAS = "alias/ledgerline-data"
PARAMETERS = {
    # How long ll-poster keeps recognising a repeated request (seconds).
    "/ledgerline/posting/dedup_window_seconds": "300",
}


def deploy() -> None:
    ensure_kms_alias(DATA_KEY_ALIAS, "ledgerline data key")
    for name, value in PARAMETERS.items():
        ensure_parameter(name, value)
    merchants = yaml.safe_load((REPO / "seed" / "merchants.yaml").read_text())["merchants"]
    count = 0
    for merchant in merchants:
        for account in merchant["accounts"]:
            ensure_parameter(f"/ledgerline/accounts/{account['id']}/tz", account["timezone"])
            count += 1
    log(f"config ready: {DATA_KEY_ALIAS}, {len(PARAMETERS)} settings, time zones of {count} merchant accounts")
