"""P7: a REST API change is not live until a new deployment is created for the stage."""

import json

import requests

from _probe import ENDPOINT, client, result, tag

apigw = client("apigateway")
api = apigw.create_rest_api(name=f"probe-p7-{tag()}")["id"]
root = next(r["id"] for r in apigw.get_resources(restApiId=api)["items"] if r["path"] == "/")


def mock(path, status, body):
    resource = apigw.create_resource(restApiId=api, parentId=root, pathPart=path)["id"]
    apigw.put_method(restApiId=api, resourceId=resource, httpMethod="GET", authorizationType="NONE")
    apigw.put_integration(restApiId=api, resourceId=resource, httpMethod="GET", type="MOCK",
                          requestTemplates={"application/json": json.dumps({"statusCode": status})})
    apigw.put_method_response(restApiId=api, resourceId=resource, httpMethod="GET", statusCode=str(status))
    apigw.put_integration_response(restApiId=api, resourceId=resource, httpMethod="GET", statusCode=str(status),
                                   responseTemplates={"application/json": json.dumps(body)})
    return resource


def get(path):
    response = requests.get(f"{ENDPOINT}/restapis/{api}/prod/_user_request_/{path}", timeout=20)
    return response.status_code, response.text.strip()[:80]


first = mock("one", 200, {"route": "one"})
apigw.create_deployment(restApiId=api, stageName="prod")
mock("two", 410, {"error": "gone"})
before = get("two")
one_before = get("one")
apigw.delete_method(restApiId=api, resourceId=first, httpMethod="GET")
removed_before = get("one")
apigw.create_deployment(restApiId=api, stageName="prod")
after, removed_after = get("two"), get("one")
result(one_before[0] == 200 and before[0] != 410 and after[0] == 410 and removed_before[0] == 200 and removed_after[0] != 200,
       f"route added after the deployment: {before} before a new deployment, {after} after; "
       f"method deleted after the deployment: still {removed_before} before a new deployment, {removed_after} after")
