"""Legacy capture: the ll-capture-sync Lambda behind POST /capture-sync."""

from support import (BASIC_EXECUTION, FUNCTION_ENDPOINT, LAMBDA_TRUST, REPO, ensure_function, ensure_role, log,
                     package_service, role_policy)

ORDER = 45

FUNCTION = "ll-capture-sync"
ROLE = "ll-capture-sync-role"


def deploy() -> None:
    role_arn = ensure_role(ROLE, LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(ROLE))
    ensure_function(
        FUNCTION,
        role_arn=role_arn,
        runtime="python3.11",
        handler="handler.lambda_handler",
        code=package_service(REPO / "services" / "capture_sync"),
        environment={"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT},
        timeout=15,
        memory=256,
    )
    log(f"legacy capture ready: {FUNCTION}")
