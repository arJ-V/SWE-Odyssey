"""Payouts: the ll-payouts Lambda, its scheduled runs and the payment-file bucket (docs/runbooks/payouts.md,
payouts-schedules.md)."""

import json

from support import (BASIC_EXECUTION, FUNCTION_ENDPOINT, LAMBDA_TRUST, REPO, ensure_bucket, ensure_function,
                     ensure_role, ensure_rule, log, package_service, role_policy)

ORDER = 76

FUNCTION = "ll-payouts"
ROLE = "ll-payouts-role"
BUCKET = "ll-payout-files"
SCHEDULE_RULE = "ll-payouts-weekly"
DAILY_RULE = "ll-payouts-daily"
# The days each rule starts a run must match RULE_DAYS in services/payouts/schedules.py.
SCHEDULES = {SCHEDULE_RULE: ("cron(0 6 ? * MON *)", "weekly"), DAILY_RULE: ("cron(0 6 ? * TUE-FRI *)", "daily")}


def deploy() -> None:
    ensure_bucket(BUCKET)
    role_arn = ensure_role(ROLE, LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(ROLE))
    function_arn = ensure_function(FUNCTION, role_arn=role_arn, runtime="python3.11", handler="handler.lambda_handler",
                                   code=package_service(REPO / "services" / "payouts"),
                                   environment={"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT}, timeout=120, memory=256)
    for rule, (expression, schedule) in SCHEDULES.items():
        ensure_rule(rule, schedule=expression, targets=[{"Id": "payouts", "Arn": function_arn,
                                                         "Input": json.dumps({"schedule": schedule})}])
    log(f"payouts ready: {FUNCTION} ({', '.join(SCHEDULES)}) -> s3://{BUCKET}")
