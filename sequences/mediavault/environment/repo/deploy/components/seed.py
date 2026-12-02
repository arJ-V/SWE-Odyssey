"""Seed data: the function mv-seed, run once to load the seed library into a new environment."""

import support

ORDER = 40
FUNCTION = "mv-seed"


def deploy():
    role = support.ensure_function_role("mv-seed-role")
    support.ensure_function(
        FUNCTION, role_arn=role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "seed"),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT}, timeout=180, memory=512)
    support.log(f"seed: {support.invoke(FUNCTION)}")
