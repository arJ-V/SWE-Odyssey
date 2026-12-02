"""The front door: REST API EdgeAPI (stage prod), one route per service, built from edge/routes.yaml."""

import yaml

import support

ORDER = 70
ROUTES = support.REPO / "edge" / "routes.yaml"


def variable(service: str) -> str:
    """The stage variable that names a service's function."""
    return service.replace("-", "_")


def plan(spec: dict) -> tuple[list[dict], dict[str, str]]:
    """The API's routes and the stage variables they need."""
    routes, variables = [], {}
    for route in spec["routes"]:
        if route["target"] == "live":
            name = variable(route["service"])
            variables[name] = f"{route['service']}:live"
            uri = support.lambda_uri("${stageVariables." + name + "}")
        else:
            uri = support.lambda_uri(route["service"])
        routes.append({"method": route["method"], "path": route["path"], "uri": uri})
    return routes, variables


def deploy() -> None:
    spec = yaml.safe_load(ROUTES.read_text())
    routes, variables = plan(spec)
    api_id = support.ensure_rest_api(spec["api"], routes)
    source = f"arn:aws:execute-api:{support.REGION}:{support.account_id()}:{api_id}/*/*"
    for route in spec["routes"]:
        if route["target"] == "live":
            support.allow_invoke(route["service"], "apigateway.amazonaws.com", source,
                                 f"edge-{spec['api']}-live", qualifier="live")
        else:
            support.allow_invoke(route["service"], "apigateway.amazonaws.com", source, f"edge-{spec['api']}")
    if support.stage_variables(api_id, spec["stage"]) is None:
        support.deploy_stage(api_id, spec["stage"], variables)
        support.log(f"deployed stage {spec['stage']} of {spec['api']}")
    else:
        support.set_stage_variables(api_id, spec["stage"], variables)
    support.log(f"{spec['api']}: {support.stage_url(api_id, spec['stage'], '/')}")
