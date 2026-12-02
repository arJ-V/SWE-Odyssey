"""H1: the content model. Every article field is declared once in the schema and described once
in model/fields.yaml, and a field that renders names a template block that exists."""

from pathlib import Path

from gate import source
from gate.engine import Finding

RULE = "H1-content-model"

SCHEMA = "model/article.schema.json"
FIELDS = "model/fields.yaml"
BLOCKS = "services/renderer/templates/blocks"
PAGE = "services/renderer/templates/article.html"
INDEX_VALUES = ("yes", "no", "boost")
MAIL_VALUES = ("yes", "no")


def _text(value) -> str:
    # YAML reads a bare yes/no as a boolean.
    return {True: "yes", False: "no"}.get(value, value) if isinstance(value, bool) else str(value)


def check(repo: Path) -> list[Finding]:
    findings = []
    properties = set(source.load_json(repo / SCHEMA).get("properties", {}))
    registry = source.load_yaml(repo / FIELDS) or {}
    system = set(registry.get("system") or [])
    fields = registry.get("fields") or {}
    page = (repo / PAGE).read_text(encoding="utf-8") if (repo / PAGE).is_file() else ""

    for name in sorted(properties - system - set(fields)):
        findings.append(Finding(RULE, f"{SCHEMA}#{name}", f"field has no entry in {FIELDS}"))
    for name in sorted((system | set(fields)) - properties):
        findings.append(Finding(RULE, f"{FIELDS}#{name}", f"entry describes a field that {SCHEMA} does not define"))
    for name in sorted(system & set(fields)):
        findings.append(Finding(RULE, f"{FIELDS}#{name}", "field is listed both as system and as content"))

    for name, spec in sorted(fields.items()):
        spec = spec or {}
        where = f"{FIELDS}#{name}"
        for key in ("render", "index", "mail"):
            if key not in spec:
                findings.append(Finding(RULE, where, f"entry has no `{key}`"))
        if "index" in spec and _text(spec["index"]) not in INDEX_VALUES:
            findings.append(Finding(RULE, where, f"index is {_text(spec['index'])!r}"))
        if "mail" in spec and _text(spec["mail"]) not in MAIL_VALUES:
            findings.append(Finding(RULE, where, f"mail is {_text(spec['mail'])!r}"))
        block = _text(spec.get("render", "none"))
        if block != "none":
            if not (repo / BLOCKS / f"{block}.html").is_file():
                findings.append(Finding(RULE, where, f"render names block {block!r}, which is not in {BLOCKS}/"))
            elif f"{{{{> {block}}}}}" not in page:
                findings.append(Finding(RULE, where, f"block {block!r} is not placed in {PAGE}"))
    return findings
