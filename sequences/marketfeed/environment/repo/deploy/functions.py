"""Functions as described in infra/functions.yaml: packaging, roles, layer, create-or-update."""

from __future__ import annotations

import json
import re

import yaml

import layer
import support

FUNCTIONS_FILE = support.REPO / "infra" / "functions.yaml"


def registry() -> dict:
    return yaml.safe_load(FUNCTIONS_FILE.read_text())


def spec(name: str) -> dict:
    functions = registry()["functions"]
    if name not in functions:
        raise SystemExit(f"infra/functions.yaml has no function {name}")
    return functions[name]


def of_component(component: str) -> list[str]:
    return [name for name, entry in registry()["functions"].items() if entry.get("component") == component]


def ensure_role(role: str) -> str:
    """The function's role, with the policy in iam/<role>.json as its only inline policy."""
    document = json.loads((support.REPO / "iam" / f"{role}.json").read_text())
    return support.ensure_role(role, support.LAMBDA_TRUST, managed=[support.BASIC_EXECUTION], inline={"access": document})


def record_layer_version(name: str, version: int) -> None:
    """Write the layer version a function was configured with into infra/functions.yaml."""
    text = FUNCTIONS_FILE.read_text()
    pattern = re.compile(r"(^  %s:\n(?:    .*\n)*?    layer_version: )\d+" % re.escape(name), re.M)
    updated, count = pattern.subn(lambda match: f"{match.group(1)}{version}", text)
    if count != 1:
        raise SystemExit(f"infra/functions.yaml: cannot find layer_version of {name}")
    if updated != text:
        FUNCTIONS_FILE.write_text(updated)


def deploy(name: str, environment: dict[str, str] | None = None) -> str:
    """Create or update one function from its registry entry. Returns its ARN."""
    entry = spec(name)
    version = layer.publish()
    arn = support.ensure_function(
        name, role_arn=ensure_role(entry["role"]), runtime=registry()["runtime"], handler=entry["handler"],
        code=support.package_service(support.REPO / entry["source"]),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT, **(environment or {})},
        timeout=int(entry.get("timeout", 30)), memory=int(entry.get("memory", 256)),
        layers=[layer.version_arn(version)])
    record_layer_version(name, version)
    support.log(f"{name} runs {registry()['layer']}:{version}")
    return arn
