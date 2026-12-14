"""The edge cache: REST API EdgeAPI (stage prod), the function mv-edge in front of the delivery
function, the table `edge_cache`, and mv-edge's consumer on the `assets` stream (purge on change).

Deploys after delivery_api: the edge asks mv-deliver, and must find it. See
docs/adr/0017-edge-cache.md and docs/runbooks/edge-cache.md.
"""

import importlib.util
import sys
from pathlib import Path

import support

ORDER = 73
API = "EdgeAPI"
FUNCTION = "mv-edge"
ORIGIN = "mv-deliver"
STAGE = "prod"
TABLE = "edge_cache"

# The stage is published again only when REVISION changes (docs/adr/0008-api-publishing.md).
REVISION = 1
ROUTES = [
    {"method": "GET", "path": "/assets/{id}/renditions/{kind}", "function": FUNCTION},
]


def _assets_stream():
    """deploy/components/_assets_stream.py, loaded once by its path (it is not a component)."""
    name = "_assets_stream"
    if name not in sys.modules:
        spec = importlib.util.spec_from_file_location(name, Path(__file__).with_name(f"{name}.py"))
        module = importlib.util.module_from_spec(spec)
        sys.modules[name] = module
        spec.loader.exec_module(module)
    return sys.modules[name]


def deploy():
    stream = _assets_stream()
    support.ensure_table(TABLE, "scope", sort="entry", ttl="expires_at",
                         indexes=[{"name": "by-kind", "key": "kind", "sort": "entry", "projection": "KEYS_ONLY"}])
    stream_arn = stream.ensure()
    role = support.ensure_function_role("mv-edge-role")
    support.ensure_function(
        FUNCTION, role_arn=role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "edge"),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT, "EDGE_ORIGIN_FUNCTION": ORIGIN},
        timeout=30, memory=256)
    stream.ensure_consumer(FUNCTION, stream_arn)
    api_id = support.ensure_rest_api(API, ROUTES)
    support.publish_stage(api_id, REVISION, STAGE)
