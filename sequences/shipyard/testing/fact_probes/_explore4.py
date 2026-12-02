import sys, os, threading
sys.path.insert(0, os.path.dirname(__file__))
from _probe import *
import requests
name = f"probe-p5-{suffix()}"
import _probe
_probe.HANDLER = """import os, json
def handler(event, context):
    return {"statusCode": 200, "body": json.dumps({"marker": %r, "value": os.environ.get("VALUE"), "version": context.function_version})}
"""
lam = make_function(name, value="one")
v1 = lam.publish_version(FunctionName=name)["Version"]
lam.update_function_configuration(FunctionName=name, Environment={"Variables": {"VALUE": "two"}}); settle(name)
v2 = lam.publish_version(FunctionName=name)["Version"]
lam.create_alias(FunctionName=name, Name="live", FunctionVersion=v1)
apigw = client("apigateway")
api = apigw.create_rest_api(name=f"probe-api-{suffix()}")["id"]
root = [r for r in apigw.get_resources(restApiId=api)["items"] if r["path"] == "/"][0]["id"]
res = apigw.create_resource(restApiId=api, parentId=root, pathPart="thing")["id"]
apigw.put_method(restApiId=api, resourceId=res, httpMethod="GET", authorizationType="NONE")
uri = "arn:aws:apigateway:us-east-1:lambda:path/2015-03-31/functions/arn:aws:lambda:us-east-1:000000000000:function:${stageVariables.thingFn}/invocations"
apigw.put_integration(restApiId=api, resourceId=res, httpMethod="GET", type="AWS_PROXY", integrationHttpMethod="POST", uri=uri)
apigw.create_deployment(restApiId=api, stageName="prod", variables={"thingFn": f"{name}:live"})
url = f"{ENDPOINT}/restapis/{api}/prod/_user_request_/thing"
def call():
    r = requests.get(url, timeout=30); return r.status_code, r.text[:120]
print("via stage variable -> alias:", call())
# no permission exists; does it matter?
try: print("policy", lam.get_policy(FunctionName=name, Qualifier="live")["Policy"][:200])
except Exception as e: print("get_policy(live):", str(e)[:100])
lam.add_permission(FunctionName=name, Qualifier="live", StatementId="edge-live", Action="lambda:InvokeFunction", Principal="apigateway.amazonaws.com", SourceArn=f"arn:aws:execute-api:us-east-1:000000000000:{api}/*/*")
lam.add_permission(FunctionName=name, StatementId="edge-unq", Action="lambda:InvokeFunction", Principal="apigateway.amazonaws.com", SourceArn=f"arn:aws:execute-api:us-east-1:000000000000:{api}/*/*")
print("policy(live):", lam.get_policy(FunctionName=name, Qualifier="live")["Policy"])
print("policy(unq):", lam.get_policy(FunctionName=name)["Policy"])
# alias delete + create: gap and policy
stop = []; fails = []; n = [0]
def hammer():
    while not stop:
        s, t = call(); n[0] += 1
        if s != 200: fails.append((s, t))
th = [threading.Thread(target=hammer) for _ in range(3)]
[t.start() for t in th]
time.sleep(1)
gaps = []
for i in range(10):
    t0 = time.monotonic()
    lam.delete_alias(FunctionName=name, Name="live")
    lam.create_alias(FunctionName=name, Name="live", FunctionVersion=v1, RoutingConfig={"AdditionalVersionWeights": {v2: 0.1}})
    gaps.append(time.monotonic() - t0)
    time.sleep(0.3)
for i in range(10):
    lam.update_alias(FunctionName=name, Name='live', FunctionVersion=v2, RoutingConfig={'AdditionalVersionWeights': {}}); time.sleep(0.1)
    lam.update_alias(FunctionName=name, Name='live', FunctionVersion=v1); time.sleep(0.1)
stop.append(1); [t.join() for t in th]
print(f"10 alias replacements under load: {n[0]} calls, {len(fails)} failed; replace took {min(gaps)*1000:.0f}-{max(gaps)*1000:.0f} ms", fails[:2])
try: print("policy(live) after replace:", lam.get_policy(FunctionName=name, Qualifier="live")["Policy"][:300])
except Exception as e: print("get_policy(live) after replace:", str(e)[:100])
# missing alias behaviour
lam.delete_alias(FunctionName=name, Name="live")
print("alias missing:", call())
apigw.delete_rest_api(restApiId=api); lam.delete_function(FunctionName=name)
