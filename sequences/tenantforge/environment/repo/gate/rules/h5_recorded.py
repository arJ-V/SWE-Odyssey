"""H5: a tenant's resources are reached through its record, not by guessing their names.

Only handlers (which create the resources and write the record) and the policy fixtures may turn a
tenant id into a resource name or look a resource up by name.
"""

from pathlib import Path

from gate import scan
from gate.engine import Finding

RULE = "H5-recorded"
NAME_BUILDERS = "queue|dlq|parameter_path|secret|role|api_key"
LOOKUPS = "get_queue_url"
ALLOWED = ("tenancy/names.py", "tenancy/policy.py", "tenancy/sqs_cooldown.py")


def check(repo: Path) -> list[Finding]:
    import re

    builder = re.compile(r"\bnames\.(" + NAME_BUILDERS + r")\(")
    findings = []
    for path in scan.python_files(repo):
        name = scan.rel(repo, path)
        if name.startswith("tenancy/handlers/") or name in ALLOWED:
            continue
        for number, line in scan.code_lines(path):
            for match in builder.finditer(line):
                findings.append(Finding(RULE, f"{name}:{number}",
                                        f"derives a tenant's {match.group(1)} name instead of reading its record"))
        for number, call in scan.calls(path, LOOKUPS):
            findings.append(Finding(RULE, f"{name}:{number}", f"looks a resource up by name with {call}()"))
    return findings
