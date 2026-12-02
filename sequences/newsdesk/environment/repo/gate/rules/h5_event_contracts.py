"""H5: content events. Every event the code names has a contract in contracts/events/, every
contract is well formed, and subscriptions only filter on events and attributes that exist."""

import re
from pathlib import Path

from gate import source
from gate.engine import Finding

RULE = "H5-event-contracts"

CONTRACTS = "contracts/events"
ATTRIBUTES = f"{CONTRACTS}/attributes.yaml"
SUBSCRIPTIONS = f"{CONTRACTS}/subscriptions.yaml"
EVENT_NAME = re.compile(r"^Article[A-Z][A-Za-z]+$")
ENVELOPE = ("event", "article_id", "revision", "section")


def check(repo: Path) -> list[Finding]:
    findings = []
    contracts = {}
    for path in sorted((repo / CONTRACTS).glob("*.schema.json")):
        relative = source.rel(repo, path)
        name = path.name.removesuffix(".schema.json")
        try:
            schema = source.load_json(path)
        except ValueError:
            findings.append(Finding(RULE, relative, "is not valid JSON"))
            continue
        contracts[name] = schema
        properties = schema.get("properties", {})
        if properties.get("event", {}).get("const") != name:
            findings.append(Finding(RULE, relative, f"`event` is not fixed to {name!r}"))
        if schema.get("additionalProperties") is not False:
            findings.append(Finding(RULE, relative, "does not close the event with additionalProperties: false"))
        for field in ENVELOPE:
            if field not in schema.get("required", []):
                findings.append(Finding(RULE, relative, f"does not require {field!r}"))

    for path in source.python_files(repo, "services", "common", "tools"):
        tree = source.tree(path)
        if tree is None:
            continue
        for value, line in source.string_constants(tree):
            if EVENT_NAME.match(value) and value not in contracts:
                findings.append(Finding(RULE, f"{source.rel(repo, path)}:{line}", f"names event {value!r}, which has no contract in {CONTRACTS}/"))

    attributes = set((source.load_yaml(repo / ATTRIBUTES) or {}).get("attributes") or {})
    subscriptions = (source.load_yaml(repo / SUBSCRIPTIONS) or {}).get("subscriptions") or {}
    for queue, subscription in sorted(subscriptions.items()):
        where = f"{SUBSCRIPTIONS}#{queue}"
        policy = (subscription or {}).get("filter") or {}
        for attribute in sorted(set(policy) - attributes):
            findings.append(Finding(RULE, where, f"filters on {attribute!r}, which is not a message attribute in {ATTRIBUTES}"))
        for event in policy.get("event", []):
            if event not in contracts:
                findings.append(Finding(RULE, where, f"filters on event {event!r}, which has no contract"))
        if "event" not in policy:
            findings.append(Finding(RULE, where, "has no filter on `event`"))
    return findings
