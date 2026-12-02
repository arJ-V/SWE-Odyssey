"""H2: alarms come from alert rules, and only from them.

Every alerts/<name>.yaml fits alerts/_schema.yaml, is named after its file, alarms on a metric
that is published to CloudWatch, and uses known dimensions. No code outside the alert compiler
creates, changes or deletes a CloudWatch alarm.
"""

from __future__ import annotations

import re
from pathlib import Path

import yaml

from gate import sources
from gate.engine import Finding

RULE = "H2-alert-rules"
SCHEMA = "alerts/_schema.yaml"
COMPILER = "deploy/alerts_compiler.py"
NAME = re.compile(r"^[a-z][a-z0-9]*(-[a-z0-9]+)*$")
DIMENSIONS = ("DeviceId", "Model", "Site")
ALARM_CALLS = re.compile(r"\b(put_metric_alarm|put_composite_alarm|delete_alarms|set_alarm_state)\b")
TYPES = {"string": str, "number": (int, float), "integer": int, "list": list}


def _fits(value, spec: dict) -> bool:
    if "one_of" in spec:
        return value in spec["one_of"]
    expected = TYPES.get(spec.get("type"))
    return expected is None or (isinstance(value, expected) and not isinstance(value, bool))


def check(repo: Path) -> list[Finding]:
    findings = []
    try:
        fields = yaml.safe_load((repo / SCHEMA).read_text())["fields"]
    except (OSError, yaml.YAMLError, KeyError, TypeError) as exc:
        return [Finding(RULE, SCHEMA, f"cannot be read: {exc}")]
    try:
        metrics = sources.registry(repo)["metrics"]
    except sources.Unreadable:
        metrics = {}

    for where, rule in sources.alert_rules(repo):
        if not isinstance(rule, dict):
            findings.append(Finding(RULE, where, "is not a readable rule"))
            continue
        for field in sorted(set(rule) - set(fields)):
            findings.append(Finding(RULE, where, f"has field {field}, which {SCHEMA} does not define"))
        for field, spec in fields.items():
            if field not in rule:
                if spec.get("required"):
                    findings.append(Finding(RULE, where, f"lacks required field {field}"))
            elif not _fits(rule[field], spec):
                findings.append(Finding(RULE, where, f"field {field} has value {rule[field]!r}, which {SCHEMA} does not allow"))
        stem = Path(where).stem
        if rule.get("name") != stem:
            findings.append(Finding(RULE, where, f"is named {rule.get('name')!r} but the file is {stem}.yaml"))
        if not NAME.match(stem):
            findings.append(Finding(RULE, where, "file name is not lower-case words joined by hyphens"))
        spec = metrics.get(rule.get("metric"))
        if isinstance(spec, dict) and spec.get("cloudwatch") is not True:
            findings.append(Finding(RULE, where, f"alarms on {rule.get('metric')}, which is not published to CloudWatch"))
        for dimension in rule.get("dimensions") or []:
            if dimension not in DIMENSIONS:
                findings.append(Finding(RULE, where, f"uses dimension {dimension!r}, which is not one of {list(DIMENSIONS)}"))
        if isinstance(rule.get("dimensions"), list) and not rule["dimensions"]:
            findings.append(Finding(RULE, where, "has no dimensions"))
        if isinstance(rule.get("periods"), int) and rule["periods"] < 1:
            findings.append(Finding(RULE, where, "periods is less than 1"))

    for path in sources.python_files(repo, "services", "common", "deploy", "tools", "bin/fleetctl"):
        relative = path.relative_to(repo).as_posix()
        if relative == COMPILER:
            continue
        for number, line in enumerate(path.read_text().splitlines(), start=1):
            match = ALARM_CALLS.search(line)
            if match:
                findings.append(Finding(RULE, f"{relative}:{number}", f"calls {match.group(1)} outside the alert compiler"))
    return findings
