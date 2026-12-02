"""Generate the gateway description and the function's route table from api/openapi.yaml.

    api/generated/gateway.json        what deploy/apigw.py makes the REST API look like:
                                      models, request validation, routes and their integrations
    services/catalog/operations.py    the function's route table and request schemas

Both files are committed. `feedctl build-api` rewrites them and releases the API;
`feedctl verify` fails when they are not what this module produces from the contract.
"""

from __future__ import annotations

import hashlib
import json
from pathlib import Path

import yaml

CONTRACT = "api/openapi.yaml"
GATEWAY = "api/generated/gateway.json"
OPERATIONS = "services/catalog/operations.py"
METHODS = ("get", "put", "post", "delete", "patch")


class ContractError(ValueError):
    pass


def _resolve(spec: dict, schema: dict) -> tuple[str | None, dict]:
    """(model name, schema) for a schema that is inline or a '#/components/schemas/X' reference."""
    if "$ref" in schema:
        name = schema["$ref"].rsplit("/", 1)[-1]
        try:
            return name, spec["components"]["schemas"][name]
        except KeyError:
            raise ContractError(f"{schema['$ref']} is not defined") from None
    return None, schema


def _clean(schema):
    """The schema without documentation-only keys, as the gateway and the function check it."""
    if isinstance(schema, dict):
        return {key: _clean(value) for key, value in schema.items() if key not in ("description", "example")}
    if isinstance(schema, list):
        return [_clean(value) for value in schema]
    return schema


def build(spec: dict) -> dict:
    """The gateway description (a JSON-serialisable dict) for a parsed contract."""
    api = spec.get("x-mf-api") or {}
    for key in ("name", "stage", "function"):
        if key not in api:
            raise ContractError(f"x-mf-api.{key} is missing")
    models: dict[str, dict] = {}
    routes: list[dict] = []
    for path, item in sorted((spec.get("paths") or {}).items()):
        for method in METHODS:
            operation = item.get(method)
            if operation is None:
                continue
            where = f"{method.upper()} {path}"
            if "operationId" not in operation:
                raise ContractError(f"{where} has no operationId")
            route = {"method": method.upper(), "path": path, "operation": operation["operationId"],
                     "handler": None, "request_model": None, "required_parameters": []}
            for parameter in operation.get("parameters", []):
                if parameter.get("required") and parameter.get("in") in ("query", "header"):
                    kind = "querystring" if parameter["in"] == "query" else "header"
                    route["required_parameters"].append(f"method.request.{kind}.{parameter['name']}")
            route["required_parameters"].sort()
            if "x-mf-gone" in operation:
                route["integration"] = {"type": "mock", "status": 410,
                                        "body": {"error": "gone", "message": operation["x-mf-gone"].get("message", "")}}
            else:
                if "x-mf-handler" not in operation:
                    raise ContractError(f"{where} has neither x-mf-handler nor x-mf-gone")
                route["handler"] = operation["x-mf-handler"]
                route["integration"] = {"type": "lambda", "function": api["function"]}
                body = (((operation.get("requestBody") or {}).get("content") or {}).get("application/json") or {}).get("schema")
                if body is not None:
                    name, schema = _resolve(spec, body)
                    name = name or f"{operation['operationId'][0].upper()}{operation['operationId'][1:]}Request"
                    models[name] = _clean(schema)
                    route["request_model"] = name
            routes.append(route)
    return {"api": api["name"], "stage": api["stage"], "contract_version": str(spec["info"]["version"]),
            "models": models, "routes": routes}


def _literal(value, indent: int = 0) -> str:
    """A Python literal with one key or element per line, the same on every Python version."""
    pad, inner = "    " * indent, "    " * (indent + 1)
    if isinstance(value, dict):
        if not value:
            return "{}"
        lines = [f"{inner}{key!r}: {_literal(item, indent + 1)}," for key, item in value.items()]
        return "{\n" + "\n".join(lines) + f"\n{pad}}}"
    if isinstance(value, list):
        if all(not isinstance(item, (dict, list)) for item in value):
            return "[" + ", ".join(repr(item) for item in value) + "]"
        lines = [f"{inner}{_literal(item, indent + 1)}," for item in value]
        return "[\n" + "\n".join(lines) + f"\n{pad}]"
    return repr(value)


def operations_module(gateway: dict) -> str:
    routes = {(route["method"], route["path"]): {"operation": route["operation"], "handler": route["handler"],
                                                  "request_model": route["request_model"]}
              for route in gateway["routes"] if route["integration"]["type"] == "lambda"}
    return (
        '"""Route table and request schemas of mf-catalog.\n\n'
        f'Generated by `feedctl build-api` from {CONTRACT} (contract {gateway["contract_version"]}). Do not edit.\n"""\n\n'
        f"ROUTES = {_literal(routes)}\n\n"
        f"SCHEMAS = {_literal(dict(sorted(gateway['models'].items())))}\n"
    )


def render(repo: Path) -> dict[str, str]:
    """{repository-relative path: content} of every generated file, from the contract in `repo`."""
    spec = yaml.safe_load((Path(repo) / CONTRACT).read_text())
    gateway = build(spec)
    return {GATEWAY: json.dumps(gateway, indent=2, sort_keys=True) + "\n", OPERATIONS: operations_module(gateway)}


def stale(repo: Path) -> list[str]:
    """The generated files that differ from what the contract produces."""
    repo = Path(repo)
    return [path for path, content in render(repo).items()
            if not (repo / path).is_file() or (repo / path).read_text() != content]


def write(repo: Path) -> list[str]:
    """Rewrite the generated files. Returns the ones that changed."""
    repo = Path(repo)
    changed = stale(repo)
    for path, content in render(repo).items():
        (repo / path).parent.mkdir(parents=True, exist_ok=True)
        (repo / path).write_text(content)
    return changed


def digest(repo: Path) -> str:
    return hashlib.sha256((Path(repo) / CONTRACT).read_bytes()).hexdigest()
