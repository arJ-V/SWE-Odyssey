"""The control API: REST API ControlAPI (stage prod), Lambda tf-control and one usage plan per tier."""

import json

import support

ORDER = 50

ROUTES = [
    {"method": "POST", "path": "/tenants", "function": "tf-control"},
    {"method": "GET", "path": "/tenants/{id}", "function": "tf-control"},
    {"method": "POST", "path": "/tenants/{id}/jobs", "function": "tf-control", "api_key": True},
]


def deploy():
    role = support.ensure_role("tf-control-role", support.LAMBDA_TRUST, managed=[support.BASIC_EXECUTION],
                               inline={"access": support.role_policy("tf-control-role")})
    support.ensure_function(
        "tf-control", role_arn=role, runtime="python3.11", handler="handler.lambda_handler",
        code=support.package_service(support.REPO / "services" / "control"),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT, "TF_ACCOUNT_ID": support.account_id()},
        timeout=30, memory=256)
    api_id = support.ensure_rest_api("ControlAPI", ROUTES)
    support.deploy_stage(api_id, "prod")
    tiers = json.loads((support.REPO / "tenancy" / "defaults" / "tiers.json").read_text())
    for settings in tiers.values():
        support.ensure_usage_plan(settings["usage_plan"], api_id, "prod", settings.get("throttle"))
    support.log(f"ControlAPI is at {support.stage_url(api_id, 'prod', '/')}")
