"""stats: parts and events per partition, from the index.  {"op": "stats", "tenant": optional}"""

from common import chain, partition

NAME = "stats"
SUMMARY = "parts and events per partition"


def run(request: dict) -> dict:
    rows = []
    for tenant, dt in chain.partitions(tenant=request.get("tenant"), dt=request.get("dt")):
        parts = [entry for entry in partition.entries(tenant, dt) if partition.is_part(entry)]
        rows.append({"tenant": tenant, "dt": dt, "parts": len(parts), "events": sum(part["count"] for part in parts)})
    return {"partitions": rows, "events": sum(row["events"] for row in rows)}
