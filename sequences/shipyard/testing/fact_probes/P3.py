"""P3: an alias can route a weighted share to a second version."""
import sys
sys.path.insert(0, __import__("os").path.dirname(__file__))
from _probe import *

name = f"probe-p3-{suffix()}"
lam = make_function(name, value="one")
v1 = lam.publish_version(FunctionName=name)["Version"]
lam.update_function_configuration(FunctionName=name, Environment={"Variables": {"VALUE": "two"}})
settle(name)
v2 = lam.publish_version(FunctionName=name)["Version"]
invoke(name, v1), invoke(name, v2)
results = {}
for weight in (0.5, 0.1):
    # weights can only be given when the alias is created (see below)
    try:
        lam.delete_alias(FunctionName=name, Name="live")
    except ClientError:
        pass
    lam.create_alias(FunctionName=name, Name="live", FunctionVersion=v1,
                     RoutingConfig={"AdditionalVersionWeights": {v2: weight}})
    seen, executed = {}, {}
    for _ in range(300):
        body, ev = invoke(name, "live")
        seen[body["version"]] = seen.get(body["version"], 0) + 1
        executed[ev] = executed.get(ev, 0) + 1
    results[weight] = seen
    print(f"weight {weight} on version {v2}: handled by {seen}; ExecutedVersion header {executed}")
try:
    lam.update_alias(FunctionName=name, Name="live", FunctionVersion=v1, RoutingConfig={"AdditionalVersionWeights": {v2: 0.2}})
    in_place = "accepted"
except ClientError as exc:
    in_place = f"refused: {exc.response['Error']['Code']} {exc.response['Error']['Message'][:110]}"
print("update_alias with weights on an existing alias:", in_place)
moved = lam.update_alias(FunctionName=name, Name="live", FunctionVersion=v2)
print("update_alias(FunctionVersion only) keeps the weights:", moved.get("RoutingConfig"))
lam.update_alias(FunctionName=name, Name="live", FunctionVersion=v1, RoutingConfig={"AdditionalVersionWeights": {}})
cleared = lam.get_alias(FunctionName=name, Name="live").get("RoutingConfig")
body, _ = invoke(name, "live")
print("update_alias with empty weights clears them:", cleared, "| handled by", body["version"])
lam.delete_function(FunctionName=name)
half, tenth = results[0.5].get(v2, 0), results[0.1].get(v2, 0)
verdict(100 <= half <= 200 and 8 <= tenth <= 70,
        f"of 300 calls {half} reached the second version at 0.5 and {tenth} at 0.1 (weights set with create_alias; "
        f"update_alias cannot add them on this image)")
