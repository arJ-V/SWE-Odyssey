"""Operator actions: the function mv-ops, which `mvctl` invokes."""

import support

ORDER = 80
FUNCTION = "mv-ops"


def deploy():
    role = support.ensure_function_role("mv-ops-role")
    support.ensure_function(
        FUNCTION, role_arn=role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "ops"),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT}, timeout=120, memory=256)
