"""H5: release records are written in one place, and every published event has a contract."""

import json
import re
from pathlib import Path

from gate.engine import Finding

RULE = "H5-records-and-events"
RECORDS_HOME = "pipeline/records.py"
PUBLISH = re.compile(r"""events\.publish\(\s*[^,]+,\s*["']([A-Za-z0-9]+)["']""")
PUBLISH_VERSION = re.compile(r"""events\.publish\(\s*[^,]+,\s*["']([A-Za-z0-9]+)["'][^)]*?version\s*=\s*(\d+)""", re.S)
SKIP = ("gate/", "docs/")


def check(repo: Path) -> list[Finding]:
    findings = []
    contracts: dict[str, set[int]] = {}
    directory = repo / "contracts" / "events"
    for path in sorted(directory.glob("*.json")):
        where = f"contracts/events/{path.name}"
        match = re.fullmatch(r"([A-Za-z0-9]+)\.v(\d+)\.json", path.name)
        if not match:
            findings.append(Finding(RULE, where, "is not named <DetailType>.v<N>.json"))
            continue
        try:
            contract = json.loads(path.read_text())
        except ValueError:
            findings.append(Finding(RULE, where, "is not valid JSON"))
            continue
        name, version = match.group(1), int(match.group(2))
        contracts.setdefault(name, set()).add(version)
        if contract.get("detail_type") != name or contract.get("version") != version:
            findings.append(Finding(RULE, where, "declares a detail_type or version that differs from its file name"))
        properties = contract.get("properties") or {}
        for field in contract.get("required") or []:
            if field not in properties:
                findings.append(Finding(RULE, where, f"requires field {field} without describing it"))
        if (properties.get("schema_version") or {}).get("enum") != [version]:
            findings.append(Finding(RULE, where, "does not pin schema_version to its own version"))
    for name, versions in contracts.items():
        if sorted(versions) != list(range(1, max(versions) + 1)):
            findings.append(Finding(RULE, f"contracts/events/{name}.v*.json", f"versions {sorted(versions)} are not 1..N"))
    for path in sorted(repo.rglob("*.py")):
        relative = path.relative_to(repo).as_posix()
        if relative.startswith(SKIP) or "__pycache__" in relative:
            continue
        text = path.read_text()
        if relative != RECORDS_HOME and re.search(r"\breleases_table\b", text):
            findings.append(Finding(RULE, relative, "uses the releases table outside pipeline/records.py"))
        for name in sorted(set(PUBLISH.findall(text))):
            if name not in contracts:
                findings.append(Finding(RULE, relative, f"publishes {name}, which has no contract in contracts/events/"))
        for name, version in sorted(set(PUBLISH_VERSION.findall(text))):
            if name in contracts and int(version) not in contracts[name]:
                findings.append(Finding(RULE, relative, f"publishes {name} v{version}, which has no contract in contracts/events/"))
    return findings
