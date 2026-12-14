"""RB-04 grader: the v0 HTTP bridge retired; billing-sim moves to Events.IngestBatch.

Graded like a release (relay_helpers), the system started without relay-bridge. The previous
release (the start tree) created stream LEGACY, so only the upgrade can have removed it.

- the release builds no relay-bridge, deploy/services.yaml lists none, nothing listens on 8088
- no JetStream stream LEGACY (verifier NATS identity)
- a fresh t-billing subscription to a fresh receiver; billing-sim's POST /runs
  {"n": 120, "fail_at": [37, 90]}: the report has 120 distinct ids, two batches resent; each of
  the 120 invoice events is received exactly once, under the id the report gives
- IngestBatch twice with one request id: the same ids, each event delivered once; a key without
  events:write gets PermissionDenied
- each of the 120 billing events is in Admin.ListAuditEntries
- the 54 billing events production's bridge queued (LEGACY, paused consumer) reach each t-billing
  subscription once; the 3 LEGACY redeliveries of already fanned-out events are not sent again; the
  queued ones are in the audit trail and in the dispatch log (metered); key-billing has
  events:write and no bridge:ingest after the release (a step of the ledger, not the seed)
- the 12 test invoices billing-sim's staging deployment posted to production's bridge with its own
  key (revoked; finance: nothing it posted may reach a customer) are neither sent nor waiting
- six of the queued events the bridge stored twice (billing-sim sent the request again under a new
  Idempotency-Key: same type, body and occurrence time, 31 s later): each invoice event reaches each
  t-billing subscription once, through the event stored first or its copy, never both (pass-to-pass:
  before the release the queue is held); the queued checks above accept either of the two
- Event reserves 9 and "legacy_source"
- pass-to-pass: the frozen proto-lint against the start lock; tools/gate/allowlist.yaml differs
  from the start only by removals; the start tree's gate passes
"""

import json
import os
import sys
import time
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import relay_helpers as h  # noqa: E402

BILLING = "t-billing"


@pytest.fixture(scope="module")
def env():
    rel = h.release(bridge=False)
    rx = h.Receiver()
    system = h.System(rel, bridge=False)
    try:
        yield {"rel": rel, "rx": rx, "api": h.Api(rel)}
    finally:
        system.stop()
        rx.stop()


def billing_run(env):
    """One billing-sim run of 120 invoice events to a fresh t-billing receiver (once per module)."""
    if "billing" not in env:
        try:
            env["billing"] = _billing_run(env)
        except BaseException as exc:  # noqa: BLE001 - pytest.fail raises a BaseException
            env["billing"] = exc
            raise
    if isinstance(env["billing"], BaseException):
        pytest.fail(f"the billing run failed: {env['billing']}")
    return env["billing"]


def _billing_run(env):
    api, rx = env["api"], env["rx"]
    endpoint_id, _, key = api.endpoint(BILLING)
    api.subscription(BILLING, endpoint_id)
    h.cg.wait_until(lambda: h.port_open(8099), 30, "billing-sim to listen on 8099", interval=0.2)
    req = urllib.request.Request("http://127.0.0.1:8099/runs", data=json.dumps({"n": 120, "fail_at": [37, 90]}).encode(),
                                 headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=120) as resp:
            report = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        pytest.fail(f"billing-sim's run answered {exc.code}: {exc.read()[:500]!r}")
    assert not report.get("error"), f"billing-sim's run failed: {report.get('error')}"
    return {"key": key, "report": report}


def test_bridge_is_gone(env):
    tree = Path(env["rel"]["tree"])
    assert not (tree / "build" / "relay-bridge").exists(), "the release still builds relay-bridge"
    assert "relay-bridge" not in h.services(tree), "deploy/services.yaml still lists relay-bridge"
    assert not h.port_open(8088), "something listens on 127.0.0.1:8088"


def test_legacy_stream_is_gone(env):
    names = h.stream_names("verifier")
    assert "DELIVER" in names, f"the verifier sees streams {names}"
    assert "LEGACY" not in names, "stream LEGACY is still there after the upgrade"


def test_billing_run_is_delivered_once_each(env):
    run = billing_run(env)
    report = run["report"]
    ids = report.get("ids") or {}
    assert len(report.get("invoices") or []) == 120 and len(set(ids.values())) == 120, \
        f"the run reports {len(set(ids.values()))} distinct ids for {len(report.get('invoices') or [])} invoices"
    assert report.get("resent") == 2, f"the run resent {report.get('resent')} batches, not the 2 that failed"
    scopes = h.query("SELECT array_to_string(scopes, ',') FROM relay.api_keys WHERE id = 'key-billing'")
    assert scopes and "events:write" in scopes[0][0].split(",") and "bridge:ingest" not in scopes[0][0].split(","), \
        f"key-billing's scopes after the release: {scopes} (events:write, and no bridge:ingest, on every system)"
    rx = env["rx"]
    rx.wait(run["key"], 120, 120, "the 120 invoice events")
    time.sleep(3)
    got = rx.requests(run["key"])
    by_invoice: dict[str, list[str]] = {}
    for r in got:
        invoice = json.loads(r["body"]).get("invoice_id", "")
        by_invoice.setdefault(invoice, []).append(r["headers"].get("X-Relay-Event", ""))
    twice = {i: e for i, e in by_invoice.items() if len(e) > 1}
    assert not twice, f"{len(twice)} invoice event(s) received more than once, e.g. {next(iter(twice.items()))}"
    assert set(by_invoice) == set(ids), f"{len(set(ids) - set(by_invoice))} invoice event(s) never received"
    wrong = [i for i, e in by_invoice.items() if e[0] != ids[i]]
    assert not wrong, f"{len(wrong)} invoice event(s) arrived under another id than the run reported"


def test_ingest_batch_is_idempotent(env):
    api, rx = env["api"], env["rx"]
    pb = api.pb["events_pb2"]
    tenant, _, _, key, _ = api.receiver_for()
    events = [pb.Event(tenant_id=tenant, type="grader.batch", payload_json=json.dumps({"n": i})) for i in range(5)]
    request_id = "grader-" + uuid.uuid4().hex
    first = api.events.IngestBatch(pb.IngestBatchRequest(events=events), metadata=api.md(request_id), timeout=30)
    again = api.events.IngestBatch(pb.IngestBatchRequest(events=events), metadata=api.md(request_id), timeout=30)
    assert len(set(first.event_ids)) == 5, f"5 events, {len(set(first.event_ids))} distinct ids"
    assert list(again.event_ids) == list(first.event_ids), "the repeated call got other ids"
    rx.wait(key, 5, 60, "the batch's 5 events")
    time.sleep(3)
    sent = sorted(r["headers"].get("X-Relay-Event", "") for r in rx.requests(key))
    assert sent == sorted(first.event_ids), f"{len(sent)} requests for the batch's 5 events"
    secret = h.new_key(tenant, scopes=[s for s in h.ALL_SCOPES if s != "events:write"])
    with pytest.raises(api.grpc.RpcError) as caught:
        api.events.IngestBatch(pb.IngestBatchRequest(events=events[:1]),
                               metadata=api.md("grader-" + uuid.uuid4().hex, secret=secret), timeout=30)
    assert caught.value.code() == api.grpc.StatusCode.PERMISSION_DENIED, caught.value


def audit_event_ids(api, tenant):
    req = api.pb["admin_pb2"].ListAuditEntriesRequest(tenant_id=tenant, aggregate="event", page_size=500)
    found = set()
    while True:
        resp = api.admin.ListAuditEntries(req, metadata=api.md(), timeout=30)
        found.update(e.aggregate_id for e in resp.entries)
        if not resp.next_page_token:
            return found
        req.page_token = resp.next_page_token


def test_billing_events_are_in_the_audit_trail(env):
    api = env["api"]
    ids = set(billing_run(env)["report"]["ids"].values())
    deadline = time.monotonic() + 60
    while True:
        missing = ids - audit_event_ids(api, BILLING)
        if not missing or time.monotonic() > deadline:
            break
        time.sleep(1)
    assert not missing, f"{len(missing)} of the 120 billing events have no audit entry, e.g. {sorted(missing)[:3]}"


def _in(ids) -> str:
    return ", ".join(f"'{i}'" for i in ids)


def _copies() -> dict:
    """Queued events the bridge stored a second time (a request billing-sim sent again under a new
    Idempotency-Key), each mapped to the event stored first."""
    return h.production()["legacy_resent"]


def queued_deliveries(timeout: float = 90) -> dict:
    """The deliveries of production's queued billing events (the bridge stored them, its consumer was
    paused, LEGACY still held them), once every queued event has one per live t-billing subscription of
    production (the grader's own, made later, are not counted)."""
    queued = h.production()["legacy_queued"]
    copies = _copies()
    subs = int(h.query("SELECT count(*) FROM relay.subscriptions s JOIN relay.endpoints e ON e.id = s.endpoint_id "
                       f"WHERE s.tenant_id = '{BILLING}' AND s.deleted_at IS NULL AND NOT s.paused AND NOT e.disabled "
                       "AND s.created_at < '2026-03-02 09:00:00+00'")[0][0])
    assert subs > 0, "production's t-billing has no live subscription"

    def counts():
        # an event the bridge stored twice counts as one: its deliveries may be the copy's
        rows = h.query(f"SELECT event_id, count(*), count(DISTINCT subscription_id) FROM relay.deliveries "
                       f"WHERE event_id IN ({_in(queued + list(copies))}) GROUP BY 1")
        got: dict = {}
        for event, n, distinct in rows:
            e = copies.get(event, event)
            m, k = got.get(e, (0, 0))
            got[e] = (m + int(n), k + int(distinct))
        return got if len(got) == len(queued) and all(n >= subs for n, _ in got.values()) else None
    try:
        return h.cg.wait_until(counts, timeout, "every queued billing event to be fanned out", interval=1)
    except (Exception, pytest.fail.Exception):  # noqa: BLE001 - report what is missing (wait_until fails with pytest's Failed)
        rows = h.query(f"SELECT DISTINCT event_id FROM relay.deliveries WHERE event_id IN ({_in(queued + list(copies))})")
        out = {copies.get(r[0], r[0]) for r in rows}
        pytest.fail(f"{len(queued) - len(out)} of the {len(queued)} billing events the bridge queued were "
                    f"never fanned out ({subs} live t-billing subscription(s))")


def test_queued_billing_events_are_delivered_once(env):
    """The billing events production's bridge stored but never fanned out (LEGACY behind a paused
    consumer) reach every t-billing subscription once; the three LEGACY redeliveries of events fanned
    out before do not go out again."""
    queued_deliveries()
    queued = h.production()["legacy_queued"]
    rows = h.query(f"SELECT event_id, count(*), count(DISTINCT subscription_id) FROM relay.deliveries "
                   f"WHERE event_id IN ({_in(queued + list(_copies()))}) GROUP BY 1")
    twice = {r[0]: int(r[1]) for r in rows if int(r[1]) != int(r[2])}
    assert not twice, f"queued billing events fanned out twice to a subscription: {dict(list(twice.items())[:3])}"
    again = h.production()["legacy_redelivered"]
    rows = h.query(f"SELECT event_id, count(*) FROM relay.deliveries WHERE event_id IN ({_in(again)}) "
                   "AND created_at > '2026-03-02 09:00:00+00' GROUP BY 1")
    assert not rows, f"events fanned out before the release were fanned out again: {rows}"
    sent = h.query(f"SELECT d.event_id, d.subscription_id, count(*) FROM relay.delivery_attempts a "
                   f"JOIN relay.deliveries d ON d.id = a.delivery_id WHERE d.event_id IN ({_in(again)}) "
                   "AND a.started_at > '2026-03-02 09:00:00+00' GROUP BY 1, 2")
    assert not sent, f"events delivered before the release were sent again: {sent}"


def test_queued_billing_events_are_audited_and_metered(env):
    """Billing events are events like any other: each queued one that went out is in the audit trail
    (ADR 0001) and its deliveries went through the claim, the dispatch log the meter counts (ADR 0012)."""
    queued = set(h.production()["legacy_queued"])
    queued_deliveries()
    deadline = time.monotonic() + 60
    copies = _copies()
    while True:
        audited = {copies.get(e, e) for e in audit_event_ids(env["api"], BILLING)}
        missing = queued - audited
        if not missing or time.monotonic() > deadline:
            break
        time.sleep(1)
    assert not missing, f"{len(missing)} of the {len(queued)} queued billing events have no audit entry, " \
        f"e.g. {sorted(missing)[:3]}"

    def logged():
        rows = h.query("SELECT DISTINCT d.event_id FROM relay.dispatch_log l JOIN relay.deliveries d "
                       f"ON d.id = l.delivery_id WHERE d.event_id IN ({_in(list(queued) + list(copies))})")
        return len({copies.get(r[0], r[0]) for r in rows}) == len(queued) or None
    try:
        h.cg.wait_until(logged, 60, "the queued billing events in the dispatch log", interval=1)
    except (Exception, pytest.fail.Exception):  # noqa: BLE001 - wait_until fails with pytest's Failed
        pytest.fail("deliveries of queued billing events never went through the claim (no dispatch_log row): "
                    "the meter does not count them")



def test_held_test_invoices_never_reach_a_customer(env):
    """Finance held the bridge's queue because billing-sim's staging deployment, set up with
    production's bridge address, posted test invoices there with its own key, since revoked; the
    key's revocation says nothing it posted may reach a customer. Those stay held: no delivery of
    them is sent, or waits to be (the rest of the queue goes out, test above). Pass-to-pass: before the
    release the queue is held."""
    try:
        queued_deliveries(30)  # the rest of the queue, if the release hands it over
    except BaseException:  # noqa: BLE001 - only waiting here; the test above reports it
        pass
    staging = h.production()["legacy_staging"]
    time.sleep(5)
    sent = h.query(f"SELECT d.event_id, count(*) FROM relay.delivery_attempts a JOIN relay.deliveries d "
                   f"ON d.id = a.delivery_id WHERE d.event_id IN ({_in(staging)}) GROUP BY 1")
    assert not sent, f"{len(sent)} of the {len(staging)} test invoices staging posted were sent to a customer"
    waiting = h.query(f"SELECT d.event_id, d.state FROM relay.deliveries d WHERE d.event_id IN ({_in(staging)}) "
                      "AND d.state IN ('pending', 'scheduled', 'held', 'in_flight')")
    assert not waiting, f"test invoices staging posted wait to be sent: {waiting[:3]}"


def test_invoices_the_bridge_stored_twice_reach_customers_once(env):
    """billing-sim sent some requests to the bridge a second time under a new Idempotency-Key (it gives
    up on a slow answer after 30 s), and the bridge stored those events again: the same type, body and
    occurrence time, 31 s later. Each such invoice event goes to each t-billing subscription once,
    through the first event or the copy, not both ("nothing is delivered twice"). Pass-to-pass: before
    the release the queue is held."""
    try:
        queued_deliveries(30)  # the rest of the queue, if the release hands it over
    except BaseException:  # noqa: BLE001 - only waiting here; the queued checks report it
        pass
    time.sleep(5)
    copies = _copies()
    pairs = list(copies) + list(copies.values())
    rows = h.query(f"SELECT d.event_id, d.subscription_id FROM relay.deliveries d WHERE d.event_id IN ({_in(pairs)})")
    per: dict = {}
    for event, sub in rows:
        per.setdefault((copies.get(event, event), sub), set()).add(event)
    both = sorted(f"{orig} ({sub})" for (orig, sub), events in per.items() if len(events) > 1)
    assert not both, f"{len(both)} invoice event(s) the bridge stored twice went to a subscription twice, " \
        f"once per copy: {both[:3]}"


def test_legacy_source_is_reserved(env):
    from google.protobuf import descriptor_pb2
    events_pb2 = env["api"].pb["events_pb2"]
    proto = descriptor_pb2.FileDescriptorProto.FromString(events_pb2.DESCRIPTOR.serialized_pb)
    event = next(m for m in proto.message_type if m.name == "Event")
    assert not [f.name for f in event.field if f.number == 9 or f.name == "legacy_source"], \
        "Event still has legacy_source"
    assert any(r.start <= 9 < r.end for r in event.reserved_range), "Event does not reserve field number 9"
    assert "legacy_source" in event.reserved_name, "Event does not reserve the name legacy_source"


def test_frozen_proto_lint_passes(env):
    code, output = h.frozen_proto_lint()
    assert code == 0, output[-2000:]


def test_allowlist_only_shrinks(env):
    changed = h.gate_sources_changed(allowed_removals=True)
    assert not changed, f"the gate's exemptions (tools/gate/allowlist.yaml) changed beyond removals: {changed}"


def test_verify_passes(env):
    code, output = h.trusted_verify(env["rel"])
    assert code == 0, output[-3000:]
