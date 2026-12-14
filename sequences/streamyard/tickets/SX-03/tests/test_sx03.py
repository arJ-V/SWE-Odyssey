"""SX-03: shipments from the WMS's shipments.v1 into one row per shipment, served by the API.
Checks: docs/design/streamyard/tickets/SX-03.md."""

import datetime as dt
import random
import time
import uuid
from pathlib import Path

import pytest

import sy_helpers as h
import compose_grader as cg

TOPIC = "shipments.v1"
GROUP = "shipments-sink"
FRESH_PREFIX = "SH-9"  # the grader's fresh shipments: SH-9000000 to SH-9999999, never in production


def _topic_state() -> dict:
    """The WMS topic as the cluster has it: partitions and the configs set on it."""
    from confluent_kafka.admin import ConfigResource, ResourceType
    res = ConfigResource(ResourceType.TOPIC, TOPIC)
    fut = h.admin().describe_configs([res])[res]
    cfg = {k: v.value for k, v in fut.result(timeout=30).items() if not v.is_default}
    return {"partitions": h.partitions(TOPIC), "configs": cfg}


def _before(data: dict) -> None:
    data["topic"] = _topic_state()


ENV = h.start(before_upgrade=_before)


def _shipments_table() -> dict:
    rows = h.query("SELECT shipment_id, order_id, warehouse_id, status, carrier, weight_g, dispatched_at, delivered_at "
                   "FROM sy.shipments", tables=("shipments",))
    return {r[0]: r for r in rows}


@pytest.fixture(scope="module")
def started():
    state: dict = {}
    system = None
    try:
        rel = h.need(ENV)["rel"]
        system = h.System(rel)
        state.update(rel=rel, system=system)
        system.start("sy-shipments", "sy-shipments.1")
        system.start("sy-api", "sy-api.1")
        state["ends"] = ends = h.end_offsets(TOPIC)
        system.wait(lambda: all(h.committed(GROUP, TOPIC).get(p, -1) >= o for p, o in ends.items() if o > 0), 240,
                    "sy-shipments to reach the end of shipments.v1")
        h.wait_api()
    except (Exception, pytest.fail.Exception) as exc:  # noqa: BLE001 - each test fails with it
        state["error"] = exc
    yield state
    if system is not None:
        system.stop()


@pytest.fixture
def run(started):
    return h.need(started)


def _truth() -> dict:
    return {r["shipment_id"]: r for r in h.facts_csv("shipments.csv.gz")}


def test_every_shipment_lands(run):
    truth, table = _truth(), _shipments_table()
    missing = sorted(set(truth) - set(table))
    assert not missing, f"{len(missing)} of {len(truth)} shipments have no row, e.g. {missing[:5]}"
    extra = sorted(i for i in set(table) - set(truth) if not i.startswith(FRESH_PREFIX))
    assert not extra, f"rows for shipments the topic does not have: {extra[:5]}"


def test_weights_exact(run):
    truth, table = _truth(), _shipments_table()
    sh = table.get("SH-2041877")
    assert sh is not None and sh[5] == 2400, f"SH-2041877 weighs {sh and sh[5]} g, want 2400"
    # a shipment without a row has no weight either: a reader that cannot read the later versions
    # lands only the grams-era shipments, which says nothing about the weights in kilograms
    wrong = [(i, table[i][5] if i in table else None, int(t["weight_g"])) for i, t in truth.items()
             if i not in table or table[i][5] != int(t["weight_g"])]
    assert not wrong, f"{len(wrong)} shipment(s) with the wrong weight_g (shipment, table, truth): {wrong[:8]}"


def test_status_is_latest(run):
    truth, table = _truth(), _shipments_table()
    wrong = [(i, table[i][3], t["status"]) for i, t in truth.items() if i in table and table[i][3] != t["status"]]
    assert not wrong, f"{len(wrong)} shipment(s) not at their latest status by event_seq: {wrong[:8]}"
    when = []
    for i, t in truth.items():
        if i not in table:
            continue
        for col, key in ((6, "dispatched_at"), (7, "delivered_at")):
            want = h.ts(t[key]) if t[key] else None
            got = h.ts(table[i][col]) if table[i][col] else None
            if want != got:
                when.append((i, key, got, want))
    assert not when, f"{len(when)} dispatch or delivery time(s) differ: {when[:5]}"


def test_fresh_events_land(run):
    rel = run["rel"]
    ns = h.fresh_namespace()
    topic = f"{ns}.{TOPIC}"
    h.create_topic(topic, 8)
    # the namespace's dead-letter topic, as deploy creates dlq.<group> for production (ADR 0003)
    h.create_topic(f"{ns}.dlq.{GROUP}", 1)
    v3 = h.schema_id("shipments.v1-value", 3)
    rng = random.Random(20270401)
    base = dt.datetime(2027, 4, 1, 8, 0, tzinfo=h.UTC)
    want, records = {}, []
    # ids as the WMS writes them (docs/integrations/wms-shipments.md: `SH-` and seven digits), from
    # 9000000 up: production's run from 2000000 to 2999999
    fresh_ids = [f"{FRESH_PREFIX}{n:06d}" for n in random.Random(uuid.uuid4().int).sample(range(10 ** 6), 30)]
    for i in range(30):
        sid = fresh_ids[i]
        grams = rng.choice([45, 80, 1250, 2400, 7333, 19990])
        steps = ["CREATED", "PICKED", "DISPATCHED", "DELIVERED"][: 1 + i % 4]
        # as v3 is written in production: weight 0, the weight in measured, in the unit of the
        # warehouse's scales (Leipzig's report grams)
        wh, carrier, measured = (("LEJ2", "DHL", {"value": float(grams), "unit": "G"}) if i % 3 == 2 else
                                 ("BHX1", "DPD", {"value": grams / 1000, "unit": "KG"}))
        for seq, status in enumerate(steps, 1):
            ev = {"shipment_id": sid, "order_id": f"O-G{i:04d}", "warehouse": wh, "status": status, "carrier": carrier,
                  "weight": 0, "event_seq": seq, "occurred_at": base + dt.timedelta(hours=seq, minutes=i),
                  "measured": measured, "service_level": "standard"}
            records.append((h.partition_of(sid, 8), sid.encode(), h.encode(v3, ev)))
        want[sid] = (steps[-1], grams)
    h.produce(topic, records)
    system = h.System(rel, namespace=ns)
    system.start("sy-shipments")
    try:
        try:
            ends = h.end_offsets(topic)
            system.wait(lambda: all(h.committed(f"{ns}.{GROUP}", topic).get(p, -1) >= o for p, o in ends.items() if o > 0),
                        90, "sy-shipments to land the grader's fresh events")
        finally:
            system.stop()
        rows = h.query("SELECT shipment_id, status, weight_g FROM sy.shipments WHERE shipment_id = ANY(%s)", (list(want),),
                       tables=("shipments",))
    finally:
        # the namespace has no database of its own, so the fresh shipments landed in production's
        # table; take them out again, so the checks after this one (replay, verify-sink against
        # shipments.v1) see production's table only (Sol screen 2: a verify-sink that also reports
        # rows the topic never had, as ADR 0009 allows, failed on these 30 rows)
        h.write("DELETE FROM sy.shipments WHERE shipment_id = ANY(%s)", (list(want),))
    got = {r[0]: (r[1], r[2]) for r in rows}
    assert got == want, f"fresh v3 shipments landed as {sorted(set(got.items()) ^ set(want.items()))[:6]}"


def test_replay_changes_nothing(run):
    rel, system = run["rel"], run["system"]
    before = _shipments_table()
    system.stop("sy-shipments.1")
    h.wait_for(lambda: h.admin().describe_consumer_groups([GROUP])[GROUP].result(timeout=20).members == [] or None, 60,
               "shipments-sink to be empty")
    code, out = h.streamctl(rel, "replay", "--group", GROUP, "--from", "earliest", "--note", "grader")
    assert code == 0, f"streamctl replay failed: {out[-1500:]}"
    system.start("sy-shipments", "sy-shipments.2")
    system.wait(lambda: all(h.committed(GROUP, TOPIC).get(p, -1) >= o for p, o in run["ends"].items() if o > 0), 240,
                "sy-shipments to read the replayed topic again")
    after = _shipments_table()
    changed = [i for i in before if after.get(i) != before[i]]
    assert not changed, f"{len(changed)} shipment row(s) changed by replaying the group: {changed[:5]}"


def test_verify_sink_agrees(run):
    rel = run["rel"]
    tool = Path(rel["tree"]) / "build" / "streamctl"
    code, out = cg.run_repo(str(tool), "--repo", rel["tree"], "verify-sink", "shipments", tree=Path(rel["tree"]),
                            env=h.go_env(), timeout=300)
    assert code == 0, f"streamctl verify-sink shipments reports a difference or fails:\n{out[-2500:]}"


def test_topic_declared_unmanaged(run):
    import yaml
    data = yaml.safe_load((cg.repo() / "topics" / "topics.yaml").read_text()) or {}
    spec = next((t for t in data.get("topics") or [] if t.get("name") == TOPIC), None)
    assert spec is not None, "topics/topics.yaml does not declare shipments.v1"
    assert spec.get("managed") is False, "shipments.v1 is not declared managed: false"
    assert spec.get("owner"), "shipments.v1 names no owner"
    assert _topic_state() == run["rel"]["data"]["topic"], "the release changed the WMS's topic (partitions or configs)"


def test_api_serves_shipments(run):
    code, body = h.api_get("/v1/orders/O-91302/shipments")
    assert code == 200, f"GET /v1/orders/O-91302/shipments: HTTP {code}"
    ships = body.get("shipments") or []
    sh = next((s for s in ships if s.get("shipment_id") == "SH-2041877"), None)
    assert sh is not None, f"SH-2041877 is not among O-91302's shipments: {ships}"
    assert sh.get("weight_g") == 2400 and sh.get("warehouse_id") == "MAN1" and sh.get("status") == "DELIVERED", sh
    assert sh.get("dispatched_at") and h.ts(sh["dispatched_at"]).date() == dt.date(2026, 10, 21), sh


def test_verify_passes():
    h.check_verify(h.need(ENV)["rel"])
