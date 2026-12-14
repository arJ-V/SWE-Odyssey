"""Search: the function mv-indexer, the table `search_index`, the consumer on the `assets` stream,
and the route `GET /search`, which this component adds to the PortalAPI.

The index is derived from the catalog and rebuilt from it when in doubt (docs/runbooks/search.md);
the deploy creates and attaches, and never writes the index itself. See docs/adr/0016-search.md.
"""

import importlib.util
import sys
from pathlib import Path

import support

ORDER = 75
FUNCTION = "mv-indexer"
TABLE = "search_index"

# Added to the PortalAPI by deploy/components/portal_api.py, which deploys after this component.
PORTAL_ROUTES = [{"method": "GET", "path": "/search", "function": FUNCTION}]
PORTAL_REVISION = 1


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
    support.ensure_table(TABLE, "tenant_id", sort="entry")
    stream_arn = stream.ensure()
    role = support.ensure_function_role("mv-indexer-role")
    support.ensure_function(
        FUNCTION, role_arn=role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "indexer"),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT}, timeout=60, memory=512)
    stream.ensure_consumer(FUNCTION, stream_arn)
