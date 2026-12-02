"""H1: every entity has a documented key grammar, and the documentation says what the code does."""

from __future__ import annotations

from pathlib import Path

from gate import source
from gate.engine import Finding

RULE = "H1-key-grammar"
KINDS = ("source", "derived", "record")


def check(repo: Path) -> list[Finding]:
    findings = []
    classes, documented = source.entities(repo), source.documented_keys(repo)
    if not classes:
        return [Finding(RULE, "model/entities.py", "defines no entity classes")]
    for name, entity in classes.items():
        where = f"model/entities.py:{entity['line']}"
        if entity["kind"] not in KINDS:
            findings.append(Finding(RULE, where, f"entity {name} has KIND {entity['kind']!r}, not one of {', '.join(KINDS)}"))
        if not entity["entity"]:
            findings.append(Finding(RULE, where, f"entity {name} has no ENTITY name"))
        if name not in documented:
            findings.append(Finding(RULE, where, f"entity {name} has no key grammar in docs/keys.md"))
            continue
        row = documented[name]
        doc_where = f"docs/keys.md:{row['line']}"
        if row["kind"] != (entity["kind"] or ""):
            findings.append(Finding(RULE, doc_where, f"{name} is documented as {row['kind'] or 'nothing'} but its KIND is {entity['kind']}"))
        wanted = {attribute: source.grammar(template) for attribute, template in entity["keys"].items()}
        if row["keys"] != wanted:
            findings.append(Finding(RULE, doc_where, f"{name} is documented with keys {row['keys']} but the class builds {wanted}"))
    for name, row in documented.items():
        if name not in classes:
            findings.append(Finding(RULE, f"docs/keys.md:{row['line']}", f"documents entity {name}, which model/entities.py does not define"))
    return findings
