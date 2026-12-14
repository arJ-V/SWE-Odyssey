"""Reading the repository for the component tests of the indexer and the edge: components loaded as
deploy.py loads them, a role's grants by resource, the DynamoDB calls a function's code makes, and
kind names in a module's strings."""

from __future__ import annotations

import importlib.util
import json
import re
import sys
from pathlib import Path

# The portal's tests read sources for kind names the same way (tests/portal/test_no_kind_names.py).
from tests.portal.test_no_kind_names import names_of_kinds, strings  # noqa: F401

REPO = Path(__file__).resolve().parents[2]
COMPONENTS = REPO / "deploy" / "components"


def load_component(name: str):
    deploy_dir = str(REPO / "deploy")
    if deploy_dir not in sys.path:
        sys.path.insert(0, deploy_dir)
    spec = importlib.util.spec_from_file_location(f"{name}_under_test", COMPONENTS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def grants(role: str) -> dict[str, set[str]]:
    """resource (its last ARN part after `:`) -> the actions allowed on it."""
    policy = json.loads((REPO / "iam" / f"{role}.json").read_text())
    found: dict[str, set[str]] = {}
    for statement in policy["Statement"]:
        assert statement["Effect"] == "Allow", statement
        resources = statement["Resource"] if isinstance(statement["Resource"], list) else [statement["Resource"]]
        for resource in resources:
            found.setdefault(resource.split(":", 5)[-1], set()).update(statement["Action"])
    return found


def action(call: str) -> str:
    return "dynamodb:" + "".join(part.title() for part in call.split("_"))


def dynamodb_calls(*paths: Path) -> set[str]:
    calls = set()
    for path in paths:
        calls |= set(re.findall(r"dynamodb\(\)\.([a-z_]+)\(", path.read_text()))
    return calls


def kind_names_in(path: Path) -> list[str]:
    kinds = names_of_kinds()
    found = []
    for line, literal in strings(path):
        for word in re.findall(r"[a-z_]+", literal):
            if word in kinds:
                found.append(f"{path.name}:{line} {literal}")
    return found
