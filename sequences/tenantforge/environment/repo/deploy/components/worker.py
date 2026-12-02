"""The worker: Lambda tf-worker, which runs jobs from every tenant queue mapped to it."""

import support

ORDER = 30


def deploy():
    role = support.ensure_role("tf-worker-role", support.LAMBDA_TRUST, managed=[support.BASIC_EXECUTION],
                               inline={"access": support.role_policy("tf-worker-role")})
    support.ensure_function(
        "tf-worker", role_arn=role, runtime="python3.11", handler="handler.lambda_handler",
        code=support.package_service(support.REPO / "services" / "worker"),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT, "TF_ACCOUNT_ID": support.account_id()},
        timeout=15, memory=256)
