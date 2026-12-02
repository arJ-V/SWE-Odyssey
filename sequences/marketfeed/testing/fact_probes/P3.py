"""P3: a layer version is immutable and a function keeps the version it was configured with until
it is reconfigured.

Also records what this emulator does with layers: Community stores layer versions and the
function's Layers list but does not unpack them under /opt, so the repository's runtime loader
(runtime/layers.py) fetches the configured versions at cold start. The probe uses that loader.
"""
import sys
from pathlib import Path

from _probe import client, function, invoke, uid, verdict, wait_function, zip_bytes

lam = client("lambda")
layer = f"probe-layer-{uid()}"
v1 = lam.publish_layer_version(LayerName=layer, Content={"ZipFile": zip_bytes({"python/probelib.py": "VALUE = 1\n"})})
v2 = lam.publish_layer_version(LayerName=layer, Content={"ZipFile": zip_bytes({"python/probelib.py": "VALUE = 2\n"})})
loader = None
for candidate in (Path("/app/runtime/layers.py"), Path("/seq/environment/repo/runtime/layers.py")):
    if candidate.is_file():
        loader = candidate.read_text()
        break
handler = """
import os
def handler(event, context):
    native = os.path.isdir("/opt/python") and bool(os.listdir("/opt/python"))
    from runtime import layers
    layers.load()
    import probelib
    return {"value": probelib.VALUE, "mounted_by_platform": native, "layers": layers.versions()}
"""
name = f"probe-p3-{uid()}"
function(name, {"handler.py": handler, "runtime/__init__.py": "", "runtime/layers.py": loader}, layers=[v1["LayerVersionArn"]])
first = invoke(name)
# Publishing the same content under the same name makes a NEW version; version 1 stays as it was.
v3 = lam.publish_layer_version(LayerName=layer, Content={"ZipFile": zip_bytes({"python/probelib.py": "VALUE = 3\n"})})
still = lam.get_layer_version(LayerName=layer, VersionNumber=1)["Content"]["CodeSha256"]
second = invoke(name)
configured = [l["Arn"] for l in lam.get_function_configuration(FunctionName=name)["Layers"]]
lam.update_function_configuration(FunctionName=name, Layers=[v3["LayerVersionArn"]])
wait_function(name)
third = invoke(name)
print("versions published:", v1["Version"], v2["Version"], v3["Version"])
print("configured with v1:", first, "| after two more publishes:", second, "| reconfigured to v3:", third)
holds = (first["value"] == 1 and second["value"] == 1 and third["value"] == 3 and configured == [v1["LayerVersionArn"]]
         and still == v1["Content"]["CodeSha256"] and [v1["Version"], v2["Version"], v3["Version"]] == [1, 2, 3])
lam.delete_function(FunctionName=name)
verdict("P3", holds, f"function stayed on version 1 (value {second['value']}) until reconfigured (then {third['value']}); "
        f"version 1 content unchanged; layers mounted under /opt by the platform: {first['mounted_by_platform']}")
