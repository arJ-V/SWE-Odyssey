"""Media analysis: the table `analysis`, the function mv-analyze, and the tenant's two routes, which this
component adds to the PortalAPI.

The deploy creates; it never analyses anything. Assets are analysed when their owner asks (the portal
route) or an operator does, one asset at a time. See docs/runbooks/analysis.md.
"""

import support

ORDER = 75
FUNCTION = "mv-analyze"
TABLE = "analysis"
# An analysis reads at most about a megabyte of an original and measures it in Python.
TIMEOUT_SEC = 30
MEMORY_MB = 512

# Added to the PortalAPI by deploy/components/portal_api.py, which deploys after this component.
PORTAL_ROUTES = [
    {"method": "POST", "path": "/assets/{id}/analysis", "function": FUNCTION},
    {"method": "GET", "path": "/assets/{id}/analysis", "function": FUNCTION},
]
PORTAL_REVISION = 1


def deploy():
    support.ensure_table(TABLE, "tenant_id", sort="asset_id")
    role = support.ensure_function_role("mv-analyze-role")
    support.ensure_function(
        FUNCTION, role_arn=role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "analyze"),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT}, timeout=TIMEOUT_SEC, memory=MEMORY_MB)
