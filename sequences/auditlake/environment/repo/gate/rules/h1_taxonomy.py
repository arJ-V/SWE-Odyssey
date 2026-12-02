"""H1: every event type is declared in taxonomy/, and services emit only what is declared
(docs/adr/0001-event-taxonomy.md)."""

from pathlib import Path

import yaml

from common import miniyaml, taxonomy
from gate.calls import audit_calls
from gate.engine import Finding

RULE = "H1-taxonomy"
KEYS = {"type", "description", "tenant_scoped", "retention", "required", "optional", "personal", "linkable"}


def check(repo: Path) -> list[Finding]:
    findings, types = [], {}
    for path in sorted((repo / "taxonomy").glob("*")):
        where = path.relative_to(repo).as_posix()
        if path.suffix != ".yaml":
            findings.append(Finding(RULE, where, "is not a .yaml file"))
            continue
        try:
            spec = taxonomy.parse(path)
            raw = miniyaml.load(path)
        except ValueError as exc:
            findings.append(Finding(RULE, where, f"does not load: {exc}"))
            continue
        if raw != yaml.safe_load(path.read_text()):
            findings.append(Finding(RULE, where, "means something else to a YAML parser than to common/miniyaml.py"))
        unknown = sorted(set(raw) - KEYS)
        if unknown:
            findings.append(Finding(RULE, where, f"has unknown key(s) {', '.join(unknown)}"))
        for key in ("description", "tenant_scoped", "retention", "required", "personal"):
            if key not in raw:
                findings.append(Finding(RULE, where, f"has no `{key}`"))
        if set(spec.required) & set(spec.optional):
            findings.append(Finding(RULE, where, "lists a field as both required and optional"))
        types[spec.name] = spec
    for call in audit_calls(repo):
        where = f"{call.path}:{call.line}"
        if call.event_type is None:
            findings.append(Finding(RULE, where, f"audit.{call.function}() is called without a literal event type"))
            continue
        spec = types.get(call.event_type)
        if spec is None:
            findings.append(Finding(RULE, where, f"emits {call.event_type}, which has no file in taxonomy/"))
            continue
        if call.dynamic:
            findings.append(Finding(RULE, where, f"passes fields of {call.event_type} as **keywords, which cannot be checked"))
        for name in sorted(set(call.fields) - set(spec.fields)):
            findings.append(Finding(RULE, where, f"passes field {name}, which {call.event_type} does not declare"))
        for name in sorted(set(spec.required) - set(call.fields)):
            if not call.dynamic:
                findings.append(Finding(RULE, where, f"does not pass {name}, which {call.event_type} requires"))
    return findings
