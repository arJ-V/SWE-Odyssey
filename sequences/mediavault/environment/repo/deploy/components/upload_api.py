"""The upload API: REST API UploadAPI (stage prod) and the function mv-presign behind it."""

import support

ORDER = 70
API = "UploadAPI"
FUNCTION = "mv-presign"
STAGE = "prod"

# The stage is published again only when REVISION changes (docs/adr/0008-api-publishing.md).
REVISION = 3
ROUTES = [
    {"method": "POST", "path": "/assets", "function": FUNCTION},
    {"method": "GET", "path": "/assets", "function": FUNCTION},
    {"method": "GET", "path": "/assets/{id}", "function": FUNCTION},
    {"method": "POST", "path": "/assets/{id}/multipart", "function": FUNCTION},
    {"method": "POST", "path": "/assets/{id}/multipart/complete", "function": FUNCTION},
]


def deploy():
    role = support.ensure_function_role("mv-presign-role")
    support.ensure_function(
        FUNCTION, role_arn=role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "presign"),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT}, timeout=20, memory=256)
    api_id = support.ensure_rest_api(API, ROUTES)
    support.publish_stage(api_id, REVISION, STAGE)
