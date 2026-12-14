"""Finance reports: ll-finance-reports, its nightly run and the finance_periods table
(docs/runbooks/finance-reports.md, finance-period-close.md).

Deployed after `gl_export` (the reports compare the ledger with its journal and write beside it in
ll-finance-exports). The function packages services/settlement_compute beside its own directory:
the settlement report reads settlement's list of settled types from it, so a change to that list
reaches the report when this component is deployed again.
"""

from support import (BASIC_EXECUTION, FUNCTION_ENDPOINT, LAMBDA_TRUST, REPO, ensure_bucket, ensure_function,
                     ensure_role, ensure_rule, ensure_table, log, package_service, role_policy)

ORDER = 81

FUNCTION = "ll-finance-reports"
ROLE = "ll-finance-reports-role"
BUCKET = "ll-finance-exports"
PERIODS_TABLE = "finance_periods"
NIGHTLY_RULE = "ll-finance-reports-nightly"
# After settlement (00:15) and the GL export of yesterday (01:00).
NIGHTLY = "cron(30 2 * * ? *)"


def deploy() -> None:
    ensure_bucket(BUCKET)
    ensure_table(PERIODS_TABLE, "period")
    role_arn = ensure_role(ROLE, LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(ROLE))
    function_arn = ensure_function(FUNCTION, role_arn=role_arn, runtime="python3.11", handler="handler.lambda_handler",
                                   code=package_service(REPO / "services" / "finance_reports",
                                                        shared=("common", "contracts", "services/settlement_compute")),
                                   environment={"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT}, timeout=300, memory=512)
    ensure_rule(NIGHTLY_RULE, schedule=NIGHTLY, targets=[{"Id": "finance-reports-nightly", "Arn": function_arn}])
    log(f"finance reports ready: {FUNCTION} ({NIGHTLY_RULE}) -> s3://{BUCKET}/reports/; table {PERIODS_TABLE}")
