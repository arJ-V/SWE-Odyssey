"""H1: per-tenant resources are created by handlers only.

A resource made anywhere else is one the manifest does not know about: nothing would report its
status and nothing would ever remove it.
"""

from pathlib import Path

from gate import scan
from gate.engine import Finding

RULE = "H1-handlers-only"
CREATORS = ("create_queue|create_event_source_mapping|put_parameter|create_secret|create_role|put_role_policy|"
            "create_api_key|create_usage_plan_key|create_key|create_alias")
# Platform plumbing that writes its own bookkeeping parameters, not tenant resources.
EXEMPT = ("tenancy/faults.py", "tenancy/sqs_cooldown.py", "tools/fault_drill.py")


def check(repo: Path) -> list[Finding]:
    findings = []
    for path in scan.python_files(repo):
        name = scan.rel(repo, path)
        if name.startswith("tenancy/handlers/") or name in EXEMPT:
            continue
        for number, call in scan.calls(path, CREATORS):
            findings.append(Finding(RULE, f"{name}:{number}", f"calls {call}() outside tenancy/handlers/"))
    return findings
