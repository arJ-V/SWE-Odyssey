"""H2: only the functions named in model/claim_states.yaml hold write access to the claims table.

IAM is where "who may change a claim" is finally decided, so the role files have to agree with the
state model: a function that creates claims or makes a transition has the write it needs, and no
other role has one.
"""

import json
from pathlib import Path

import yaml

from gate.engine import Finding

RULE = "H2-claims-roles"
CLAIMS_ARN = "table/claims"
WRITE_ACTIONS = ("dynamodb:putitem", "dynamodb:updateitem", "dynamodb:deleteitem", "dynamodb:batchwriteitem",
                 "dynamodb:transactwriteitems", "dynamodb:partiqlinsert", "dynamodb:partiqlupdate",
                 "dynamodb:partiqldelete", "dynamodb:*", "*")


def writers(model: dict) -> set[str]:
    names = set(model.get("created_by") or [])
    for moves in (model.get("transitions") or {}).values():
        for actors in (moves or {}).values():
            names |= set(actors or [])
    return names


def _as_list(value):
    return value if isinstance(value, list) else [value]


def grants_claims_write(policy: dict) -> bool:
    for statement in _as_list(policy.get("Statement", [])):
        if statement.get("Effect") != "Allow":
            continue
        actions = [a.lower() for a in _as_list(statement.get("Action", []))]
        resources = _as_list(statement.get("Resource", []))
        on_claims = any(r == "*" or r.endswith(CLAIMS_ARN) or r.endswith(CLAIMS_ARN + "/*") or r.endswith("table/*")
                        for r in resources)
        if on_claims and any(a in WRITE_ACTIONS for a in actions):
            return True
    return False


def check(repo: Path) -> list[Finding]:
    model = yaml.safe_load((repo / "model" / "claim_states.yaml").read_text()) or {}
    allowed, findings, holders = writers(model), [], set()
    for path in sorted((repo / "iam").glob("*-role.json")):
        function = path.name[:-len("-role.json")]
        where = path.relative_to(repo).as_posix()
        try:
            policy = json.loads(path.read_text())
        except ValueError as exc:
            findings.append(Finding(RULE, where, f"is not valid JSON ({exc})"))
            continue
        if grants_claims_write(policy):
            holders.add(function)
            if function not in allowed:
                findings.append(Finding(RULE, where, f"grants writes to the claims table, but {function} "
                                                     "makes no move in model/claim_states.yaml"))
    for function in sorted(allowed - holders):
        findings.append(Finding(RULE, f"iam/{function}-role.json", f"{function} makes moves in model/claim_states.yaml "
                                                                   "but its role has no write access to the claims table"))
    return findings
