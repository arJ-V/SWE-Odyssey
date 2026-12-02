"""Statements: the ll-statements bucket and Lambda, run every minute."""

from support import (BASIC_EXECUTION, FUNCTION_ENDPOINT, LAMBDA_TRUST, REPO, ensure_bucket, ensure_function,
                     ensure_role, ensure_rule, log, package_service, role_policy)

ORDER = 60

BUCKET = "ll-statements"
FUNCTION = "ll-statements"
ROLE = "ll-statements-role"
SCHEDULE_RULE = "ll-statements-every-minute"


def deploy() -> None:
    ensure_bucket(BUCKET)
    role_arn = ensure_role(ROLE, LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(ROLE))
    function_arn = ensure_function(
        FUNCTION,
        role_arn=role_arn,
        runtime="python3.11",
        handler="handler.lambda_handler",
        code=package_service(REPO / "services" / "statements"),
        environment={"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT},
        timeout=180,
        memory=256,
    )
    ensure_rule(SCHEDULE_RULE, schedule="rate(1 minute)", targets=[{"Id": "statements", "Arn": function_arn}])
    log(f"statements ready: {FUNCTION} -> s3://{BUCKET} ({SCHEDULE_RULE})")
