"""IAM: every service has its role policy in iam/, and no policy grants a whole service or
every resource."""

from pathlib import Path

from gate import source
from gate.engine import Finding

RULE = "IAM-scope"


def _list(value) -> list:
    return value if isinstance(value, list) else [value]


def check(repo: Path) -> list[Finding]:
    findings = []
    for service in sorted(p.name for p in (repo / "services").iterdir() if p.is_dir() and (p / "handler.py").is_file()):
        if not (repo / "iam" / f"nd-{service}-role.json").is_file():
            findings.append(Finding(RULE, f"services/{service}", f"has no role policy iam/nd-{service}-role.json"))
    for path in sorted((repo / "iam").glob("*.json")):
        relative = source.rel(repo, path)
        try:
            document = source.load_json(path)
        except ValueError:
            findings.append(Finding(RULE, relative, "is not valid JSON"))
            continue
        for statement in _list(document.get("Statement", [])):
            sid = statement.get("Sid", "?")
            if statement.get("Effect") != "Allow":
                continue
            for action in _list(statement.get("Action", [])):
                if action == "*" or action.endswith(":*"):
                    findings.append(Finding(RULE, f"{relative}#{sid}", f"grants {action!r}"))
            for resource in _list(statement.get("Resource", [])):
                if resource == "*":
                    findings.append(Finding(RULE, f"{relative}#{sid}", "applies to every resource"))
    return findings
