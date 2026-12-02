"""H5: retention classes and tenants are declared in policy/, and every event type names a declared
class (docs/adr/0005-retention-classes.md)."""

import re
from pathlib import Path

import yaml

from common import miniyaml, taxonomy
from gate.engine import Finding

RULE = "H5-policy"
SHA256 = re.compile(r"^[0-9a-f]{64}$")


def _load(repo: Path, name: str, findings: list) -> dict:
    path = repo / "policy" / name
    try:
        data = miniyaml.load(path) or {}
    except (OSError, ValueError) as exc:
        findings.append(Finding(RULE, f"policy/{name}", f"does not load: {exc}"))
        return {}
    if data != yaml.safe_load(path.read_text()):
        findings.append(Finding(RULE, f"policy/{name}", "means something else to a YAML parser than to common/miniyaml.py"))
    return data if isinstance(data, dict) else {}


def check(repo: Path) -> list[Finding]:
    findings: list[Finding] = []
    classes = _load(repo, "retention.yaml", findings).get("classes") or {}
    for name, seconds in classes.items():
        if not isinstance(seconds, int) or isinstance(seconds, bool) or seconds <= 0:
            findings.append(Finding(RULE, f"policy/retention.yaml#{name}", "is not a positive number of seconds"))
    for path in sorted((repo / "taxonomy").glob("*.yaml")):
        try:
            spec = taxonomy.parse(path)
        except ValueError:
            continue    # H1 reports files that do not load
        if spec.retention not in classes:
            findings.append(Finding(RULE, path.relative_to(repo).as_posix(),
                                    f"names retention class {spec.retention!r}, which policy/retention.yaml does not define"))
    tenants = _load(repo, "tenants.yaml", findings).get("tenants") or {}
    for tenant, entry in tenants.items():
        entry = entry if isinstance(entry, dict) else {}
        if not entry.get("name"):
            findings.append(Finding(RULE, f"policy/tenants.yaml#{tenant}", "has no name"))
        if not SHA256.match(str(entry.get("admin_key_sha256", ""))):
            findings.append(Finding(RULE, f"policy/tenants.yaml#{tenant}", "admin_key_sha256 is not a SHA-256 in hex"))
    return findings
