"""One module per manifest kind. Each provides

    ensure(tenant) -> dict    bring the kind into existence; the returned entry is recorded under
                              the tenant's resources.<kind>
    status(tenant) -> dict    {"state": "ok" | "missing" | "unrecorded", "detail": "..."}: does the
                              recorded entry match what is in the account?
    remove(tenant) -> None    take the kind away

`tenant` is the tenant's registry item, including what earlier kinds recorded.
"""

SHARED = {"mode": "shared"}


def is_shared(tenant: dict) -> bool:
    """Early tenants on the shared jobs queue own no queue, mapping or role."""
    return tenant.get("queue_mode") == "shared"


def entry(tenant: dict, kind: str) -> dict | None:
    return (tenant.get("resources") or {}).get(kind)
