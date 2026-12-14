"""Share links: the table `shares`, the function mv-shares, the REST API ShareAPI (stage prod) that
partners use, and the owner's routes, which this component adds to the PortalAPI.

Deploys before portal_api (its routes are added there) and after delivery_api (download links are
the delivery function's). See docs/runbooks/shares.md.
"""

import support

ORDER = 75
API = "ShareAPI"
FUNCTION = "mv-shares"
STAGE = "prod"
TABLE = "shares"

# The stage is published again only when REVISION changes (docs/adr/0008-api-publishing.md).
REVISION = 1
ROUTES = [
    {"method": "GET", "path": "/s/{token}", "function": FUNCTION},
    {"method": "GET", "path": "/s/{token}/{kind}", "function": FUNCTION},
]

# Added to the PortalAPI by deploy/components/portal_api.py, which deploys after this component.
PORTAL_ROUTES = [
    {"method": "POST", "path": "/assets/{id}/shares", "function": FUNCTION},
    {"method": "GET", "path": "/assets/{id}/shares", "function": FUNCTION},
    {"method": "DELETE", "path": "/assets/{id}/shares/{share}", "function": FUNCTION},
]
PORTAL_REVISION = 1


def deploy():
    support.ensure_table(TABLE, "token_hash", ttl="expires_at",
                         indexes=[{"name": "by-asset", "key": "subject", "sort": "created_at", "sort_type": "N"}])
    # The function hands out links on the API's stage, so the API exists before the function does.
    api_id = support.rest_api_id(API) or support.client("apigateway").create_rest_api(name=API)["id"]
    role = support.ensure_function_role("mv-shares-role")
    support.ensure_function(
        FUNCTION, role_arn=role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "shares"),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT,
                     "SHARE_BASE_URL": support.stage_url(api_id, STAGE, "")},
        timeout=15, memory=256)
    support.ensure_rest_api(API, ROUTES)
    support.publish_stage(api_id, REVISION, STAGE)
