"""The development fixture (bin/ledgerctl dev seed): two merchants onboarded through the console, a
few captures each through the API. Safe to run again: onboarding answers 409 for a merchant that
exists, and the captures reuse their client references."""

from __future__ import annotations

import sys
from pathlib import Path

import yaml

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from common import api_client, console_client

FIXTURE = Path(__file__).with_name("dev_fixture.yaml")
AMOUNTS = (1250, 4999, 20000, 725, 8800, 15075)


def load(log=print) -> int:
    fixture = yaml.safe_load(FIXTURE.read_text())
    failed = 0
    for merchant in fixture["merchants"]:
        status, answer = console_client.call("POST", "/merchants", {
            "merchant_id": merchant["id"], "name": merchant["name"], "timezone": merchant["timezone"],
            "channel": merchant["channel"],
            "accounts": [{"account_id": a["id"], **({"timezone": a["timezone"]} if a.get("timezone") else {})}
                         for a in merchant["accounts"]]}, operator="onboarding")
        log(f"{merchant['id']}: onboarding answered {status}")
        failed += status not in (201, 409)
        for account in merchant["accounts"]:
            for number in range(fixture["captures_per_account"]):
                status, answer = api_client.post("/captures", {
                    "merchant_id": merchant["id"], "account_id": account["id"], "client_ref": f"dev-{account['id']}-{number}",
                    "amount": AMOUNTS[number % len(AMOUNTS)], "payer_ref": f"card_dev{number:05d}"})
                failed += status != 202
            log(f"{account['id']}: {fixture['captures_per_account']} captures sent")
    return 1 if failed else 0
