import sys
sys.path.insert(0, __import__("os").path.dirname(__file__))
from _probe import *
name = f"probe-p3-{suffix()}"
lam = make_function(name, value="one")
v1 = lam.publish_version(FunctionName=name)["Version"]
lam.update_function_configuration(FunctionName=name, Environment={"Variables": {"VALUE": "two"}})
settle(name)
v2 = lam.publish_version(FunctionName=name)["Version"]
try:
    a = lam.create_alias(FunctionName=name, Name="live", FunctionVersion=v1, RoutingConfig={"AdditionalVersionWeights": {v2: 0.5}})
    print("create_alias with routing:", a.get("RoutingConfig"))
except Exception as e:
    print("create_alias routing ERR", e)
    lam.create_alias(FunctionName=name, Name="live", FunctionVersion=v1)
invoke(name, v1), invoke(name, v2)
seen = {}
t=time.time()
for _ in range(100):
    body, ev = invoke(name, "live")
    seen[(body["version"], ev)] = seen.get((body["version"], ev), 0) + 1
print("100 calls", seen, round(time.time()-t,2), "s")
for kw in ({"RoutingConfig": {"AdditionalVersionWeights": {v2: 0.1}}}, {"FunctionVersion": v1, "RoutingConfig": {"AdditionalVersionWeights": {v2: 0.1}}}, {"FunctionVersion": v2}, {"FunctionVersion": v2, "RoutingConfig": {}}, {"FunctionVersion": v2, "RoutingConfig": {"AdditionalVersionWeights": {}}}):
    try:
        r = lam.update_alias(FunctionName=name, Name="live", **kw); print("update_alias", kw, "->", r["FunctionVersion"], r.get("RoutingConfig"))
    except Exception as e: print("update_alias", kw, "ERR", str(e)[:150])
print(lam.get_alias(FunctionName=name, Name="live"))
lam.delete_function(FunctionName=name)
