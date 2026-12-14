"""The payment files of a payout run, one per rail, in s3://ll-payout-files/runs/<run id>/.

bank.txt (the bank's fixed-width format, one 90-character record per payout):
    columns  1-2   record type "PY"
             3-26  merchant account id, left-aligned
            27-52  our payout reference (txn_ref), left-aligned
            53-67  amount, right-aligned, as a decimal amount
            68-70  currency code
            71-90  run id, left-aligned
    first record "HD" + run id, last record "TR" + count and total (as a decimal amount)

wallet.xml (the platform wallet's batch import):
    <payoutBatch run="..."><payout account="..." ref="..." currency="...">12.50</payout>...</payoutBatch>
"""

from __future__ import annotations

from xml.sax.saxutils import quoteattr

from common import aws, money, settings


def bank_file(run_id: str, requests: list[dict]) -> str:
    lines = [f"HD{run_id:<88}"]
    total = 0
    for request in requests:
        total += request["amount"]
        lines.append(f"PY{request['account_id']:<24}{request['txn_ref']:<26}{money.format_minor(request['amount']):>15}"
                     f"{request['currency']:<3}{run_id:<20}")
    lines.append(f"TR{len(requests):>8}{money.format_minor(total):>15}{'':<65}")
    return "\n".join(lines) + "\n"


def wallet_file(run_id: str, requests: list[dict]) -> str:
    parts = [f"<payoutBatch run={quoteattr(run_id)}>"]
    for request in requests:
        parts.append(f"  <payout account={quoteattr(request['account_id'])} ref={quoteattr(request['txn_ref'])} "
                     f"currency={quoteattr(request['currency'])}>{money.format_minor(request['amount'])}</payout>")
    parts.append("</payoutBatch>")
    return "\n".join(parts) + "\n"


def write(run_id: str, requests: list[dict]) -> list[str]:
    s3 = aws.client("s3")
    keys = []
    by_rail = {"bank": [r for r in requests if r["rail"] == "bank"],
               "platform_wallet": [r for r in requests if r["rail"] == "platform_wallet"]}
    if by_rail["bank"]:
        key = f"runs/{run_id}/bank.txt"
        s3.put_object(Bucket=settings.PAYOUT_FILES_BUCKET, Key=key, Body=bank_file(run_id, by_rail["bank"]).encode())
        keys.append(key)
    if by_rail["platform_wallet"]:
        key = f"runs/{run_id}/wallet.xml"
        s3.put_object(Bucket=settings.PAYOUT_FILES_BUCKET, Key=key, Body=wallet_file(run_id, by_rail["platform_wallet"]).encode())
        keys.append(key)
    return keys
