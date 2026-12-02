"""Payments API: the LedgerAPI REST API and the ll-intake Lambda behind it.

This component defines the API: its routes and their integrations. Publishing the definition to
the prod stage is the api_release component (docs/runbooks/api-release.md).
"""

from support import (BASIC_EXECUTION, FUNCTION_ENDPOINT, LAMBDA_TRUST, REPO, ensure_function, ensure_rest_api,
                     ensure_role, log, package_service, role_policy)

ORDER = 50

API = "LedgerAPI"
FUNCTION = "ll-intake"
ROLE = "ll-intake-role"

# Every route of LedgerAPI. Routes that are not listed here are removed from the API.
ROUTES = [
    {"method": "POST", "path": "/captures", "function": FUNCTION},
    {"method": "POST", "path": "/capture-sync", "function": "ll-capture-sync"},
]


def deploy() -> None:
    role_arn = ensure_role(ROLE, LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(ROLE))
    ensure_function(
        FUNCTION,
        role_arn=role_arn,
        runtime="python3.11",
        handler="handler.lambda_handler",
        code=package_service(REPO / "services" / "intake"),
        environment={"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT},
        timeout=15,
        memory=256,
    )
    api_id = ensure_rest_api(API, ROUTES)
    log(f"payments API ready: {API} ({api_id}) defines {len(ROUTES)} routes")
