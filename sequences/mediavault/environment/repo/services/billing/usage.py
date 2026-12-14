"""What a tenant's assets hold, worked out from their catalog records.

An asset holds its original, `size_bytes` as the probe measured it, and each rendition whose file
the record names: for every kind in the registry (`profiles.load_all()`, ADR 0001) whose
`catalog_field` the record sets, the kind's entry in `rendition_sizes`. The registry decides which
kinds there are; a kind added to `profiles/` is counted with no change here, and a kind whose profile
is gone is not counted any more, whatever an old record still says about it.

Nothing here asks storage: the report is a reading of the catalog, made the same way every night,
so that two reports differ only where the catalog did. Every asset record counts, whatever its state:
the report says what the records hold, by state, and leaves to its readers which states they bill.
"""

from __future__ import annotations

ORIGINAL = "original"


def held(record: dict, registry: dict[str, dict]) -> dict[str, int]:
    """Bytes the record says the asset holds, by file: `original` and rendition kinds."""
    found: dict[str, int] = {}
    if record.get("size_bytes"):
        found[ORIGINAL] = int(record["size_bytes"])
    sizes = record.get("rendition_sizes") or {}
    for kind, profile in sorted(registry.items()):
        if record.get(profile["catalog_field"]) and sizes.get(kind):
            found[kind] = int(sizes[kind])
    return found


class Tally:
    """A tenant's assets added up, one record at a time."""

    def __init__(self, tenant_id: str, registry: dict[str, dict]):
        self.tenant_id, self.registry = tenant_id, registry
        self.assets = 0
        self.used_bytes = 0
        self.by_state: dict[str, dict[str, int]] = {}
        self.by_kind: dict[str, int] = {}

    def add(self, record: dict) -> None:
        files = held(record, self.registry)
        total = sum(files.values())
        state = self.by_state.setdefault(record.get("state") or "unknown", {"assets": 0, "bytes": 0})
        state["assets"] += 1
        state["bytes"] += total
        for name, size in files.items():
            self.by_kind[name] = self.by_kind.get(name, 0) + size
        self.assets += 1
        self.used_bytes += total

    def report(self) -> dict:
        return {"tenant_id": self.tenant_id, "assets": self.assets, "used_bytes": self.used_bytes,
                "by_state": dict(sorted(self.by_state.items())),
                "by_kind": dict(sorted(self.by_kind.items(), key=lambda kv: (kv[0] != ORIGINAL, kv[0])))}


def tenant_usage(tenant_id: str, records, registry: dict[str, dict]) -> dict:
    tally = Tally(tenant_id, registry)
    for record in records:
        tally.add(record)
    return tally.report()
