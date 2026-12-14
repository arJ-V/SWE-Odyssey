"""GL export: ll-gl-export, fed by ledger-bus, and its nightly export (docs/adr/0014-gl-mapping.md)."""

from support import (BASIC_EXECUTION, FUNCTION_ENDPOINT, LAMBDA_TRUST, REPO, ensure_bucket, ensure_function,
                     ensure_role, ensure_rule, log, package_service, role_policy)

ORDER = 77

FUNCTION = "ll-gl-export"
ROLE = "ll-gl-export-role"
BUCKET = "ll-finance-exports"
EVENTS_RULE = "ll-gl-export-events"
NIGHTLY_RULE = "ll-gl-export-nightly"
# The ledger events finance books. A new event that moves money must be added here and mapped.
DETAIL_TYPES = ["EntryPosted", "SettlementCompleted", "PayoutSent"]


def deploy() -> None:
    ensure_bucket(BUCKET)
    role_arn = ensure_role(ROLE, LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(ROLE))
    function_arn = ensure_function(FUNCTION, role_arn=role_arn, runtime="python3.11", handler="handler.lambda_handler",
                                   code=package_service(REPO / "services" / "gl_export"),
                                   environment={"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT}, timeout=120, memory=256)
    ensure_rule(EVENTS_RULE, bus="ledger-bus", pattern={"source": ["ledgerline"], "detail-type": DETAIL_TYPES},
                targets=[{"Id": "gl-export", "Arn": function_arn}])
    ensure_rule(NIGHTLY_RULE, schedule="cron(0 1 * * ? *)", targets=[{"Id": "gl-export-nightly", "Arn": function_arn}])
    log(f"gl export ready: {FUNCTION} on {', '.join(DETAIL_TYPES)} -> s3://{BUCKET}")
