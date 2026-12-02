"""The alert compiler: alerts/<name>.yaml -> CloudWatch alarms (docs/adr/0002-alert-rules.md).

For every rule and every active device in the registry (status = active; standby units have no
alarms) there is one alarm, fp-<rule>-<device_id>, on the rule's metric in namespace FleetPulse
with the rule's dimensions filled in from the device. The
compiler owns every alarm whose name starts with fp-: nothing else creates, changes or deletes
them. It converges: an alarm that already matches its rule is left alone, so compiling again does
not disturb alarm state.

Run it with `fleetctl deploy alerts`.
"""

from __future__ import annotations

from pathlib import Path

import yaml

ALARM_PREFIX = "fp-"
NAMESPACE = "FleetPulse"
STATISTICS = {"avg": "Average", "min": "Minimum", "max": "Maximum", "sum": "Sum", "count": "SampleCount"}
COMPARISONS = {"below": "LessThanThreshold", "above": "GreaterThanThreshold"}
# Where a dimension's value comes from in a device registry entry.
DIMENSION_SOURCES = {"DeviceId": "device_id", "Model": "model", "Site": "site"}
COMPARED = ("AlarmDescription", "Namespace", "MetricName", "Dimensions", "Statistic", "Period", "EvaluationPeriods",
            "Threshold", "ComparisonOperator", "TreatMissingData", "ActionsEnabled", "AlarmActions", "OKActions")


class RuleError(Exception):
    pass


def load_rules(repo: Path) -> list[dict]:
    """The rules in alerts/, checked against alerts/_schema.yaml, ordered by name."""
    directory = Path(repo) / "alerts"
    fields = yaml.safe_load((directory / "_schema.yaml").read_text())["fields"]
    rules = []
    for path in sorted(directory.glob("*.yaml")):
        if path.name.startswith("_"):
            continue
        rule = yaml.safe_load(path.read_text())
        if not isinstance(rule, dict):
            raise RuleError(f"{path.name}: not a mapping")
        unknown = sorted(set(rule) - set(fields))
        missing = sorted(name for name, spec in fields.items() if spec.get("required") and name not in rule)
        if unknown or missing:
            raise RuleError(f"{path.name}: unknown fields {unknown}, missing fields {missing}")
        if rule["name"] != path.stem:
            raise RuleError(f"{path.name}: name is {rule['name']!r}")
        rules.append(rule)
    return rules


def alarm_for(rule: dict, device: dict, topic_arn: str) -> dict:
    """The put_metric_alarm arguments of one rule for one device."""
    return {
        "AlarmName": f"{ALARM_PREFIX}{rule['name']}-{device['device_id']}",
        "AlarmDescription": rule.get("description", rule["name"]),
        "Namespace": NAMESPACE,
        "MetricName": rule["metric"],
        "Dimensions": [{"Name": name, "Value": device[DIMENSION_SOURCES[name]]} for name in rule["dimensions"]],
        "Statistic": STATISTICS[rule["aggregation"]],
        "Period": int(rule["period_sec"]),
        "EvaluationPeriods": int(rule["periods"]),
        "Threshold": float(rule["threshold"]),
        "ComparisonOperator": COMPARISONS[rule["comparison"]],
        "TreatMissingData": "notBreaching",
        "ActionsEnabled": True,
        "AlarmActions": [topic_arn],
        "OKActions": [topic_arn],
    }


def expected_alarms(repo: Path, devices: list[dict], topic_arn: str) -> dict[str, dict]:
    return {alarm["AlarmName"]: alarm
            for rule in load_rules(repo) for device in devices
            for alarm in [alarm_for(rule, device, topic_arn)]}


def existing_alarms(cloudwatch) -> dict[str, dict]:
    found = {}
    for page in cloudwatch.get_paginator("describe_alarms").paginate(AlarmNamePrefix=ALARM_PREFIX, AlarmTypes=["MetricAlarm"]):
        for alarm in page.get("MetricAlarms", []):
            found[alarm["AlarmName"]] = alarm
    return found


def _same(current: dict, wanted: dict) -> bool:
    def norm(value):
        return sorted(value, key=lambda d: d["Name"]) if isinstance(value, list) and value and isinstance(value[0], dict) else value
    return all(norm(current.get(name)) == norm(wanted[name]) for name in COMPARED)


def compile_alarms(repo: Path, topic_arn: str) -> dict:
    """Bring the account's alarms in line with the rules and the device registry."""
    import support

    cloudwatch = support.client("cloudwatch")
    items = []
    for page in support.client("dynamodb").get_paginator("scan").paginate(TableName="devices"):
        items += page.get("Items", [])
    devices = sorted(({name: next(iter(value.values())) for name, value in item.items()} for item in items),
                     key=lambda d: d["device_id"])
    devices = [device for device in devices if device.get("status") == "active"]
    wanted = expected_alarms(repo, devices, topic_arn)
    current = existing_alarms(cloudwatch)
    summary = {"rules": len(load_rules(repo)), "devices": len(devices), "created": 0, "updated": 0, "unchanged": 0}
    for name, alarm in sorted(wanted.items()):
        if name not in current:
            summary["created"] += 1
        elif _same(current[name], alarm):
            summary["unchanged"] += 1
            continue
        else:
            summary["updated"] += 1
        cloudwatch.put_metric_alarm(**alarm)
    return summary
