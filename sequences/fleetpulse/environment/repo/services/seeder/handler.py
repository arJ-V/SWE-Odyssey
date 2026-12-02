"""fp-seeder: fleet administration that needs to write data stores.

    {}                                   seed the fleet and its history, once (docs/runbooks/seed-data.md)
    {"force": true}                      seed again, replacing what the seed wrote
    {"action": "register", "devices": [{"device_id": "dev-0100", "model": "tk-200", "site": "site-03", "status": "standby"}]}
                                         add devices to the registry (status: active or standby, default standby)

The seed is two days of history up to the moment it runs: the device registry, the archive
objects two days of readings would have produced, and aggregates (docs/runbooks/seed-data.md says
for which devices and hours).
"""

from __future__ import annotations

import json
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import fleet
import generate
from common import aws, config, keys, log, timeutil

ARCHIVE_BUCKET = "fp-archive"
MARKER = "/fleetpulse/seed/marker"
HISTORY_HOURS = 48
HISTORY_DEVICES = 2        # devices that get hourly aggregates for the whole history; other active ones get the last hour
OBJECT_SPAN = 900          # an archive object holds a quarter of an hour of arrivals


def _write(table: str, items: list[dict]) -> None:
    ddb = aws.client("dynamodb")

    def put(chunk):
        pending = {table: [{"PutRequest": {"Item": item}} for item in chunk]}
        while pending:
            pending = ddb.batch_write_item(RequestItems=pending).get("UnprocessedItems") or {}

    chunks = [items[i:i + 25] for i in range(0, len(items), 25)]
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(put, chunks))


def _aggregate_item(device_id: str, start: int, metric: str, values: dict, *, minute: bool) -> dict:
    item = {
        "pk": {"S": keys.partition(device_id, start)},
        "sk": {"S": keys.minute_sort(start, metric) if minute else keys.hour_sort(start, metric)},
        "device_id": {"S": device_id}, "metric": {"S": metric},
        "sum": {"N": str(values["sum"])}, "count": {"N": str(values["count"])},
        "min": {"N": str(values["min"])}, "max": {"N": str(values["max"])},
    }
    if minute:
        item.update({"minute_ts": {"N": str(start)}, "updated_at": {"N": str(timeutil.now())},
                     "expires_at": {"N": str(start + config.setting_int("minute_retention_sec", 86400))}})
    else:
        item.update({"hour_ts": {"N": str(start)}, "rolled_at": {"N": str(timeutil.now())}})
    return item


def _archive(records: list[dict], now: int) -> int:
    """Write the objects the delivery stream would have written: one per quarter hour of arrivals,
    under the prefix of the arrival hour, records back to back."""
    groups: dict[int, list[dict]] = {}
    for record in records:
        groups.setdefault(int(record["received_at"]) // OBJECT_SPAN * OBJECT_SPAN, []).append(record)
    s3 = aws.client("s3")

    def put(entry):
        start, group = entry
        written = datetime.fromtimestamp(min(start + OBJECT_SPAN - 1, now), tz=timezone.utc)
        key = (f"raw/{written:%Y/%m/%d/%H}/telemetry-archive-{written:%Y-%m-%d-%H-%M-%S}-"
               f"{uuid.uuid5(uuid.NAMESPACE_URL, f'fleetpulse-seed-{start}')}")
        body = b"".join(json.dumps(r, separators=(",", ":"), sort_keys=True).encode() for r in group)
        s3.put_object(Bucket=ARCHIVE_BUCKET, Key=key, Body=body)

    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(put, sorted(groups.items())))
    return len(groups)


def register(devices: list[dict]) -> dict:
    now = timeutil.iso(timeutil.now())
    _write(keys.DEVICE_TABLE, [{"device_id": {"S": d["device_id"]}, "model": {"S": d["model"]},
                                "site": {"S": d.get("site", "unassigned")}, "status": {"S": d.get("status", "standby")},
                                "registered_at": {"S": now}} for d in devices])
    return {"registered": len(devices)}


def seed(force: bool) -> dict:
    ssm = aws.client("ssm")
    if not force:
        try:
            return {"skipped": True, "marker": json.loads(ssm.get_parameter(Name=MARKER)["Parameter"]["Value"])}
        except ssm.exceptions.ParameterNotFound:
            pass
    now = timeutil.now()
    current_hour = timeutil.hour_start(now)
    start = current_hour - HISTORY_HOURS * 3600
    devices = fleet.devices()
    register(devices)
    records = generate.readings(devices, start, now - 240)
    pilot = {d["device_id"] for d in devices[:HISTORY_DEVICES]}
    active = {d["device_id"] for d in devices if d["status"] == "active"}
    hours = generate.aggregate([r for r in records if r["ts"] < current_hour and (
        r["device_id"] in pilot or (r["device_id"] in active and r["ts"] >= current_hour - 3600))], 3600)
    minutes = generate.aggregate([r for r in records if r["ts"] >= current_hour and r["device_id"] in pilot], 60)
    _write(keys.HOUR_TABLE, [_aggregate_item(d, t, m, v, minute=False) for (d, t, m), v in hours.items()])
    _write(keys.MINUTE_TABLE, [_aggregate_item(d, t, m, v, minute=True) for (d, t, m), v in minutes.items()])
    objects = _archive(records, now)
    marker = {"seeded_at": now, "from": start, "devices": len(devices), "readings": len(records),
              "hour_items": len(hours), "minute_items": len(minutes), "archive_objects": objects}
    ssm.put_parameter(Name=MARKER, Value=json.dumps(marker), Type="String", Overwrite=True)
    log.event("seed.done", **marker)
    return marker


def handler(event, context):
    event = event or {}
    if event.get("action") == "register":
        return register(event.get("devices", []))
    return seed(bool(event.get("force")))
