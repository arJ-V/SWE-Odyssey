"""The tenant console: REST API AdminAPI (stage prod), the function mv-admin, the audit table and
the branding bucket the console stores watermark images in.

The console registers tenant keys and never creates them (docs/adr/0010-tenant-keys.md); nothing
here touches KMS. See docs/runbooks/console.md and docs/adr/0015-console-audit.md.
"""

import support

ORDER = 74
API = "AdminAPI"
FUNCTION = "mv-admin"
STAGE = "prod"
AUDIT_TABLE = "audit"
BRANDING_BUCKET = "mv-branding"

# The stage is published again only when REVISION changes (docs/adr/0008-api-publishing.md).
REVISION = 1
ROUTES = [
    {"method": "GET", "path": "/plans", "function": FUNCTION},
    {"method": "GET", "path": "/tenants", "function": FUNCTION},
    {"method": "POST", "path": "/tenants", "function": FUNCTION},
    {"method": "GET", "path": "/tenants/{id}", "function": FUNCTION},
    {"method": "PUT", "path": "/tenants/{id}/name", "function": FUNCTION},
    {"method": "PUT", "path": "/tenants/{id}/plan", "function": FUNCTION},
    {"method": "PUT", "path": "/tenants/{id}/quota", "function": FUNCTION},
    {"method": "GET", "path": "/tenants/{id}/contract", "function": FUNCTION},
    {"method": "PUT", "path": "/tenants/{id}/contract/signed", "function": FUNCTION},
    {"method": "PUT", "path": "/tenants/{id}/contract/clauses/{name}", "function": FUNCTION},
    {"method": "DELETE", "path": "/tenants/{id}/contract/clauses/{name}", "function": FUNCTION},
    {"method": "GET", "path": "/keys", "function": FUNCTION},
    {"method": "GET", "path": "/tenants/{id}/key", "function": FUNCTION},
    {"method": "PUT", "path": "/tenants/{id}/key", "function": FUNCTION},
    {"method": "GET", "path": "/tenants/{id}/watermark", "function": FUNCTION},
    {"method": "PUT", "path": "/tenants/{id}/watermark", "function": FUNCTION},
    {"method": "DELETE", "path": "/tenants/{id}/watermark", "function": FUNCTION},
    {"method": "GET", "path": "/tenants/{id}/watermark/images", "function": FUNCTION},
    {"method": "POST", "path": "/tenants/{id}/watermark/images", "function": FUNCTION},
    {"method": "GET", "path": "/tenants/{id}/history", "function": FUNCTION},
    {"method": "GET", "path": "/audit", "function": FUNCTION},
]


def deploy():
    support.ensure_table(AUDIT_TABLE, "subject", sort="entry",
                         indexes=[{"name": "by-operator", "key": "operator", "sort": "entry"}])
    support.ensure_bucket(BRANDING_BUCKET, versioned=True)
    role = support.ensure_function_role("mv-admin-role")
    support.ensure_function(
        FUNCTION, role_arn=role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "admin"),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT}, timeout=30, memory=256)
    api_id = support.ensure_rest_api(API, ROUTES)
    support.publish_stage(api_id, REVISION, STAGE)
