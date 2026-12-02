"""H2: model/claim_states.yaml is a usable state graph, and the code only asks for moves it has.

Every state named anywhere in the model is reachable from the initial state, terminal states have
no way out except the ones the model gives them on purpose, and every `transition(..., "<state>")`
in the functions names a state of the model.
"""

import re
from pathlib import Path

import yaml

from gate.engine import Finding

RULE = "H2-state-model"
TRANSITION_CALL = re.compile(r"""transition\(\s*[^,()]+,\s*["']([a-z_]+)["']""")


def check(repo: Path) -> list[Finding]:
    where = "model/claim_states.yaml"
    model = yaml.safe_load((repo / where).read_text()) or {}
    transitions = model.get("transitions") or {}
    initial = model.get("initial")
    findings = []
    states = set(transitions) | {t for moves in transitions.values() for t in (moves or {})} | set(model.get("terminal") or [])
    if initial not in states:
        return [Finding(RULE, where, f"initial state {initial!r} has no transitions")]
    reached, frontier = {initial}, [initial]
    while frontier:
        for target in (transitions.get(frontier.pop()) or {}):
            if target not in reached:
                reached.add(target)
                frontier.append(target)
    for state in sorted(states - reached):
        findings.append(Finding(RULE, f"{where}#{state}", "state cannot be reached from the initial state"))
    for state in sorted(states - set(model.get("terminal") or [])):
        if not transitions.get(state):
            findings.append(Finding(RULE, f"{where}#{state}", "state has no way out and is not listed as terminal"))
    for source, moves in transitions.items():
        for target, actors in (moves or {}).items():
            if not actors:
                findings.append(Finding(RULE, f"{where}#{source}->{target}", "no function is named for this move"))
    for path in sorted((repo / "services").rglob("*.py")):
        for number, line in enumerate(path.read_text().splitlines(), 1):
            for target in TRANSITION_CALL.findall(line):
                if target not in states:
                    findings.append(Finding(RULE, f"{path.relative_to(repo).as_posix()}:{number}",
                                            f"asks for a move to {target!r}, which is not a state of the model"))
    return findings
