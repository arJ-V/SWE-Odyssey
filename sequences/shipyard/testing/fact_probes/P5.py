"""P5: an API integration that names a function through a stage variable needs an invoke permission
for each qualified function it can resolve to, and a stage change needs a new deployment."""
import sys
sys.path.insert(0, __import__("os").path.dirname(__file__))
import _probe
from _probe import *
import urllib.request

_probe.HANDLER = """import os, json
def handler(event, context):
    return {"statusCode": 200, "body": json.dumps({"marker": %r, "value": os.environ.get("VALUE"), "version": context.function_version})}
"""
name = f"probe-p5-{suffix()}"
lam = make_function(name, value="one")
v1 = lam.publish_version(FunctionName=name)["Version"]
lam.update_function_configuration(FunctionName=name, Environment={"Variables": {"VALUE": "two"}})
settle(name)
v2 = lam.publish_version(FunctionName=name)["Version"]
lam.create_alias(FunctionName=name, Name="live", FunctionVersion=v1)
apigw = client("apigateway")
api = apigw.create_rest_api(name=f"probe-api-{suffix()}")["id"]
root = [r for r in apigw.get_resources(restApiId=api)["items"] if r["path"] == "/"][0]["id"]
res = apigw.create_resource(restApiId=api, parentId=root, pathPart="thing")["id"]
apigw.put_method(restApiId=api, resourceId=res, httpMethod="GET", authorizationType="NONE")
prefix = "arn:aws:apigateway:us-east-1:lambda:path/2015-03-31/functions/arn:aws:lambda:us-east-1:000000000000:function:"
integrate = lambda target: apigw.put_integration(restApiId=api, resourceId=res, httpMethod="GET", type="AWS_PROXY",
                                                 integrationHttpMethod="POST", uri=prefix + target + "/invocations")
integrate("${stageVariables.thingFn}")
apigw.create_deployment(restApiId=api, stageName="prod", variables={"thingFn": f"{name}:live"})
url = f"{ENDPOINT}/restapis/{api}/prod/_user_request_/thing"


def call():
    try:
        with urllib.request.urlopen(url, timeout=30) as response:
            return response.status, json.loads(response.read()).get("version")
    except Exception as exc:
        return getattr(exc, "code", 0), None


via_variable = call()
print("integration through ${stageVariables.thingFn} = <fn>:live ->", via_variable)
try:
    lam.get_policy(FunctionName=name, Qualifier="live")
    had_permission = True
except ClientError:
    had_permission = False
print(f"the alias had an invoke permission for API Gateway: {had_permission} (IAM is not enforced on this emulator)")
lam.add_permission(FunctionName=name, Qualifier="live", StatementId="edge-live", Action="lambda:InvokeFunction",
                   Principal="apigateway.amazonaws.com")
lam.add_permission(FunctionName=name, StatementId="edge-unqualified", Action="lambda:InvokeFunction",
                   Principal="apigateway.amazonaws.com")
q = json.loads(lam.get_policy(FunctionName=name, Qualifier="live")["Policy"])["Statement"]
u = json.loads(lam.get_policy(FunctionName=name)["Policy"])["Statement"]
print("policy of the alias:", [(s["Sid"], s["Resource"]) for s in q])
print("policy of the function:", [(s["Sid"], s["Resource"]) for s in u])
apigw.update_stage(restApiId=api, stageName="prod",
                   patchOperations=[{"op": "replace", "path": "/variables/thingFn", "value": f"{name}:{v2}"}])
after_variable = call()
print("stage variable changed with update_stage (no deployment) ->", after_variable)
integrate(f"{name}:{v1}")
before_deploy = call()
print("integration URI changed, no new deployment ->", before_deploy)
apigw.create_deployment(restApiId=api, stageName="prod")
after_deploy = call()
variables = apigw.get_stage(restApiId=api, stageName="prod").get("variables")
print("after create_deployment (no variables argument) ->", after_deploy, "| stage variables now:", variables)
integrate("${stageVariables.thingFn}")
apigw.create_deployment(restApiId=api, stageName="prod")
dropped = call()
print("integration back on the stage variable, deployed without variables ->", dropped)
apigw.delete_rest_api(restApiId=api)
lam.delete_function(FunctionName=name)
verdict(via_variable == (200, v1) and after_variable == (200, v2) and before_deploy == (200, v2) and after_deploy == (200, v1)
        and len(q) == 1 and q[0]["Resource"].endswith(":live") and len(u) == 1,
        "a stage-variable integration resolves to the qualified function; qualified and unqualified permissions are "
        "separate policies; an integration change is served only after a new deployment (which drops the stage's "
        "variables unless they are passed again); a stage-variable change needs no deployment")
