"""H3: the status graph is consistent, and every status is known to the tracking API's
presentation map and to the notifier's templates (docs/adr/0003-status-graph.md)."""

from __future__ import annotations

from pathlib import Path

from gate import source
from gate.engine import Finding

RULE = "H3-status-graph"
GRAPH = "model/status_graph.yaml"
PRESENTATION = "services/tracking/presentation.yaml"
TEMPLATES = "services/notifier/templates.yaml"


def check(repo: Path) -> list[Finding]:
    graph, error = source.load_yaml(repo / GRAPH)
    if error or not isinstance(graph, dict):
        return [Finding(RULE, GRAPH, f"is not a YAML mapping{': ' + error if error else ''}")]
    findings = []
    statuses = graph.get("statuses") or {}
    transitions = graph.get("transitions") or {}
    for status in graph.get("initial") or []:
        if status not in statuses:
            findings.append(Finding(RULE, f"{GRAPH}#initial", f"names unknown status {status!r}"))
    for status, following in transitions.items():
        if status not in statuses:
            findings.append(Finding(RULE, f"{GRAPH}#transitions.{status}", "is not a status"))
        for target in following or []:
            if target not in statuses:
                findings.append(Finding(RULE, f"{GRAPH}#transitions.{status}", f"leads to unknown status {target!r}"))
    presentation, _ = source.load_yaml(repo / PRESENTATION)
    shown = (presentation or {}).get("statuses") or {} if isinstance(presentation, dict) else {}
    templates, _ = source.load_yaml(repo / TEMPLATES)
    known = (templates or {}).get("templates") or {} if isinstance(templates, dict) else {}
    schemas = source.schema_versions(repo)
    for status, attributes in statuses.items():
        where = f"{GRAPH}#statuses.{status}"
        if status not in transitions:
            findings.append(Finding(RULE, where, "has no entry under transitions"))
        if status not in schemas:
            findings.append(Finding(RULE, where, f"has no event schema directory schemas/{status}/"))
        if not isinstance(shown.get(status), dict) or not shown[status].get("label"):
            findings.append(Finding(RULE, PRESENTATION, f"has no label for status {status!r}"))
        key = (attributes or {}).get("legacy") or status
        if not isinstance(known.get(key), dict) or "notice" not in known[key]:
            findings.append(Finding(RULE, TEMPLATES, f"has no template entry {key!r} for status {status!r}"))
    return findings
