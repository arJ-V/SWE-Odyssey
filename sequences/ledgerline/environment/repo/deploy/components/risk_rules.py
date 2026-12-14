"""Risk rules: ll-risk-rules, its hourly and daily schedules, and the risk_alerts and risk_scores
tables (docs/runbooks/risk-rules.md). After `risk_feed` and `processor`: the function packages
services/risk_feed (the contract check asks the feed's own signal_key()) and services/processor_files
(processor_ledger.py), so a change to either reaches it when this component is deployed again.
"""

import json

from support import (BASIC_EXECUTION, FUNCTION_ENDPOINT, LAMBDA_TRUST, REPO, ensure_function, ensure_role, ensure_rule,
                     ensure_table, log, package_service, role_policy)

ORDER = 83

FUNCTION = "ll-risk-rules"
ROLE = "ll-risk-rules-role"
ALERTS_TABLE = "risk_alerts"
SCORES_TABLE = "risk_scores"
HOURLY_RULE = "ll-risk-rules-hourly"
DAILY_RULE = "ll-risk-rules-daily"
# Five minutes into the hour: the feed has counted the last hour's captures.
HOURLY = "cron(5 * * * ? *)"
# After settlement (00:15), the GL export (01:00) and the finance reports (02:30).
DAILY = "cron(10 3 * * ? *)"


def deploy() -> None:
    ensure_table(ALERTS_TABLE, "alert_id", ttl="expires_at",
                 indexes=[{"name": "by_subject", "key": "subject", "sort": "window"}])
    ensure_table(SCORES_TABLE, "merchant_id", sort="day")
    role_arn = ensure_role(ROLE, LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(ROLE))
    function_arn = ensure_function(FUNCTION, role_arn=role_arn, runtime="python3.11", handler="handler.lambda_handler",
                                   code=package_service(REPO / "services" / "risk_rules",
                                                        shared=("common", "contracts", "services/risk_feed",
                                                                "services/processor_files")),
                                   environment={"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT}, timeout=300, memory=512)
    ensure_rule(HOURLY_RULE, schedule=HOURLY, targets=[{"Id": "risk-rules-hourly", "Arn": function_arn,
                                                        "Input": json.dumps({"evaluate": "scheduled"})}])
    ensure_rule(DAILY_RULE, schedule=DAILY, targets=[{"Id": "risk-rules-daily", "Arn": function_arn,
                                                      "Input": json.dumps({"scores": "scheduled"})}])
    log(f"risk rules ready: {FUNCTION} ({HOURLY_RULE}, {DAILY_RULE}); tables {ALERTS_TABLE}, {SCORES_TABLE}")
