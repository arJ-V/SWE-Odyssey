"""Content API: nd-content and the ContentAPI REST API (routes from api/routes.yaml, stage prod)."""

import yaml

import support
from common import config

ORDER = 60
ROLE = "nd-content-role"
ROUTES = support.REPO / "api" / "routes.yaml"


def deploy() -> None:
    role_arn = support.ensure_role(ROLE, support.LAMBDA_TRUST, managed=[support.BASIC_EXECUTION],
                                   inline={"nd-content": support.role_policy(ROLE)})
    support.ensure_function(
        config.CONTENT_FUNCTION, role_arn=role_arn, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "content"),
        environment=support.function_environment(), timeout=120, memory=256)

    spec = yaml.safe_load(ROUTES.read_text())
    release = int(spec["release"])
    api_id = support.ensure_rest_api(config.API_NAME, spec["routes"])
    variables = support.stage_variables(api_id, config.API_STAGE)
    serving = int(variables.get("release", 0)) if variables is not None else None
    if serving is None or serving < release:
        support.deploy_stage(api_id, config.API_STAGE, {"release": str(release)})
        support.log(f"{config.API_NAME}: stage {config.API_STAGE} now serves release {release}")
    else:
        support.log(f"{config.API_NAME}: stage {config.API_STAGE} stays on release {serving}")
