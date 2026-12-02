"""H1: the generated states in workflow/claim_machine.asl.json are what the routing table gives.

The file is what people read and review; the deploy builds the same states from rules/. If the
two differ, the reviewed definition is not the deployed one.
"""

import json
from pathlib import Path

from gate.engine import Finding
from workflow import generator

RULE = "H1-machine-generated"


def check(repo: Path) -> list[Finding]:
    where = "workflow/claim_machine.asl.json"
    try:
        stale = generator.stale(repo)
        definition = json.loads(generator.machine_path(repo).read_text())
    except (generator.RoutingError, KeyError, OSError, ValueError) as exc:
        return [Finding(RULE, where, f"cannot be compared with the routing table: {exc}")]
    findings = [Finding(RULE, f"{where}#{name}", "generated state differs from what rules/ gives") for name in stale]
    states = definition.get("States", {})
    for name, state in states.items():
        targets = [state.get("Next"), state.get("Default")] + [c.get("Next") for c in state.get("Choices", [])]
        targets += [c.get("Next") for c in state.get("Catch", [])]
        for target in targets:
            if target is not None and target not in states:
                findings.append(Finding(RULE, f"{where}#{name}", f"leads to a state that does not exist: {target}"))
    return findings
