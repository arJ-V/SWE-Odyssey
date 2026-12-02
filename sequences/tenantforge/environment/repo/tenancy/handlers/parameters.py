"""parameters: the tenant's settings, one parameter each under its path.

Provisioning writes the tier's defaults. Operators add and change parameters under the path
afterwards (docs/runbooks/tenant-settings.md), so the path, not a list of names, is what is recorded.
"""

from __future__ import annotations

from common import aws
from tenancy import names, tiers
from tenancy.handlers import entry


def ensure(tenant: dict) -> dict:
    path = names.parameter_path(tenant["tenant_id"])
    defaults = tiers.parameter_defaults(tenant)
    for relative, value in sorted(defaults.items()):
        aws.client("ssm").put_parameter(Name=path + relative, Value=value or "-", Type="String")
    return {"path": path, "count": len(defaults)}


def read(path: str) -> dict[str, str]:
    """Every parameter under `path`, by relative name."""
    found = {}
    for page in aws.client("ssm").get_paginator("get_parameters_by_path").paginate(Path=path, Recursive=True):
        for parameter in page["Parameters"]:
            found[parameter["Name"][len(path):]] = parameter["Value"]
    return found


def status(tenant: dict) -> dict:
    recorded = entry(tenant, "parameters")
    if not recorded:
        return {"state": "unrecorded", "detail": "no parameter path recorded"}
    live = read(recorded["path"])
    if len(live) < int(recorded["count"]):
        return {"state": "missing", "detail": f"{len(live)} of {recorded['count']} parameters under {recorded['path']}"}
    return {"state": "ok", "detail": f"{len(live)} parameters under {recorded['path']}"}


def remove(tenant: dict) -> None:
    raise NotImplementedError("offboarding is not built yet")
