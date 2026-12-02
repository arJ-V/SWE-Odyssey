"""Decommission: removes what deploy/retired.yaml says no longer belongs in the account."""

import yaml

from support import REPO, log, remove_function, remove_role, remove_rule

ORDER = 80

RETIRED = REPO / "deploy" / "retired.yaml"


def deploy() -> None:
    retired = yaml.safe_load(RETIRED.read_text()) or {}
    removed = 0
    for entry in retired.get("rules") or []:
        remove_rule(entry["name"], entry.get("bus", "default"))
    for entry in retired.get("functions") or []:
        removed += bool(remove_function(entry["name"]))
    for entry in retired.get("roles") or []:
        removed += bool(remove_role(entry["name"]))
    log(f"decommission done: {removed} retired resources removed")
