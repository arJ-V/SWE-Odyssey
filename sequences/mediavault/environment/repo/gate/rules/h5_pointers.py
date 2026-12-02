"""H5: the rendition machine carries pointers, not payloads.

What flows between states is ids, object keys and a status per profile. In the definitions under
statemachines/, a Task either drops its result (ResultPath null) or keeps only `kind` and
`status` of it (ResultSelector), and a Pass state inside a Map produces only those two.
"""

from __future__ import annotations

import json
from pathlib import Path

from gate.engine import Finding

RULE = "H5-pointers"
ALLOWED = {"kind", "status"}


def _names(mapping) -> set[str]:
    return {str(key).removesuffix(".$") for key in (mapping or {})} if isinstance(mapping, dict) else {"?"}


def _walk(states: dict, where: str, in_map: bool, findings: list[Finding]) -> None:
    for name, state in (states or {}).items():
        here = f"{where}#{name}"
        kind = state.get("Type")
        if kind == "Task":
            drops = "ResultPath" in state and state["ResultPath"] is None
            selector = state.get("ResultSelector")
            if not drops and selector is None:
                findings.append(Finding(RULE, here, "keeps the whole task result"))
            elif not drops and not _names(selector) <= ALLOWED:
                findings.append(Finding(RULE, here, f"keeps {sorted(_names(selector) - ALLOWED)} of the task result"))
        elif kind == "Pass" and in_map:
            given = [state[name] for name in ("Parameters", "Result") if name in state]
            produced = set().union(*(_names(value) for value in given)) if given else {"?"}
            if not produced <= ALLOWED:
                findings.append(Finding(RULE, here, "passes on more than kind and status"))
        elif kind == "Map":
            inner = state.get("ItemProcessor") or state.get("Iterator") or {}
            _walk(inner.get("States"), here, True, findings)
        elif kind == "Parallel":
            for branch in state.get("Branches", []):
                _walk(branch.get("States"), here, in_map, findings)


def check(repo: Path) -> list[Finding]:
    findings: list[Finding] = []
    for path in sorted((repo / "statemachines").glob("*.json")):
        where = path.relative_to(repo).as_posix()
        try:
            definition = json.loads(path.read_text())
        except ValueError:
            findings.append(Finding(RULE, where, "is not valid JSON"))
            continue
        _walk(definition.get("States"), where, False, findings)
    return findings
