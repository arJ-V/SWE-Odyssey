"""H2: every event type has a schema per envelope version, and consumers accept the current and
the previous version (docs/adr/0002-event-envelope.md)."""

from __future__ import annotations

from pathlib import Path

from gate import source
from gate.engine import Finding

RULE = "H2-envelope"


def check(repo: Path) -> list[Finding]:
    findings = []
    versions = source.schema_versions(repo)
    current = max((max(found) for found in versions.values() if found), default=0)
    if not current:
        return [Finding(RULE, "schemas/", "has no schemas")]
    for kind, found in versions.items():
        missing = [n for n in range(1, current + 1) if n not in found]
        if missing:
            findings.append(Finding(RULE, f"schemas/{kind}/", f"has no schema for envelope version(s) {missing} (current version is {current})"))
        for number in found:
            where = f"schemas/{kind}/v{number}.json"
            schema, error = source.load_json(repo / where)
            if error:
                findings.append(Finding(RULE, where, f"is not valid JSON: {error}"))
                continue
            properties = schema.get("properties") or {}
            if (properties.get("v") or {}).get("const") != number:
                findings.append(Finding(RULE, where, f"does not pin v to {number}"))
            if (properties.get("type") or {}).get("const") != kind:
                findings.append(Finding(RULE, where, f"does not pin type to {kind!r}"))
    required = {current, current - 1} - {0}
    for directory in sorted(p for p in (repo / "services").iterdir() if p.is_dir()):
        where = f"services/{directory.name}/service.yaml"
        if not (repo / where).is_file():
            findings.append(Finding(RULE, where, "is missing"))
            continue
        service, error = source.load_yaml(repo / where)
        if error or not isinstance(service, dict):
            findings.append(Finding(RULE, where, f"is not a YAML mapping{': ' + error if error else ''}"))
            continue
        consumes = service.get("consumes") or []
        if not consumes:
            continue
        accepts = service.get("accepts") or []
        lacking = sorted(required - set(accepts if isinstance(accepts, list) else []))
        if lacking:
            findings.append(Finding(RULE, where, f"accepts {accepts} lacks envelope version(s) {lacking} (current version is {current})"))
        for entry in consumes:
            for kind in (entry or {}).get("types") or []:
                if kind not in versions:
                    findings.append(Finding(RULE, where, f"consumes type {kind!r}, which has no schema directory"))
    return findings
