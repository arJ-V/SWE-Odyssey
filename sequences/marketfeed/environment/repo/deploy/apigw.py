"""The public REST API, made to match api/generated/gateway.json exactly.

Models, request validators, resources, methods and integrations all come from the generated
description; anything on the API that the description does not name is removed. A stage serves
the deployment it points at, so the sync ends by creating a new deployment for the stage.
"""

from __future__ import annotations

import json

import support

GENERATED = support.REPO / "api" / "generated" / "gateway.json"
VALIDATOR = "body-and-parameters"
KEEP_MODELS = ("Empty", "Error")


def description() -> dict:
    return json.loads(GENERATED.read_text())


def _sync_models(apigw, api_id: str, models: dict) -> None:
    existing = {m["name"]: m for m in apigw.get_models(restApiId=api_id, limit=500).get("items", [])}
    for name, schema in models.items():
        text = json.dumps(schema, sort_keys=True)
        if name not in existing:
            apigw.create_model(restApiId=api_id, name=name, contentType="application/json", schema=text)
        elif existing[name].get("schema") != text:
            apigw.update_model(restApiId=api_id, modelName=name,
                               patchOperations=[{"op": "replace", "path": "/schema", "value": text}])
    for name in set(existing) - set(models) - set(KEEP_MODELS):
        apigw.delete_model(restApiId=api_id, modelName=name)


def _validator(apigw, api_id: str) -> str:
    for item in apigw.get_request_validators(restApiId=api_id, limit=500).get("items", []):
        if item["name"] == VALIDATOR:
            return item["id"]
    return apigw.create_request_validator(restApiId=api_id, name=VALIDATOR, validateRequestBody=True,
                                          validateRequestParameters=True)["id"]


def sync() -> str:
    """Bring the API in line with the generated description and release it. Returns the API id."""
    wanted = description()
    apigw = support.client("apigateway")
    api_id = support.rest_api_id(wanted["api"])
    if api_id is None:
        api_id = apigw.create_rest_api(name=wanted["api"])["id"]
        support.log(f"created REST API {wanted['api']}")
    _sync_models(apigw, api_id, wanted["models"])
    validator = _validator(apigw, api_id)

    def resources() -> dict[str, dict]:
        items = []
        for page in apigw.get_paginator("get_resources").paginate(restApiId=api_id, embed=["methods"]):
            items += page.get("items", [])
        return {item["path"]: item for item in items}

    existing = resources()
    paths: dict[str, set[str]] = {}
    for route in wanted["routes"]:
        paths.setdefault(route["path"], set()).add(route["method"])
    for path in sorted(paths):
        current = ""
        for part in [p for p in path.split("/") if p]:
            parent = existing[current or "/"]["id"]
            current = f"{current}/{part}"
            if current not in existing:
                existing[current] = apigw.create_resource(restApiId=api_id, parentId=parent, pathPart=part)
    for route in wanted["routes"]:
        resource_id, method = existing[route["path"]]["id"], route["method"]
        if method in (existing[route["path"]].get("resourceMethods") or {}):
            apigw.delete_method(restApiId=api_id, resourceId=resource_id, httpMethod=method)
        args: dict = {"requestParameters": {name: True for name in route.get("required_parameters", [])}}
        if route.get("request_model"):
            args["requestModels"] = {"application/json": route["request_model"]}
        if route.get("request_model") or route.get("required_parameters"):
            args["requestValidatorId"] = validator
        apigw.put_method(restApiId=api_id, resourceId=resource_id, httpMethod=method, authorizationType="NONE", **args)
        integration = route["integration"]
        if integration["type"] == "lambda":
            function_arn = f"arn:aws:lambda:{support.REGION}:{support.account_id()}:function:{integration['function']}"
            apigw.put_integration(
                restApiId=api_id, resourceId=resource_id, httpMethod=method, type="AWS_PROXY", integrationHttpMethod="POST",
                uri=f"arn:aws:apigateway:{support.REGION}:lambda:path/2015-03-31/functions/{function_arn}/invocations")
            support.allow_invoke(integration["function"], "apigateway.amazonaws.com",
                                 f"arn:aws:execute-api:{support.REGION}:{support.account_id()}:{api_id}/*/*",
                                 f"api-{wanted['api']}")
        else:
            status = str(integration["status"])
            apigw.put_integration(restApiId=api_id, resourceId=resource_id, httpMethod=method, type="MOCK",
                                  requestTemplates={"application/json": json.dumps({"statusCode": int(status)})})
            apigw.put_method_response(restApiId=api_id, resourceId=resource_id, httpMethod=method, statusCode=status)
            apigw.put_integration_response(
                restApiId=api_id, resourceId=resource_id, httpMethod=method, statusCode=status,
                responseTemplates={"application/json": json.dumps(integration.get("body", {}))})
    current_resources = resources()
    for path, item in current_resources.items():
        for method in sorted(set(item.get("resourceMethods") or {}) - paths.get(path, set())):
            apigw.delete_method(restApiId=api_id, resourceId=item["id"], httpMethod=method)
    keep = {"/"}
    for path in paths:
        parts = [p for p in path.split("/") if p]
        keep |= {"/" + "/".join(parts[:i]) for i in range(1, len(parts) + 1)}
    for path in sorted(set(current_resources) - keep, key=len, reverse=True):
        apigw.delete_resource(restApiId=api_id, resourceId=current_resources[path]["id"])
    support.deploy_stage(api_id, wanted["stage"])
    support.log(f"{wanted['api']} matches api/generated/gateway.json; stage {wanted['stage']} redeployed")
    return api_id
