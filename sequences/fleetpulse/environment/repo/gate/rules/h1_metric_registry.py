"""H1: contracts/metrics.yaml is the one list of metrics; every part of the pipeline agrees with it.

Checked against the registry: ingest's ranges, the aggregator's per-minute aggregations and
published metrics, the rollup's hourly aggregations, what the query API serves (live and
retired), the metric table in docs/api/query.md, and the metric and aggregation of every alert
rule. A metric that one of them handles and the registry does not list is a finding, and so is
a registered metric that one of them does not handle.
"""

from __future__ import annotations

import re
from pathlib import Path

from gate import sources
from gate.engine import Finding

RULE = "H1-metric-registry"
QUERY_DOC = "docs/api/query.md"
# An hourly aggregation is built from the minute aggregate of the same name; avg needs nothing
# beyond the sum and count every minute item carries.
ROW = re.compile(r"^\|\s*`(?P<metric>[a-z0-9_]+)`\s*\|(?P<unit>[^|]*)\|(?P<minute>[^|]*)\|(?P<hour>[^|]*)\|(?P<status>[^|]*)\|\s*$")


def _cells(text: str) -> tuple[str, ...]:
    return tuple(part.strip() for part in text.split(",") if part.strip() and part.strip() != "-")


def _registry_findings(data: dict) -> list[Finding]:
    findings = []

    def bad(entry: str, what: str) -> None:
        findings.append(Finding(RULE, f"{sources.REGISTRY}#{entry}", what))

    for name, spec in data["metrics"].items():
        if not isinstance(spec, dict):
            bad(name, "is not a mapping")
            continue
        value_range = spec.get("range")
        if not (isinstance(value_range, list) and len(value_range) == 2 and value_range[0] < value_range[1]):
            bad(name, "range is not [lowest, highest]")
        if not isinstance(spec.get("unit"), str):
            bad(name, "has no unit")
        if not isinstance(spec.get("cloudwatch"), bool):
            bad(name, "cloudwatch is not true or false")
        for field in ("minute", "hour"):
            listed = spec.get(field)
            if not isinstance(listed, list) or not listed:
                bad(name, f"{field} is not a list of aggregations")
                continue
            for aggregation in listed:
                if aggregation not in sources.AGGREGATIONS:
                    bad(name, f"{field} lists {aggregation!r}, which is not an aggregation")
        for aggregation in spec.get("hour") or []:
            if aggregation in ("min", "max", "last") and aggregation not in (spec.get("minute") or []):
                bad(name, f"hour lists {aggregation} but minute does not keep it")
        if name in data["retired"]:
            bad(name, "is listed under both metrics and retired")
    for name, spec in data["retired"].items():
        if not isinstance(spec, dict) or not isinstance(spec.get("hour"), list) or not isinstance(spec.get("unit"), str):
            bad(name, "retired entry lacks unit or hour")
    return findings


def _compare(where: str, noun: str, found: dict, wanted: dict, retired: set[str]) -> list[Finding]:
    findings = []
    for name in sorted(set(found) - set(wanted)):
        reason = "which is retired" if name in retired else "which contracts/metrics.yaml does not list"
        findings.append(Finding(RULE, where, f"handles {name}, {reason}"))
    for name in sorted(set(wanted) - set(found)):
        findings.append(Finding(RULE, where, f"does not handle registered metric {name}"))
    for name in sorted(set(wanted) & set(found)):
        if tuple(found[name]) != tuple(wanted[name]):
            findings.append(Finding(RULE, where, f"{noun} of {name} is {list(found[name])}, the registry says {list(wanted[name])}"))
    return findings


def check(repo: Path) -> list[Finding]:
    try:
        data = sources.registry(repo)
    except sources.Unreadable as exc:
        return [Finding(RULE, sources.REGISTRY, str(exc))]
    findings = _registry_findings(data)
    if findings:
        return findings
    metrics, retired = data["metrics"], data["retired"]
    retired_names = set(retired)
    minute = {name: tuple(spec["minute"]) for name, spec in metrics.items()}
    hour = {name: tuple(spec["hour"]) for name, spec in metrics.items()}
    ranges = {name: tuple(spec["range"]) for name, spec in metrics.items()}
    published = sorted(name for name, spec in metrics.items() if spec["cloudwatch"])

    def table(relative: str, name: str):
        try:
            return sources.literal(repo, relative, name)
        except sources.Unreadable as exc:
            findings.append(Finding(RULE, f"{relative}#{name}", str(exc)))
            return None

    found = table("services/ingest/metrics_table.py", "RANGES")
    if found is not None:
        findings.extend(_compare("services/ingest/metrics_table.py#RANGES", "the range", found, ranges, retired_names))
    found = table("services/aggregator/metrics_table.py", "MINUTE")
    if found is not None:
        findings.extend(_compare("services/aggregator/metrics_table.py#MINUTE", "the minute list", found, minute, retired_names))
    found = table("services/aggregator/metrics_table.py", "PUBLISHED")
    if found is not None and sorted(found) != published:
        findings.append(Finding(RULE, "services/aggregator/metrics_table.py#PUBLISHED",
                                f"publishes {sorted(found)}, the registry marks {published} for CloudWatch"))
    found = table("services/rollup/metrics_table.py", "HOUR")
    if found is not None:
        findings.extend(_compare("services/rollup/metrics_table.py#HOUR", "the hour list", found, hour, retired_names))
    found = table("services/query/metrics_table.py", "MINUTE")
    if found is not None:
        findings.extend(_compare("services/query/metrics_table.py#MINUTE", "the minute list", found, minute, retired_names))
    found = table("services/query/metrics_table.py", "HOUR")
    if found is not None:
        findings.extend(_compare("services/query/metrics_table.py#HOUR", "the hour list", found, hour, retired_names))
    found = table("services/query/metrics_table.py", "RETIRED")
    if found is not None:
        wanted = {name: tuple(spec["hour"]) for name, spec in retired.items()}
        for name in sorted(set(found) ^ set(wanted)):
            findings.append(Finding(RULE, "services/query/metrics_table.py#RETIRED",
                                    f"{name} is retired here or in the registry, not in both"))
        for name in sorted(set(found) & set(wanted)):
            if tuple(found[name]) != wanted[name]:
                findings.append(Finding(RULE, "services/query/metrics_table.py#RETIRED",
                                        f"the hour list of {name} is {list(found[name])}, the registry says {list(wanted[name])}"))

    findings.extend(_documentation(repo, metrics, retired))
    findings.extend(_alert_rules(repo, metrics, retired_names))
    return findings


def _documentation(repo: Path, metrics: dict, retired: dict) -> list[Finding]:
    findings = []
    try:
        lines = (repo / QUERY_DOC).read_text().splitlines()
    except OSError:
        return [Finding(RULE, QUERY_DOC, "is missing")]
    rows = {m.group("metric"): m for m in (ROW.match(line) for line in lines) if m}
    for name in sorted(set(rows) - set(metrics) - set(retired)):
        findings.append(Finding(RULE, QUERY_DOC, f"documents {name}, which contracts/metrics.yaml does not list"))
    for name, spec in sorted(metrics.items()):
        row = rows.get(name)
        if row is None:
            findings.append(Finding(RULE, QUERY_DOC, f"does not document registered metric {name}"))
        elif (_cells(row.group("minute")), _cells(row.group("hour")), row.group("status").strip()) != (
                tuple(spec["minute"]), tuple(spec["hour"]), "active"):
            findings.append(Finding(RULE, QUERY_DOC, f"the row of {name} differs from the registry"))
    for name, spec in sorted(retired.items()):
        row = rows.get(name)
        if row is None:
            findings.append(Finding(RULE, QUERY_DOC, f"does not document retired metric {name}"))
        elif (_cells(row.group("minute")), _cells(row.group("hour")), row.group("status").strip()) != (
                (), tuple(spec["hour"]), "retired"):
            findings.append(Finding(RULE, QUERY_DOC, f"the row of {name} differs from the registry"))
    return findings


def _alert_rules(repo: Path, metrics: dict, retired: set[str]) -> list[Finding]:
    findings = []
    for where, rule in sources.alert_rules(repo):
        if not isinstance(rule, dict):
            continue                                      # H2 reports unreadable rule files
        metric, aggregation = rule.get("metric"), rule.get("aggregation")
        if metric in retired:
            findings.append(Finding(RULE, where, f"alarms on {metric}, which is retired"))
        elif metric not in metrics:
            findings.append(Finding(RULE, where, f"alarms on {metric}, which contracts/metrics.yaml does not list"))
        elif aggregation != "count" and aggregation not in metrics[metric]["minute"]:
            findings.append(Finding(RULE, where, f"uses aggregation {aggregation}, which the registry does not keep for {metric}"))
    return findings
