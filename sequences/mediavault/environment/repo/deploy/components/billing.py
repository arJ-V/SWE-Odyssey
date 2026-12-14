"""Usage and billing: the bucket mv-reports and the function mv-billing, which makes the nightly usage
report and the billing files.

The deploy creates; it never runs a report. The run is started once a day by the operations
scheduler, outside this repository, with `{"action": "nightly"}`. See docs/adr/0020-billing.md and
docs/runbooks/billing.md.
"""

import support

ORDER = 78
FUNCTION = "mv-billing"
BUCKET = "mv-reports"
CONTENT_KEY = "alias/mv-content"
# A run reads every tenant's records; a library of a few hundred thousand assets takes minutes.
TIMEOUT_SEC = 600


def deploy():
    support.ensure_bucket(BUCKET, versioned=True, kms_key=CONTENT_KEY)
    role = support.ensure_function_role("mv-billing-role")
    support.ensure_function(
        FUNCTION, role_arn=role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "billing"),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT}, timeout=TIMEOUT_SEC, memory=512)
