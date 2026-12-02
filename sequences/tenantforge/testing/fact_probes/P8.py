"""P8: an API key works only while associated with a usage plan that covers the stage."""
import requests
from _probe import *

apigw = client("apigateway")
SOURCE = '''
import json
def handler(event, context):
    ident = (event.get("requestContext") or {}).get("identity") or {}
    return {"statusCode": 200, "body": json.dumps({"apiKey": ident.get("apiKey"), "apiKeyId": ident.get("apiKeyId")})}
'''
fn_arn = function(f"probe-p8-{TAG}", SOURCE)
api = apigw.create_rest_api(name=f"probe-p8-{TAG}")["id"]
root = apigw.get_resources(restApiId=api)["items"][0]["id"]
res = apigw.create_resource(restApiId=api, parentId=root, pathPart="jobs")["id"]
apigw.put_method(restApiId=api, resourceId=res, httpMethod="POST", authorizationType="NONE", apiKeyRequired=True)
apigw.put_integration(restApiId=api, resourceId=res, httpMethod="POST", type="AWS_PROXY", integrationHttpMethod="POST",
                      uri=f"arn:aws:apigateway:us-east-1:lambda:path/2015-03-31/functions/{fn_arn}/invocations")
apigw.create_deployment(restApiId=api, stageName="prod")
url = f"{ENDPOINT}/restapis/{api}/prod/_user_request_/jobs"
key = apigw.create_api_key(name=f"probe-p8-{TAG}", enabled=True)
plan = apigw.create_usage_plan(name=f"probe-p8-{TAG}", apiStages=[{"apiId": api, "stage": "prod"}])["id"]
notes = []


def call(value=None):
    r = requests.post(url, json={}, headers={"x-api-key": value} if value else {}, timeout=30)
    return r.status_code, r.text[:120]


notes.append(f"no key -> {call()[0]}")
notes.append(f"key not in any usage plan -> {call(key['value'])[0]}")
apigw.create_usage_plan_key(usagePlanId=plan, keyId=key["id"], keyType="API_KEY")
status, body = wait(lambda: (lambda r: r if r[0] == 200 else None)(call(key["value"])), 30, "the key to work once in the plan")
notes.append(f"key in the plan -> {status} {body}")
apigw.delete_usage_plan_key(usagePlanId=plan, keyId=key["id"])
detached = call(key["value"])[0]
notes.append(f"key removed from the plan -> {detached}")
apigw.create_usage_plan_key(usagePlanId=plan, keyId=key["id"], keyType="API_KEY")
notes.append(f"key added back -> {call(key['value'])[0]}")
apigw.update_api_key(apiKey=key["id"], patchOperations=[{"op": "replace", "path": "/enabled", "value": "false"}])
notes.append(f"key disabled -> {call(key['value'])[0]}")
if notes[0].endswith("403") and notes[1].endswith("403") and detached == 403 and notes[4].endswith("200"):
    holds("P8", "; ".join(notes))
fails("P8", "; ".join(notes))
