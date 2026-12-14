"""Ops: applies the release steps in deploy/ops/ that this environment has not applied (docs/adr/0013-release-steps.md).

A release step is deploy/ops/NNNN_<name>.py with a function apply(log) that returns a short
summary. Steps run in number order, after every other component, each at most once per
environment; the release ledger `ops_applied` records the step, its digest and when it ran.
A step whose number is at or below the highest step already applied is refused: numbers are
never reused, and a step that did not run where it should have is a new step.
"""

import hashlib
import importlib.util
import sys
import time

from support import REPO, client, log

ORDER = 98

OPS_DIR = REPO / "deploy" / "ops"
TABLE = "ops_applied"


def _applied() -> dict:
    ddb = client("dynamodb")
    out, start = {}, None
    while True:
        arguments = {"TableName": TABLE, "ConsistentRead": True}
        if start:
            arguments["ExclusiveStartKey"] = start
        page = ddb.scan(**arguments)
        for item in page.get("Items", []):
            out[item["step"]["S"]] = item
        start = page.get("LastEvaluatedKey")
        if not start:
            return out


def _steps() -> list[tuple[str, str, object]]:
    if str(REPO) not in sys.path:
        sys.path.insert(0, str(REPO))
    from common.ops import STEP_FILE
    found = []
    for path in sorted(OPS_DIR.glob("*.py")) if OPS_DIR.is_dir() else []:
        match = STEP_FILE.match(path.name)
        if match:
            found.append((match.group(1), match.group(2), path))
        elif not path.name.startswith("_"):
            raise RuntimeError(f"deploy/ops/{path.name}: a release step is named NNNN_<name>.py")
    return found


def deploy() -> None:
    applied = _applied()
    highest = max(applied) if applied else "0000"
    ran = 0
    for number, name, path in _steps():
        if number in applied:
            if applied[number].get("name", {}).get("S") != name:
                raise RuntimeError(f"release step {number}_{name}: number {number} was already used by "
                                   f"{number}_{applied[number]['name']['S']} (ADR-0013)")
            continue
        if number <= highest:
            raise RuntimeError(f"release step {number}_{name}: its number is at or below the highest applied step "
                               f"({highest}); step numbers are never reused (ADR-0013)")
        spec = importlib.util.spec_from_file_location(f"release_step_{number}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        started = time.monotonic()
        log(f"release step {number}_{name}: applying")
        summary = module.apply(log)
        digest = hashlib.sha256(path.read_bytes()).hexdigest()[:16]
        client("dynamodb").put_item(TableName=TABLE, Item={
            "step": {"S": number}, "name": {"S": name}, "digest": {"S": digest},
            "applied_at": {"S": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())}, "applied_by": {"S": "deploy"},
            "summary": {"S": str(summary)[:2000]}})
        log(f"release step {number}_{name}: applied in {time.monotonic() - started:.1f}s: {summary}")
        highest, ran = number, ran + 1
    log(f"ops ready: {len(applied) + ran} release steps applied in this environment, {ran} now")
