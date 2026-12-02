import sys, os
sys.path.insert(0, os.path.dirname(__file__))
from _probe import *
name = "probe-x6"
try: client("lambda").delete_function(FunctionName=name)
except Exception: pass
lam = make_function(name, value="one")
vs = []
for i in range(4):
    lam.update_function_configuration(FunctionName=name, Environment={"Variables": {"VALUE": f"x{i}"}}); settle(name)
    v = lam.publish_version(FunctionName=name)["Version"]; vs.append(v)
    t=time.monotonic(); invoke(name, v); print("cold", v, round(time.monotonic()-t,2))
print("versions", vs)
if len(sys.argv) > 1:
    for v in vs[:3]:
        lam.delete_function(FunctionName=name, Qualifier=v)
    print("deleted", vs[:3])
