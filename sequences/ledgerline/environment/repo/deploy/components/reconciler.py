"""Reconciler: the ll-reconciler Lambda, run every five minutes."""

from support import (BASIC_EXECUTION, FUNCTION_ENDPOINT, LAMBDA_TRUST, REPO, ensure_function, ensure_role,
                     ensure_rule, log, package_service, role_policy)

ORDER = 70

FUNCTION = "ll-reconciler"
ROLE = "ll-reconciler-role"
SCHEDULE_RULE = "ll-reconciler-every-five-minutes"


def deploy() -> None:
    role_arn = ensure_role(ROLE, LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(ROLE))
    function_arn = ensure_function(
        FUNCTION,
        role_arn=role_arn,
        runtime="python3.11",
        handler="handler.lambda_handler",
        code=package_service(REPO / "services" / "reconciler"),
        environment={"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT},
        timeout=180,
        memory=256,
    )
    ensure_rule(SCHEDULE_RULE, schedule="rate(5 minutes)", targets=[{"Id": "reconciler", "Arn": function_arn}])
    log(f"reconciler ready: {FUNCTION} ({SCHEDULE_RULE})")
