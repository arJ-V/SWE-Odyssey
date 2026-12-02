"""Shared resources: CloudFormation stack sy-base (event bus, release log queue, artifact bucket policy)."""

import yaml

import support

ORDER = 20
STACK = "sy-base"
TEMPLATE = support.REPO / "infra" / "sy-base.json"
PARAMETERS = support.REPO / "infra" / "sy-base.params.yaml"


def parameters() -> dict[str, str]:
    return {key: str(value) for key, value in (yaml.safe_load(PARAMETERS.read_text()) or {}).items()}


def deploy() -> None:
    stack = support.ensure_stack(STACK, TEMPLATE.read_text(), parameters())
    support.log(f"stack {STACK} is {stack['StackStatus']}")
