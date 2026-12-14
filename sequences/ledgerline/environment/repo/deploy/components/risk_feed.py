"""Risk feed: ll-risk-feed, fed by captures on ledger-bus (docs/adr/0016-risk-feed.md)."""

from support import (BASIC_EXECUTION, FUNCTION_ENDPOINT, LAMBDA_TRUST, REPO, ensure_function, ensure_role, ensure_rule,
                     log, package_service, role_policy)

ORDER = 78

FUNCTION = "ll-risk-feed"
ROLE = "ll-risk-feed-role"
RULE = "ll-risk-feed-captures"


def deploy() -> None:
    role_arn = ensure_role(ROLE, LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(ROLE))
    function_arn = ensure_function(FUNCTION, role_arn=role_arn, runtime="python3.11", handler="handler.lambda_handler",
                                   code=package_service(REPO / "services" / "risk_feed"),
                                   environment={"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT}, timeout=30, memory=256)
    ensure_rule(RULE, bus="ledger-bus", pattern={"source": ["ledgerline"], "detail-type": ["EntryPosted"]},
                targets=[{"Id": "risk-feed", "Arn": function_arn}])
    log(f"risk feed ready: {FUNCTION} ({RULE})")
