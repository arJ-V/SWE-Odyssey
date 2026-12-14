# Platform-owned: part of featctl, maintained by the platform team (.github/CODEOWNERS, ADR 0001).
# Feature work does not change this file; changes go through a platform release.
"""H2-registry (ADR 0001, docs/registry.md): a feature is one file registry/features/<name>.yaml with
entity, view, owner, description and versions; each version has the fields below; a batch version
has its SQL at features/<name>/v<k>.sql and its `lag`; a streaming version has `stream` (inputs,
aggregation) and one handler module, featurely/stream/handlers/<name>_v<k>.py, that imports only
featurely.stream.api."""

from __future__ import annotations

import ast
import re
from pathlib import Path

import gate_rules_common as common
from gate.engine import Finding

RULE = "H2-registry"
FEATURE_FIELDS = ("entity", "view", "owner", "description", "versions")
VERSION_FIELDS = ("status", "dtype", "mode", "window", "online", "ttl", "missing_value_policy")
OPTIONAL = {"fill_value", "sql", "stream", "lag", "description", "notes"}
STATUSES = ("draft", "published", "deprecated")
MODES = ("batch", "streaming")
WINDOW = re.compile(r"^([1-9][0-9]*d|all)$")
TTL = re.compile(r"^([1-9][0-9]*[smhd]|none)$")
LAG = re.compile(r"^[0-9]+[smhd]$")
NAME = re.compile(r"^[a-z][a-z0-9_]*$")
API = "featurely.stream.api"


def _handler_imports(path: Path) -> list[str]:
    """Modules a handler imports other than the handler API."""
    try:
        tree = ast.parse(path.read_text(encoding="utf-8"))
    except SyntaxError as exc:
        return [f"(does not parse: {exc.msg})"]
    others = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            others += [a.name for a in node.names if a.name != API]
        elif isinstance(node, ast.ImportFrom):
            module = node.module or ""
            if module == "__future__" or module == API:
                continue
            if module == "featurely.stream" and all(a.name == "api" for a in node.names):
                continue
            others.append(module or "." * node.level)
    return others


def check(repo: Path) -> list[Finding]:
    findings = []
    specs, problems = common.registry(repo)
    findings += [Finding(RULE, where, what) for where, what in problems]
    views = (common.registry_file(repo, "views.yaml") or {}).get("views") or {}
    entities = (common.registry_file(repo, "entities.yaml") or {}).get("entities") or {}
    seen_features = set()
    for ref, spec in specs.items():
        where = spec.where
        if spec.name not in seen_features:
            seen_features.add(spec.name)
            if not NAME.match(spec.name):
                findings.append(Finding(RULE, spec.path, f"feature name {spec.name!r} is not lower_snake_case"))
            for field in FEATURE_FIELDS:
                if field not in spec.feature:
                    findings.append(Finding(RULE, spec.path, f"missing field {field}"))
            entity, view = spec.feature.get("entity"), spec.feature.get("view")
            if entity is not None and entity not in entities:
                findings.append(Finding(RULE, spec.path, f"entity {entity} is not in registry/entities.yaml"))
            if view is not None and view not in views:
                findings.append(Finding(RULE, spec.path, f"view {view} is not in registry/views.yaml"))
            elif view is not None and (views.get(view) or {}).get("entity") != entity:
                findings.append(Finding(RULE, spec.path, f"view {view} holds {(views.get(view) or {}).get('entity')} "
                                                         f"entities, not {entity}"))
        for field in VERSION_FIELDS:
            if field not in spec.spec:
                findings.append(Finding(RULE, where, f"missing field {field}"))
        for field in sorted(set(spec.spec) - set(VERSION_FIELDS) - OPTIONAL):
            findings.append(Finding(RULE, where, f"unknown field {field}"))
        status, mode = spec.spec.get("status"), spec.spec.get("mode")
        if "status" in spec.spec and status not in STATUSES:
            findings.append(Finding(RULE, where, f"status {status!r} is not one of {', '.join(STATUSES)}"))
        if "mode" in spec.spec and mode not in MODES:
            findings.append(Finding(RULE, where, f"mode {mode!r} is not one of {', '.join(MODES)}"))
        if "window" in spec.spec and not WINDOW.match(str(spec.spec["window"])):
            findings.append(Finding(RULE, where, f"window {spec.spec['window']!r} is not <days>d or all"))
        if "ttl" in spec.spec and not TTL.match(str(spec.spec["ttl"])):
            findings.append(Finding(RULE, where, f"ttl {spec.spec['ttl']!r} is not a duration (48h) or none"))
        if "lag" in spec.spec and not LAG.match(str(spec.spec["lag"])):
            findings.append(Finding(RULE, where, f"lag {spec.spec['lag']!r} is not a duration (30m)"))
        if "online" in spec.spec and not isinstance(spec.spec["online"], bool):
            findings.append(Finding(RULE, where, "online is not true or false"))
        sql = spec.spec.get("sql")
        expected_sql = f"features/{spec.name}/v{spec.version}.sql"
        if mode == "batch" and not sql:
            findings.append(Finding(RULE, where, "missing field sql (a batch version needs its SQL)"))
        if mode == "batch" and "lag" not in spec.spec:
            findings.append(Finding(RULE, where, "missing field lag (a batch version needs its lag)"))
        if sql:
            if sql != expected_sql:
                findings.append(Finding(RULE, where, f"sql is {sql}, not {expected_sql}"))
            elif not (repo / sql).is_file():
                findings.append(Finding(RULE, where, f"sql {sql} does not exist"))
        if mode == "streaming":
            stream = spec.spec.get("stream")
            if not isinstance(stream, dict):
                findings.append(Finding(RULE, where, "missing field stream (inputs, aggregation)"))
            else:
                inputs = stream.get("inputs")
                if not isinstance(inputs, list) or not inputs or not all(isinstance(i, str) and NAME.match(i)
                                                                         for i in inputs):
                    findings.append(Finding(RULE, where, "stream.inputs is not a list of input names"))
                if not isinstance(stream.get("aggregation"), str):
                    findings.append(Finding(RULE, where, "missing field stream.aggregation"))
            handler = repo / spec.handler_path
            if not handler.is_file():
                findings.append(Finding(RULE, where, f"no handler module {spec.handler_path}"))
            else:
                for module in _handler_imports(handler):
                    findings.append(Finding(RULE, spec.handler_path, f"imports {module}; a handler imports only {API}"))
        elif "stream" in spec.spec:
            findings.append(Finding(RULE, where, "stream is only for streaming versions"))
    return findings
