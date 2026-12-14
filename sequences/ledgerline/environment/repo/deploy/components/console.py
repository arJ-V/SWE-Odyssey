"""Console: the AdminAPI REST API and the ll-console Lambda behind it (docs/runbooks/console.md).

This component defines the API; publishing it to the prod stage is the api_release component.
"""

from support import (BASIC_EXECUTION, FUNCTION_ENDPOINT, LAMBDA_TRUST, REPO, ensure_function, ensure_rest_api,
                     ensure_role, log, package_service, role_policy)

ORDER = 52

API = "AdminAPI"
FUNCTION = "ll-console"
ROLE = "ll-console-role"

ROUTES = [
    {"method": "GET", "path": "/merchants", "function": FUNCTION},
    {"method": "POST", "path": "/merchants", "function": FUNCTION},
    {"method": "GET", "path": "/merchants/{merchant_id}", "function": FUNCTION},
    {"method": "GET", "path": "/terms/{merchant_id}", "function": FUNCTION},
    {"method": "PUT", "path": "/terms/{merchant_id}", "function": FUNCTION},
    {"method": "PUT", "path": "/terms/{merchant_id}/clauses", "function": FUNCTION},
    {"method": "GET", "path": "/holds", "function": FUNCTION},
    {"method": "POST", "path": "/holds", "function": FUNCTION},
    {"method": "GET", "path": "/holds/{hold_id}", "function": FUNCTION},
    {"method": "PUT", "path": "/holds/{hold_id}", "function": FUNCTION},
    {"method": "POST", "path": "/holds/{hold_id}/lift", "function": FUNCTION},
    {"method": "GET", "path": "/audit", "function": FUNCTION},
]


def deploy() -> None:
    role_arn = ensure_role(ROLE, LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(ROLE))
    ensure_function(FUNCTION, role_arn=role_arn, runtime="python3.11", handler="handler.lambda_handler",
                    code=package_service(REPO / "services" / "console"),
                    environment={"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT}, timeout=30, memory=256)
    api_id = ensure_rest_api(API, ROUTES)
    log(f"console ready: {API} ({api_id}) defines {len(ROUTES)} routes")
