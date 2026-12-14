"""Payout returns: ll-payout-returns on the rails' inbound bucket, and the payout_returns and payout_recon
tables (docs/runbooks/payouts-returns.md, payouts-reconciliation.md).

Deployed before `payouts`: ll-payouts reads payout_returns to send returned payouts again. The
function packages services/payouts beside its own directory, for the rail registry's reader
(services/payouts/rails.py), which both functions use.
"""

from support import (BASIC_EXECUTION, FUNCTION_ENDPOINT, LAMBDA_TRUST, REPO, allow_invoke, ensure_bucket,
                     ensure_bucket_notification, ensure_function, ensure_role, ensure_table, log, package_service,
                     role_policy)

ORDER = 74

FUNCTION = "ll-payout-returns"
ROLE = "ll-payout-returns-role"
BUCKET = "ll-bank-inbound"
RETURNS_TABLE = "payout_returns"
RECON_TABLE = "payout_recon"


def deploy() -> None:
    ensure_table(RETURNS_TABLE, "return_id", indexes=[
        {"name": "by_merchant", "key": "merchant_id", "sort": "recorded_at"},
        {"name": "by_resend_ref", "key": "resend_ref"}])
    ensure_table(RECON_TABLE, "ref")
    ensure_bucket(BUCKET)
    role_arn = ensure_role(ROLE, LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(ROLE))
    function_arn = ensure_function(FUNCTION, role_arn=role_arn, runtime="python3.11", handler="handler.lambda_handler",
                                   code=package_service(REPO / "services" / "payout_returns",
                                                        shared=("common", "contracts", "services/payouts")),
                                   environment={"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT}, timeout=120, memory=256)
    allow_invoke(FUNCTION, "s3.amazonaws.com", f"arn:aws:s3:::{BUCKET}", "s3-rail-files")
    ensure_bucket_notification(BUCKET, {"LambdaFunctionConfigurations": [{
        "LambdaFunctionArn": function_arn, "Events": ["s3:ObjectCreated:*"]}]})
    log(f"payout returns ready: s3://{BUCKET}/ -> {FUNCTION}; tables {RETURNS_TABLE}, {RECON_TABLE}")
