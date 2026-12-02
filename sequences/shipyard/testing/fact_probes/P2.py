"""P2: a published version is immutable and includes its environment variables; publishing unchanged
code and configuration returns the existing version."""
import sys
sys.path.insert(0, __import__("os").path.dirname(__file__))
from _probe import *

name = f"probe-p2-{suffix()}"
lam = make_function(name, value="one")
v1 = lam.publish_version(FunctionName=name)["Version"]
again = lam.publish_version(FunctionName=name)["Version"]
lam.update_function_configuration(FunctionName=name, Environment={"Variables": {"VALUE": "two"}})
settle(name)
old_env = lam.get_function_configuration(FunctionName=name, Qualifier=v1)["Environment"]["Variables"]["VALUE"]
old_run, _ = invoke(name, v1)
v2 = lam.publish_version(FunctionName=name)["Version"]
new_run, _ = invoke(name, v2)
# Publish=True on a code update cuts the version at once: a configuration change made afterwards is not in it
out = lam.update_function_code(FunctionName=name, ZipFile=zip_bytes({"handler.py": HANDLER % "m3"}), Publish=True)
settle(name)
lam.update_function_configuration(FunctionName=name, Environment={"Variables": {"VALUE": "three"}})
settle(name)
v3_run, _ = invoke(name, out["Version"])
# back to the state of an older version: still a new number
lam.update_function_configuration(FunctionName=name, Environment={"Variables": {"VALUE": "two"}})
settle(name)
lam.update_function_code(FunctionName=name, ZipFile=zip_bytes({"handler.py": HANDLER % "m0"}))
settle(name)
v4 = lam.publish_version(FunctionName=name)["Version"]
lam.delete_function(FunctionName=name)
print(f"publish twice without a change: versions {v1} and {again}")
print(f"version {v1} after $LATEST changed: configuration VALUE={old_env}, runs with VALUE={old_run['value']}")
print(f"version {v2} runs with VALUE={new_run['value']}")
print(f"update_function_code(Publish=True) -> version {out['Version']}; it runs VALUE={v3_run['value']} "
      f"after $LATEST was set to 'three'")
print(f"$LATEST put back to exactly the code and configuration of version {v2}: publish returns version {v4}")
verdict(v1 == again and old_env == "one" and old_run["value"] == "one" and new_run["value"] == "two"
        and v3_run["value"] == "two",
        "a version keeps the code and environment it was published with; an unchanged publish returns the same version")
