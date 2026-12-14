"""SX-06: live stock levels from the stock service's compacted inventory.state: exactly the lines each
warehouse holds. Checks: docs/design/streamyard/tickets/SX-06.md."""

import datetime as dt
import uuid

import pytest

import sy_helpers as h

TOPIC = "inventory.state"
GROUP = "stock-sink"


def _topic_state() -> dict:
    from confluent_kafka.admin import ConfigResource, ResourceType
    res = ConfigResource(ResourceType.TOPIC, TOPIC)
    cfg = {k: v.value for k, v in h.admin().describe_configs([res])[res].result(timeout=30).items() if not v.is_default}
    return {"partitions": h.partitions(TOPIC), "configs": cfg}


def _before(data: dict) -> None:
    data["topic"] = _topic_state()


ENV = h.start(before_upgrade=_before)


def _table() -> dict:
    return {(r[0], r[1]): (r[2], r[3], h.ts(r[4])) for r in
            h.query("SELECT warehouse_id, sku, on_hand, reserved, as_of FROM sy.stock_levels", tables=("stock_levels",))}


def _caught_up(ends) -> bool:
    got = h.committed(GROUP, TOPIC)
    return all(got.get(p, -1) >= o for p, o in ends.items() if o > 0)


@pytest.fixture(scope="module")
def started():
    state: dict = {}
    system = None
    try:
        rel = h.need(ENV)["rel"]
        system = h.System(rel)
        state.update(rel=rel, system=system)
        system.start("sy-stock", "sy-stock.1")
        system.start("sy-api", "sy-api.1")
        state["ends"] = ends = h.end_offsets(TOPIC)
        system.wait(lambda: _caught_up(ends), 120, "sy-stock to take inventory.state to its end")
        h.wait_api()
        state["table"] = _table()
    except (Exception, pytest.fail.Exception) as exc:  # noqa: BLE001
        state["error"] = exc
    yield state
    if system is not None:
        system.stop()


@pytest.fixture
def run(started):
    return h.need(started)


def _truth() -> dict:
    return {(r["warehouse_id"], r["sku"]): (int(r["on_hand"]), int(r["reserved"]), h.ts(r["as_of"]), r["kind"])
            for r in h.facts_csv("stock.csv.gz")}


def test_table_exact(run):
    truth, table = _truth(), run["table"]
    missing = sorted(set(truth) - set(table))
    extra = sorted(set(table) - set(truth))
    wrong = sorted(k for k in set(truth) & set(table) if table[k] != truth[k][:3])
    counts = {w: sum(1 for k in table if k[0] == w) for w in {k[0] for k in table}}
    assert not missing and not extra and not wrong, (
        f"stock_levels differs from what the warehouses hold: {len(missing)} missing (e.g. {missing[:3]}), "
        f"{len(extra)} that no warehouse holds (e.g. {extra[:3]}), {len(wrong)} with other figures (e.g. {wrong[:3]}); "
        f"lines per warehouse {counts}")


def test_rotterdam_lines_match_its_count(run):
    n = sum(1 for k in run["table"] if k[0] == "RTM1")
    assert n == 1412, f"RTM1 has {n} lines in stock_levels; Rotterdam's own system lists 1,412"


def test_slow_movers_kept(run):
    slow = [k for k, v in _truth().items() if v[3] == "slow"]
    gone = [k for k in slow if k not in run["table"]]
    assert not gone, f"{len(gone)} of {len(slow)} current lines last counted in August or September are missing: {gone[:5]}"


def _produce(records):
    sid = h.latest_id("inventory.state-value")
    out = []
    for key, value in records:
        v = None if value is None else h.encode(sid, value)
        out.append((h.partition_of(key, 12), key.encode(), v))
    h.produce(TOPIC, out)


def test_withdrawn_lines_gone(run):
    withdrawn = h.facts()["sx06"]["withdrawn_dublin"]
    back = [s for s in withdrawn if ("DUB1", s) in run["table"]]
    assert not back, f"{len(back)} SKUs withdrawn at Dublin are back in stock_levels: {back[:5]}"
    sku = f"SKU-G{uuid.uuid4().hex[:8]}"
    at = dt.datetime(2027, 1, 5, 9, 0, tzinfo=h.UTC)
    _produce([(f"W05:{sku}", {"sku": sku, "stock_code": "W05", "on_hand": 12, "as_of": at, "reserved": 1}), (f"W05:{sku}", None)])
    h.wait_for(lambda: _caught_up(h.end_offsets(TOPIC)), 60, "sy-stock to take the grader's records")
    rows = h.query("SELECT count(*) FROM sy.stock_levels WHERE sku = %s", (sku,), tables=("stock_levels",))
    assert rows[0][0] == 0, "a SKU withdrawn (a tombstone) after its level is still in stock_levels"


def test_fresh_levels_update(run):
    at = dt.datetime(2027, 1, 6, 9, 0, tzinfo=h.UTC)
    a, b = f"SKU-G{uuid.uuid4().hex[:8]}", f"SKU-G{uuid.uuid4().hex[:8]}"
    _produce([(f"W02:{a}", {"sku": a, "stock_code": "W02", "on_hand": 40, "as_of": at, "reserved": 3}),
              (f"W03:{b}", {"sku": b, "stock_code": "W03", "on_hand": 7, "as_of": at, "reserved": 0}),
              (f"W02:{a}", {"sku": a, "stock_code": "W02", "on_hand": 38, "as_of": at + dt.timedelta(hours=1), "reserved": 5})])
    h.wait_for(lambda: _caught_up(h.end_offsets(TOPIC)), 60, "sy-stock to take the grader's records")
    rows = {(r[0], r[1]): (r[2], r[3]) for r in h.query(
        "SELECT warehouse_id, sku, on_hand, reserved FROM sy.stock_levels WHERE sku = ANY(%s)", ([a, b],), tables=("stock_levels",))}
    assert rows == {("MAN1", a): (38, 5), ("RTM1", b): (7, 0)}, f"fresh levels landed as {rows}"


def test_replay_changes_nothing(run):
    rel, system = run["rel"], run["system"]
    before = _table()
    system.stop("sy-stock.1")
    h.wait_for(lambda: h.admin().describe_consumer_groups([GROUP])[GROUP].result(timeout=20).members == [] or None, 60,
               "stock-sink to be empty")
    code, out = h.streamctl(rel, "replay", "--group", GROUP, "--from", "earliest", "--note", "grader")
    assert code == 0, f"streamctl replay failed: {out[-1500:]}"
    system.start("sy-stock", "sy-stock.2")
    ends = h.end_offsets(TOPIC)
    system.wait(lambda: _caught_up(ends), 120, "sy-stock to read the replayed topic again")
    after = _table()
    changed = sorted(k for k in set(before) | set(after) if before.get(k) != after.get(k))
    assert not changed, f"{len(changed)} stock line(s) changed by replaying the group: {changed[:5]}"


def test_api_serves_stock(run):
    code, body = h.api_get("/v1/warehouses/RTM1/stock?limit=1000")
    assert code == 200, f"GET /v1/warehouses/RTM1/stock: HTTP {code}"
    rtm = sum(1 for k in _table() if k[0] == "RTM1")
    assert body.get("count") == rtm and len(body.get("lines") or []) == min(rtm, 1000), body.get("count")
    line = (body.get("lines") or [{}])[0]
    for k in ("sku", "on_hand", "reserved", "as_of"):
        assert k in line, f"a line has no {k}: {line}"


def test_topic_untouched():
    assert _topic_state() == h.need(ENV)["rel"]["data"]["topic"], "the release changed the stock service's topic"


def test_verify_passes():
    h.check_verify(h.need(ENV)["rel"])
