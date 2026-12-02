"""P4: REST API changes are live only after a new stage deployment."""
import time

import requests

from _probe import ENDPOINT, client, uid, verdict

apigw = client("apigateway")
api = apigw.create_rest_api(name=f"probe-p4-{uid()}")["id"]
root = [r for r in apigw.get_resources(restApiId=api)["items"] if r["path"] == "/"][0]["id"]


def mock(path, status):
    rid = apigw.create_resource(restApiId=api, parentId=root, pathPart=path)["id"]
    apigw.put_method(restApiId=api, resourceId=rid, httpMethod="GET", authorizationType="NONE")
    apigw.put_integration(restApiId=api, resourceId=rid, httpMethod="GET", type="MOCK",
                          requestTemplates={"application/json": '{"statusCode": %d}' % status})
    apigw.put_method_response(restApiId=api, resourceId=rid, httpMethod="GET", statusCode=str(status))
    apigw.put_integration_response(restApiId=api, resourceId=rid, httpMethod="GET", statusCode=str(status),
                                   responseTemplates={"application/json": '{"path": "%s"}' % path})
    return rid


def get(path):
    return requests.get(f"{ENDPOINT}/restapis/{api}/prod/_user_request_/{path}", timeout=10).status_code


mock("one", 200)
apigw.create_deployment(restApiId=api, stageName="prod")
first = get("one")
mock("two", 200)
time.sleep(2)
before = get("two")
apigw.create_deployment(restApiId=api, stageName="prod")
after = get("two")
apigw.delete_rest_api(restApiId=api)
verdict("P4", first == 200 and before != 200 and after == 200,
        f"/one after the first deployment: {first}; /two added without a deployment: {before}; after a new deployment: {after}")
