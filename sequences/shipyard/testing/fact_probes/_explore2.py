import sys, time, json, boto3
from botocore.config import Config
sys.path.insert(0, "/app/deploy")
import support
lam = boto3.client("lambda", endpoint_url=support.ENDPOINT, config=Config(retries={"max_attempts": 1, "mode": "standard"}))
def z(body):
    return support._zip([("handler.py", body.encode())])
code = lambda v: f"import os\ndef handler(e, c):\n    return {{'code': {v!r}, 'env': os.environ.get('VAL'), 'ver': c.function_version}}\n"
name = "probe-p1"
def wait():
    t=time.time(); n=0
    while True:
        c = lam.get_function_configuration(FunctionName=name); n+=1
        if c.get("LastUpdateStatus") == "Successful": return round(time.time()-t,3), n
        time.sleep(0.005)
def env(q=None):
    kw = {"Qualifier": q} if q else {}
    c = lam.get_function_configuration(FunctionName=name, **kw)
    return c["Environment"]["Variables"]["VAL"], c["CodeSha256"][:6], c.get("LastUpdateStatus")
print("start", env(), wait())
print("--- C: code then cfg immediately (no retries)")
for i in range(10, 13):
    r = lam.update_function_code(FunctionName=name, ZipFile=z(code(i)))
    try:
        lam.update_function_configuration(FunctionName=name, Environment={"Variables": {"VAL": f"v{i}"}})
        print("cfg ok")
    except Exception as e: print("cfg ERR", str(e)[:60])
    print("after", env(), "wait", wait(), env())
print("--- A: code, wait, cfg, publish immediately")
for i in range(20, 26):
    lam.update_function_code(FunctionName=name, ZipFile=z(code(i))); w=wait()
    r = lam.update_function_configuration(FunctionName=name, Environment={"Variables": {"VAL": f"v{i}"}})
    try:
        v = lam.publish_version(FunctionName=name)
        print(i, r.get("LastUpdateStatus"), "publish", v["Version"], v["Environment"]["Variables"], v["CodeSha256"][:6], "latest", env())
    except Exception as e: print("publish ERR", str(e)[:100])
    wait()
print("--- B: cfg then code immediately")
for i in range(30, 33):
    r = lam.update_function_configuration(FunctionName=name, Environment={"Variables": {"VAL": f"v{i}"}})
    try:
        lam.update_function_code(FunctionName=name, ZipFile=z(code(i))); print("code ok", env())
    except Exception as e: print("code ERR", str(e)[:80])
    print(wait(), env())
print("--- D: how long is InProgress after code update / cfg update")
for i in range(40, 45):
    lam.update_function_code(FunctionName=name, ZipFile=z(code(i))); a=wait()
    lam.update_function_configuration(FunctionName=name, Environment={"Variables": {"VAL": f"v{i}"}}); b=wait()
    print("code settle", a, "cfg settle", b)
print("--- E: publish with CodeSha256 mismatch")
try:
    lam.publish_version(FunctionName=name, CodeSha256="AAAA")
except Exception as e: print("publish guard ERR", str(e)[:160])
print("--- F: code update then publish immediately")
for i in range(50, 53):
    r=lam.update_function_code(FunctionName=name, ZipFile=z(code(i)))
    try:
        v = lam.publish_version(FunctionName=name); print("publish", v["Version"], v["CodeSha256"][:6], "new sha", r["CodeSha256"][:6])
    except Exception as e: print("publish ERR", str(e)[:100])
    wait()
