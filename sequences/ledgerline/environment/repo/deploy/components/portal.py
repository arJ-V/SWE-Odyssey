"""Portal: the MerchantAPI REST API and the ll-portal Lambda behind it (docs/api.md, docs/api-portal.md).

ll-portal's handler is services/portal/portal_routes.py, which serves the lists and hands the first
three routes to handler.py.
"""

from support import (BASIC_EXECUTION, FUNCTION_ENDPOINT, LAMBDA_TRUST, REPO, ensure_function, ensure_rest_api,
                     ensure_role, log, package_service, role_policy)

ORDER = 55

API = "MerchantAPI"
FUNCTION = "ll-portal"
ROLE = "ll-portal-role"

ROUTES = [
    {"method": "GET", "path": "/accounts/{account_id}/balance", "function": FUNCTION},
    {"method": "GET", "path": "/accounts/{account_id}/transactions", "function": FUNCTION},
    {"method": "GET", "path": "/accounts/{account_id}/statements/{date}", "function": FUNCTION},
    {"method": "GET", "path": "/accounts", "function": FUNCTION},
    {"method": "GET", "path": "/accounts/{account_id}/payouts", "function": FUNCTION},
    {"method": "GET", "path": "/accounts/{account_id}/refunds", "function": FUNCTION},
    {"method": "GET", "path": "/accounts/{account_id}/disputes", "function": FUNCTION},
    {"method": "GET", "path": "/accounts/{account_id}/statements", "function": FUNCTION},
]


def deploy() -> None:
    role_arn = ensure_role(ROLE, LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(ROLE))
    ensure_function(FUNCTION, role_arn=role_arn, runtime="python3.11", handler="portal_routes.lambda_handler",
                    code=package_service(REPO / "services" / "portal"),
                    environment={"AWS_ENDPOINT_URL": FUNCTION_ENDPOINT}, timeout=30, memory=256)
    api_id = ensure_rest_api(API, ROUTES)
    log(f"portal ready: {API} ({api_id}) defines {len(ROUTES)} routes")
