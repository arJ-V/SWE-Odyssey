"""Rendering: the function mv-render and the state machine RenditionMachine."""

import json

import support

ORDER = 50
FUNCTION = "mv-render"
MACHINE = "RenditionMachine"
MAX_CONCURRENT_RENDERS = 2


def definition(function_arn: str) -> dict:
    text = (support.REPO / "statemachines" / "rendition.asl.json").read_text()
    return json.loads(text.replace("${RenderFunctionArn}", function_arn))


def deploy():
    role = support.ensure_function_role("mv-render-role")
    function_arn = support.ensure_function(
        FUNCTION, role_arn=role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "render"),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT}, timeout=120, memory=256)
    support.ensure_reserved_concurrency(FUNCTION, MAX_CONCURRENT_RENDERS)
    machine_role = support.ensure_role("mv-render-machine-role", support.service_trust("states.amazonaws.com"),
                                       inline={"access": support.policy_document("mv-render-machine-role")})
    support.ensure_state_machine(MACHINE, definition(function_arn), machine_role)
