"""The delivery API: REST API DeliveryAPI (stage prod) and the function mv-deliver behind it."""

import support

ORDER = 72
API = "DeliveryAPI"
FUNCTION = "mv-deliver"
STAGE = "prod"

# The stage is published again only when REVISION changes (docs/adr/0008-api-publishing.md).
REVISION = 2
ROUTES = [
    {"method": "GET", "path": "/assets/{id}/renditions/{kind}", "function": FUNCTION},
]


def deploy():
    role = support.ensure_function_role("mv-deliver-role")
    support.ensure_function(
        FUNCTION, role_arn=role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "deliver"),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT}, timeout=15, memory=256)
    api_id = support.ensure_rest_api(API, ROUTES)
    support.publish_stage(api_id, REVISION, STAGE)
