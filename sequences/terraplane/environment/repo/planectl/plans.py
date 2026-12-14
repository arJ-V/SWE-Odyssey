"""Reading OpenTofu's plan JSON (`tofu show -json`): resource changes, the summary, replacements."""

from __future__ import annotations

QUIET = (["no-op"], ["read"])


def resource_changes(plan: dict) -> list[dict]:
    return list(plan.get("resource_changes") or [])


def changes(plan: dict) -> list[dict]:
    """Managed-resource changes other than no-op (data source reads are not changes)."""
    return [rc for rc in resource_changes(plan)
            if rc.get("mode", "managed") == "managed" and rc["change"]["actions"] not in QUIET]


def kind(actions: list[str]) -> str:
    if sorted(actions) == ["create", "delete"]:
        return "replace"
    if actions == ["create"]:
        return "add"
    if actions == ["update"]:
        return "change"
    if actions == ["delete"]:
        return "destroy"
    return actions[0] if actions else "no-op"


def counts(plan: dict) -> dict[str, int]:
    tally = {"add": 0, "change": 0, "destroy": 0, "replace": 0, "forget": 0}
    for rc in changes(plan):
        k = kind(rc["change"]["actions"])
        tally[k] = tally.get(k, 0) + 1
    return tally


def summary_line(stack_name: str, plan: dict | None) -> str:
    if plan is None:
        return f"summary {stack_name}: no plan"
    c = counts(plan)
    line = (f"summary {stack_name}: {c['add']} to add, {c['change']} to change, {c['destroy']} to destroy, "
            f"{c['replace']} to replace")
    return line + (f", {c['forget']} to forget" if c.get("forget") else "")


def actions_text(actions: list[str]) -> str:
    return ",".join(actions)


def forced_by(rc: dict) -> str:
    paths = rc["change"].get("replace_paths") or []
    return ", ".join(".".join(str(step) for step in path) for path in paths)


def describe(rc: dict) -> str:
    """`delete,create (replace_because_cannot_update; forced by: name)`."""
    reason = rc.get("action_reason") or ""
    forced = forced_by(rc)
    detail = "; ".join(x for x in (reason, f"forced by: {forced}" if forced else "") if x)
    return f"{actions_text(rc['change']['actions'])}" + (f" ({detail})" if detail else "")
