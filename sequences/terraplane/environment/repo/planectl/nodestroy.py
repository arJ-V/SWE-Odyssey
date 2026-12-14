"""H3: in a protected environment a plan may not delete or replace anything without a waiver.

A waiver lives in waivers/<env>/<service>.yaml and covers exactly the addresses and the action list
it names (docs/adr/0003-protected-environments.md, docs/runbooks/waivers.md). A `removed` block that
forgets a resource is not a destroy: the object stays where it is.
"""

from __future__ import annotations

from pathlib import Path

from planectl import plans, stacks as stacks_mod

RULE = "H3-no-destroy"


def waiver_file(repo: Path, stack) -> Path:
    return repo / "waivers" / stack.env / f"{stack.service}.yaml"


def waivers(repo: Path, stack) -> list[dict]:
    path = waiver_file(repo, stack)
    if not path.is_file():
        return []
    doc = stacks_mod.load_yaml(path) or {}
    return [w for w in doc.get("waivers") or [] if isinstance(w, dict)]


def matching(waiver_list: list[dict], address: str, actions: list[str]) -> dict | None:
    for waiver in waiver_list:
        if address in (waiver.get("addresses") or []) and list(waiver.get("actions") or []) == list(actions):
            return waiver
    return None


def check(repo: Path, stack, plan: dict) -> list[tuple[str, str, str]]:
    """(level, address, text) for every delete, replace or forget in the plan of a protected stack."""
    found = []
    waiver_list = waivers(repo, stack)
    for rc in plans.resource_changes(plan):
        actions = rc["change"]["actions"]
        if actions == ["forget"]:
            found.append(("NOTE", rc["address"], "forget (leaves the state; the object is kept)"))
        elif "delete" in actions:
            waiver = matching(waiver_list, rc["address"], actions)
            if waiver:
                found.append(("WAIVED", rc["address"], f"{plans.actions_text(actions)} ({waiver.get('id')})"))
            else:
                found.append(("FAIL", rc["address"], plans.describe(rc)))
    return found
