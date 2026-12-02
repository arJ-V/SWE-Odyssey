import sys, time, json, io, zipfile, boto3
sys.path.insert(0, "/app/deploy")
import support
lam = support.client("lambda")
def z(body):
    return support._zip([("handler.py", body.encode())])
code = lambda v: f"import os\ndef handler(e, c):\n    return {{'code': {v!r}, 'env': os.environ.get('VAL'), 'ver': c.function_version}}\n"
role = support.ensure_role("probe-role", support.LAMBDA_TRUST)
name = "probe-p1"
try: lam.delete_function(FunctionName=name)
except Exception: pass
t=time.time()
r = lam.create_function(FunctionName=name, Runtime="python3.11", Handler="handler.handler", Role=role, Code={"ZipFile": z(code(0))}, Environment={"Variables": {"VAL": "v0"}})
print("create", r["State"], r.get("LastUpdateStatus"), time.time()-t)
support.wait_function(name); print("active after", time.time()-t)
v = lam.publish_version(FunctionName=name); print("publish1", v["Version"], v["CodeSha256"])
for i in range(1, 6):
    t=time.time()
    try:
        r = lam.update_function_code(FunctionName=name, ZipFile=z(code(i)))
        print(i, "update_code ->", r["State"], r.get("LastUpdateStatus"), round(time.time()-t,3))
    except Exception as e: print(i, "update_code ERR", e)
    try:
        r = lam.update_function_configuration(FunctionName=name, Environment={"Variables": {"VAL": f"v{i}"}})
        print(i, "update_cfg ->", r["State"], r.get("LastUpdateStatus"), round(time.time()-t,3))
    except Exception as e: print(i, "update_cfg ERR", e)
    try:
        v = lam.publish_version(FunctionName=name)
        print(i, "publish ->", v["Version"], v["Environment"], v["State"], v.get("LastUpdateStatus"), round(time.time()-t,3))
    except Exception as e: print(i, "publish ERR", e)
    for _ in range(20):
        c = lam.get_function_configuration(FunctionName=name)
        if c.get("LastUpdateStatus") == "Successful": break
        time.sleep(0.1)
    print(i, "settled", round(time.time()-t,3), c.get("LastUpdateStatus"))
    try:
        out = json.loads(lam.invoke(FunctionName=name, Qualifier=v["Version"])["Payload"].read())
        print(i, "invoke version", out)
    except Exception as e: print("invoke ERR", e)
# publish unchanged
v1 = lam.publish_version(FunctionName=name); v2 = lam.publish_version(FunctionName=name)
print("republish", v1["Version"], v2["Version"])
print([x["Version"] for x in lam.list_versions_by_function(FunctionName=name)["Versions"]])
