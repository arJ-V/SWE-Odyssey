"""The customer portal's API: REST API PortalAPI (stage prod), the function mv-portal behind it, and
the routes other components add to it.

mv-portal reads the catalog and nothing else (iam/mv-portal-role.json). See docs/portal-api.md.

**Routes of other components.** A feature that customers reach through the portal but that is not
the portal's (one that writes, or keeps a store of its own) adds its routes here from its own
component, onto its own function, instead of growing mv-portal:

    PORTAL_ROUTES = [{"method": "POST", "path": "/assets/{id}/<things>", "function": "mv-<name>"}]
    PORTAL_REVISION = 1

Every component module in deploy/components/ that defines `PORTAL_ROUTES` contributes them. The
contributing component deploys before this one (a lower `ORDER`), so that its function exists when
API Gateway is given permission to call it, and it raises its `PORTAL_REVISION` whenever it changes
its routes, as an API component raises `REVISION` (docs/adr/0008-api-publishing.md). The stage is
published again when this component's REVISION or any contributor's PORTAL_REVISION changes. A
contributed route may not take a method and path the portal answers itself, or another
contributor's; the deploy stops before it changes the API when one does.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import support

ORDER = 76
API = "PortalAPI"
FUNCTION = "mv-portal"
STAGE = "prod"

# The stage is published again only when REVISION changes (docs/adr/0008-api-publishing.md).
REVISION = 1
ROUTES = [
    {"method": "GET", "path": "/assets", "function": FUNCTION},
    {"method": "GET", "path": "/activity", "function": FUNCTION},
    {"method": "GET", "path": "/assets/{id}", "function": FUNCTION},
    {"method": "GET", "path": "/assets/{id}/status", "function": FUNCTION},
    {"method": "GET", "path": "/assets/{id}/renditions", "function": FUNCTION},
    {"method": "GET", "path": "/assets/{id}/renditions/{kind}", "function": FUNCTION},
    {"method": "POST", "path": "/assets/lookup", "function": FUNCTION},
    {"method": "GET", "path": "/tenant", "function": FUNCTION},
    {"method": "GET", "path": "/usage", "function": FUNCTION},
    {"method": "GET", "path": "/kinds", "function": FUNCTION},
]

COMPONENTS = Path(__file__).resolve().parent
_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE")


class ContributionError(ValueError):
    """A component's PORTAL_ROUTES cannot be added to the API as they are."""


def _modules() -> dict[str, object]:
    """Every other component module, loaded fresh (deploy.py has its own copies)."""
    found = {}
    for path in sorted(COMPONENTS.glob("*.py")):
        if path.name.startswith("_") or path.stem == Path(__file__).stem:
            continue
        spec = importlib.util.spec_from_file_location(f"portal_contributors.{path.stem}", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        found[path.stem] = module
    return found


def contributions(modules: dict[str, object] | None = None) -> dict[str, tuple[list[dict], int]]:
    """The components that add routes to the API: name -> (routes, PORTAL_REVISION), checked."""
    modules = _modules() if modules is None else modules
    taken = {(r["method"], r["path"]): "portal" for r in ROUTES}
    found: dict[str, tuple[list[dict], int]] = {}
    for name, module in sorted(modules.items()):
        routes = getattr(module, "PORTAL_ROUTES", None)
        if routes is None:
            continue
        revision = getattr(module, "PORTAL_REVISION", None)
        if not isinstance(revision, int) or revision < 1:
            raise ContributionError(f"{name}: PORTAL_ROUTES needs a PORTAL_REVISION (a whole number from 1)")
        if getattr(module, "ORDER", 100) >= ORDER:
            raise ContributionError(f"{name}: a component that adds portal routes deploys before portal_api "
                                    f"(ORDER below {ORDER}); its function must exist first")
        checked = []
        for route in routes:
            method, path, function = route.get("method", "").upper(), route.get("path", ""), route.get("function")
            if method not in _METHODS or not path.startswith("/") or not function or set(route) - {"method", "path", "function"}:
                raise ContributionError(f"{name}: {route!r} is not a route of a function "
                                        "({'method', 'path', 'function'})")
            if function == FUNCTION:
                raise ContributionError(f"{name}: routes onto {FUNCTION} belong in this component's ROUTES")
            owner = taken.get((method, path))
            if owner:
                raise ContributionError(f"{name}: {method} {path} is already a route of {owner}")
            taken[(method, path)] = name
            checked.append({"method": method, "path": path, "function": function})
        found[name] = (checked, revision)
    return found


def all_routes(found: dict[str, tuple[list[dict], int]]) -> list[dict]:
    return ROUTES + [route for routes, _ in found.values() for route in routes]


def published_revision(found: dict[str, tuple[list[dict], int]]) -> str:
    """The revision the stage records: this component's, then each contributor's."""
    return "+".join([str(REVISION)] + [f"{name}.{revision}" for name, (_, revision) in sorted(found.items())])


def deploy():
    found = contributions()
    role = support.ensure_function_role("mv-portal-role")
    support.ensure_function(
        FUNCTION, role_arn=role, runtime="python3.11", handler="handler.handler",
        code=support.package_service(support.REPO / "services" / "portal"),
        environment={"AWS_ENDPOINT_URL": support.FUNCTION_ENDPOINT}, timeout=30, memory=512)
    api_id = support.ensure_rest_api(API, all_routes(found))
    support.publish_stage(api_id, published_revision(found), STAGE)
