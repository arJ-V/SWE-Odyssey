"""al-seeder: fills a new environment with sample data (docs/runbooks/seed-data.md).

Invoked by the `seed` deploy component and by tools/seed.py. It builds two weeks of events for the
four sample tenants and hands them to the collector's own code (common/ingest.py), batch by batch,
with the arrival times a real stream would have given them, so the lake looks as if the pipeline
had been running. It also loads the two early partitions that only ever existed in the legacy
bucket (fixtures/). A manifest at `_meta/seed.json` in the lake bucket records what was done,
including the maintenance operations the environment has been through; when it exists the seeder
does nothing, unless called with {"force": true}.
"""

import gzip
import hashlib
import json
import random
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import people
from common import codec, config, ingest, legacy, partition, tokens
from common.timeutil import format_ts, now_ts

DAYS = 14
EVENTS = 6000
WINDOWS = [(0, 24, 1.0)]          # (from hour, to hour, share of the day): one batch a day
TYPES = [("user.login", 0.50), ("invoice.paid", 0.22), ("admin.role_grant", 0.10), ("api.key_create", 0.10),
         ("user.password_change", 0.08)]
SOURCES = {"user.login": "svc-accounts", "user.password_change": "svc-accounts", "invoice.paid": "svc-billing",
           "admin.role_grant": "svc-admin", "api.key_create": "svc-admin"}
# One tenant's uploads were held back three times and arrived days later:
# (day the events happened, day they arrived), as offsets from the anchor date.
DELAYED = [(-12, -9), (-11, -9), (-8, -6), (-5, -3)]
DELAYED_TENANT = "t-nimbus"
# The stream delivered one batch twice (day offset, window).
REPLAYED = (-10, 0)
FIXTURES = Path(__file__).resolve().parent / "fixtures"


def moment(day: date, seconds: float) -> datetime:
    return datetime.combine(day, time(0), tzinfo=timezone.utc) + timedelta(seconds=seconds)


def fields_for(rng: random.Random, tenant: str, event_type: str, staff: list[dict]) -> dict:
    actor, other = rng.choice(staff), rng.choice(staff)

    def tok(name: str, value: str) -> str:
        return tokens.tokenize(tenant, name, value)

    if event_type == "user.login":
        return {"actor_email": tok("actor_email", actor["email"]), "actor_ip": tok("actor_ip", actor["ip"]),
                "method": rng.choice(["password", "password", "sso", "token"]),
                "outcome": "failure" if rng.random() < 0.06 else "success"}
    if event_type == "user.password_change":
        return {"actor_email": tok("actor_email", actor["email"]), "actor_ip": tok("actor_ip", actor["ip"]),
                "initiated_by": rng.choice(["user", "user", "admin"])}
    if event_type == "invoice.paid":
        return {"invoice_id": f"inv-{rng.randrange(10**6):06d}", "amount_minor": rng.randrange(500, 250000),
                "currency": rng.choice(["EUR", "EUR", "USD", "GBP"]), "payer_email": tok("payer_email", actor["email"])}
    if event_type == "admin.role_grant":
        return {"actor_email": tok("actor_email", actor["email"]), "target_email": tok("target_email", other["email"]),
                "role": rng.choice(people.ROLES)}
    return {"actor_email": tok("actor_email", actor["email"]), "key_id": f"key-{rng.randrange(10**5):05d}",
            "scopes": rng.choice(people.SCOPES)}


def make_event(rng: random.Random, serial: int, tenant: str, when: datetime, staff: list[dict]) -> dict:
    event_type = rng.choices([name for name, _ in TYPES], weights=[weight for _, weight in TYPES])[0]
    return {"id": "evt_" + hashlib.sha1(f"seed:{serial}".encode()).hexdigest()[:24], "ts": format_ts(when),
            "tenant": tenant, "type": event_type, "source": SOURCES[event_type],
            "fields": fields_for(rng, tenant, event_type, staff)}


def build_batches(anchor: date) -> tuple[dict, list]:
    """The stream's batches, {"arrival": epoch seconds, "events": [...], "replay": bool}: the regular
    ones by the day they arrived, in arrival order, and the held-back uploads, which arrived last."""
    rng = random.Random(20260311)
    staff = {tenant: people.people(tenant) for tenant in people.TENANTS}
    for tenant, members in staff.items():
        tokens.tokenize_many(tenant, [("actor_email", person["email"]) for person in members]
                             + [("actor_ip", person["ip"]) for person in members])
    per_day = EVENTS // DAYS
    serial, regular, delayed = 0, {}, []
    for offset in range(-DAYS, 0):
        day = anchor + timedelta(days=offset)
        for window, (first_hour, last_hour, share) in enumerate(WINDOWS):
            events = []
            for tenant, (weight, _, _) in people.TENANTS.items():
                for _ in range(round(per_day * share * weight)):
                    serial += 1
                    seconds = rng.uniform(first_hour * 3600, last_hour * 3600 - 2)
                    events.append(make_event(rng, serial, tenant, moment(day, seconds), staff[tenant]))
            regular.setdefault(offset, []).append({"arrival": moment(day, last_hour * 3600 - 1).timestamp(),
                                                   "events": events, "replay": (offset, window) == REPLAYED})
    for happened, arrived in DELAYED:
        events = []
        for _ in range(14):
            serial += 1
            seconds = rng.uniform(9 * 3600, 15 * 3600)
            events.append(make_event(rng, serial, DELAYED_TENANT, moment(anchor + timedelta(days=happened), seconds),
                                     staff[DELAYED_TENANT]))
        delayed.append({"arrival": moment(anchor + timedelta(days=arrived), 86400 - 1 + len(delayed)).timestamp() - 5,
                        "events": events, "replay": False})
    return regular, delayed


def load_legacy_only(anchor: date) -> list[dict]:
    """The early partitions that exist only in the legacy bucket, in clear text as they were written."""
    loaded = []
    for path in sorted(FIXTURES.glob("legacy-*.jsonl")):
        events, filed = [], None
        for text in path.read_text().splitlines():
            if not text.strip():
                continue
            row = json.loads(text)
            day = anchor + timedelta(days=row.pop("offset_days"))
            row["ts"] = f"{day.isoformat()}T{row.pop('time')}"
            filed = anchor + timedelta(days=row.pop("filed_offset_days"))
            events.append(row)
        tenant = events[0]["tenant"]
        key = legacy.object_key(tenant, filed.isoformat(), 1)
        body = gzip.compress(b"".join(codec.line(event) for event in codec.order(events)), mtime=0)
        config.client("s3").put_object(Bucket=config.LEGACY_BUCKET, Key=key, Body=body)
        loaded.append({"tenant": tenant, "dt": filed.isoformat(), "events": len(events), "key": key})
    return loaded


def maintenance(anchor: date) -> list[dict]:
    """The maintenance operations this environment has seen since its data was written, oldest
    first, as al-ops requests. The seed component replays them after seeding. (The first vault
    backup is taken by the seeder itself.)"""
    return []


def feed(batches: list[dict], shard: str) -> tuple[int, int]:
    """Hand batches to the collector's code in order. Returns (events written, events quarantined)."""
    written = quarantined = 0
    for batch in batches:
        records = [{"seq": f"{int(batch['arrival']):012d}{index:08d}", "arrival": batch["arrival"], "event": item}
                   for index, item in enumerate(batch["events"])]
        for _ in range(2 if batch["replay"] else 1):
            summary = ingest.process([dict(record, event=dict(record["event"])) for record in records], shard=shard)
            written += sum(part["count"] for part in summary["parts"])
            quarantined += summary["quarantined"]
    return written, quarantined


def handle(event, context):
    event = event or {}
    existing = partition.get_marker("seed.json")
    if existing and not event.get("force"):
        return dict(json.loads(existing), seeded=False)
    anchor = date.fromisoformat(event["anchor"]) if event.get("anchor") else datetime.now(timezone.utc).date()
    regular, delayed = build_batches(anchor)
    # Days do not share partitions, so they are loaded side by side; each day's batches stay in order.
    with ThreadPoolExecutor(max_workers=8) as pool:
        totals = list(pool.map(lambda offset: feed(regular[offset], "shardId-seed"), sorted(regular)))
    totals.append(feed(delayed, "shardId-seed"))
    tokens.backup()
    manifest = {"anchor": anchor.isoformat(), "seeded_at": now_ts(), "days": DAYS, "tenants": sorted(people.TENANTS),
                "events_written": sum(written for written, _ in totals),
                "quarantined": sum(quarantined for _, quarantined in totals), "legacy_only": load_legacy_only(anchor),
                "maintenance": maintenance(anchor)}
    partition.put_marker("seed.json", json.dumps(manifest, indent=1).encode())
    return dict(manifest, seeded=True)
