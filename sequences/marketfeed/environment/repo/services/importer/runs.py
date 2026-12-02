"""The import_runs table: one item per import."""

from common import clients, clock, config


def record(import_id: str, **fields) -> dict:
    item = {"import_id": import_id, "finished_at": clock.iso(), **fields}
    clients.table(config.IMPORT_RUNS).put_item(Item=item)
    return item


def get(import_id: str) -> dict | None:
    return clients.table(config.IMPORT_RUNS).get_item(Key={"import_id": import_id}, ConsistentRead=True).get("Item")
