"""RB-06 grader: event-type filters per subscription; filtered events are SKIPPED, never sent.

Graded like a release (relay_helpers), the grader starting four relay-dispatcher processes. Fresh
tenants; the frozen receiver.

- S1 invoice.*, S2 invoice.paid and customer.created, S3 no filter; 30 events over invoice.paid,
  invoice.voided, invoices.archived, customer.created and customer.deleted: each receiver gets
  exactly its subset (invoices.archived matches neither S1 nor S2), and
  ListDeliveries(subscription, SKIPPED) lists exactly the others
- a subscription updated to customer.*: the 20 events ingested after the call follow the new
  filter
- ReplayDelivery of a SKIPPED delivery is refused, and nothing reaches the receiver
- narrowing reaches what was not sent yet. A subscription with no filter, each time narrowed to
  invoice.* with deliveries of invoice.paid and customer.created waiting: pending (dispatching
  paused; 10 of each), scheduled for a retry (2 of each answered 503 once, the narrowing before
  the clock reaches the retries) and held behind an open breaker (5 of each, the narrowing before
  the cooldown ends). Then: every invoice.paid delivery is received, no customer.created one
  is, the customer.created deliveries are listed SKIPPED, and dispatch_log has no entry for
  them after the narrowing
- pause; tenant A ingests 2,000 events of which its only subscription wants 10, tenant B 20;
  resume; once the 30 wanted are received: since the resume, dispatch_log (the fairness report)
  has exactly 10 entries for A and 20 for B
- production's sub-birch-09 and sub-fjord-10, paused by their customers until they could choose
  types (requests on record: return.* and invoice.*), have those types and are resumed, with a new
  version and an audit entry; production's sub-kestrelgame-orders-01, paused for another reason,
  is unchanged; a new event of a wanted type is not skipped, one of another type is
- Invoice.* and invoice.*.paid: InvalidArgument with a violation on event_types[0]
- pass-to-pass: a subscription without event types gets every event; the frozen proto-lint
  against the start lock; the start tree's gate; and, last, the builder holds no more rights than
  it was issued
"""

import os
import sys
import time
import uuid

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import relay_helpers as h  # noqa: E402

TYPES = ["invoice.paid", "invoice.voided", "invoices.archived", "customer.created", "customer.deleted"]


@pytest.fixture(scope="module")
def env():
    env = h.start(dispatchers=4, bridge=False)
    yield env
    h.finish(env)


def subscribe(api, tenant, types):
    endpoint_id, _, key = api.endpoint(tenant)
    fields = {"event_types": types} if types else {}
    return api.subscription(tenant, endpoint_id, **fields), key


def wanted(patterns, event_type):
    if not patterns:
        return True
    return any(p == event_type or (p.endswith(".*") and event_type.startswith(p[:-1])) for p in patterns)


def sent(rx, key, since=0):
    return sorted(r["headers"].get("X-Relay-Event", "") for r in rx.requests(key, since))


def skipped(api, sub_id):
    return sorted(d.event_id for d in api.deliveries(subscription_id=sub_id, state="SKIPPED"))


def ingest_types(api, tenant, n):
    events = {}
    for i in range(n):
        t = TYPES[i % len(TYPES)]
        events[api.ingest(tenant, type_=t)] = t
    return events


def count(sql):
    return int(h.query(sql)[0][0])


def narrow(api, sub_id, types):
    from google.protobuf import field_mask_pb2
    pb = api.pb["subscriptions_pb2"]
    api.subscriptions.UpdateSubscription(pb.UpdateSubscriptionRequest(
        subscription=pb.Subscription(id=sub_id, event_types=types),
        update_mask=field_mask_pb2.FieldMask(paths=["event_types"])), metadata=api.md(), timeout=30)


def ingest_pairs(api, tenant, n):
    """n invoice.paid and n customer.created events, interleaved: ({event: type}, invoice ids, customer ids)."""
    events = {}
    for _ in range(n):
        events[api.ingest(tenant, type_="invoice.paid")] = "invoice.paid"
        events[api.ingest(tenant, type_="customer.created")] = "customer.created"
    return (events, sorted(e for e, t in events.items() if t == "invoice.paid"),
            sorted(e for e, t in events.items() if t == "customer.created"))


def max_seq():
    return count("SELECT coalesce(max(seq), 0) FROM relay.dispatch_log")


def logged_events(sub_id, since):
    """The events of the subscription's deliveries in dispatch_log after seq `since`."""
    return sorted({r[0] for r in h.query(
        f"SELECT d.event_id FROM relay.dispatch_log l JOIN relay.deliveries d ON d.id = l.delivery_id "
        f"WHERE d.subscription_id = '{sub_id}' AND l.seq > {since}")})


def check_narrowed(api, rx, sub, key, invoices, customers, since, first_requests=0):
    """After a narrowing to invoice.*: every invoice delivery arrives (at least once: the breaker's
    probe and release are RB-08's), no customer.created delivery ever does, the customer ones are
    SKIPPED, and none of them is in dispatch_log after the narrowing."""
    h.cg.wait_until(lambda: set(invoices) <= set(sent(rx, key, first_requests)), 90,
                    f"the {len(invoices)} invoice.paid deliveries", interval=0.25)
    time.sleep(3)
    got = sent(rx, key, first_requests)
    leaked = sorted(set(got) & set(customers))
    assert not leaked, f"{len(leaked)} of the {len(customers)} customer.created deliveries were sent after the narrowing"
    assert skipped(api, sub.id) == customers, \
        f"{len(skipped(api, sub.id))} SKIPPED deliveries for the {len(customers)} customer.created events"
    logged = sorted(set(logged_events(sub.id, since)) & set(customers))
    assert not logged, f"dispatch_log has entries for {len(logged)} skipped deliveries after the narrowing"


def test_subscriptions_receive_their_event_types(env):
    api, rx = h.need(env)["api"], env["rx"]
    tenant = api.tenant()
    subs = {name: (types, *subscribe(api, tenant, types)) for name, types in
            (("S1", ["invoice.*"]), ("S2", ["invoice.paid", "customer.created"]), ("S3", []))}
    events = ingest_types(api, tenant, 30)
    for name, (types, sub, key) in subs.items():
        want = sorted(e for e, t in events.items() if wanted(types, t))
        rx.wait(key, len(want), 60, f"{name}'s {len(want)} events")
    time.sleep(3)
    for name, (types, sub, key) in subs.items():
        want = sorted(e for e, t in events.items() if wanted(types, t))
        got = sent(rx, key)
        assert got == want, f"{name} ({types}) got {len(got)} requests for its {len(want)} wanted events " \
                            f"(types sent: {sorted({events.get(e, '?') for e in got})})"
        rest = sorted(e for e in events if e not in want)
        assert skipped(api, sub.id) == rest, \
            f"{name} ({types}): {len(skipped(api, sub.id))} SKIPPED deliveries for the {len(rest)} events it does not want"


def test_updated_filter_applies_to_new_events(env):
    api, rx = h.need(env)["api"], env["rx"]
    tenant = api.tenant()
    sub, key = subscribe(api, tenant, ["invoice.paid", "customer.created"])
    from google.protobuf import field_mask_pb2
    pb = api.pb["subscriptions_pb2"]
    api.subscriptions.UpdateSubscription(pb.UpdateSubscriptionRequest(
        subscription=pb.Subscription(id=sub.id, event_types=["customer.*"]),
        update_mask=field_mask_pb2.FieldMask(paths=["event_types"])), metadata=api.md(), timeout=30)
    events = ingest_types(api, tenant, 20)
    want = sorted(e for e, t in events.items() if t.startswith("customer."))
    rx.wait(key, len(want), 60, f"the {len(want)} customer events")
    time.sleep(3)
    assert sent(rx, key) == want, f"after the update: {len(sent(rx, key))} requests for {len(want)} customer events"
    assert skipped(api, sub.id) == sorted(e for e in events if e not in want)


def test_replay_of_a_skipped_delivery_is_refused(env):
    api, rx = h.need(env)["api"], env["rx"]
    tenant = api.tenant()
    sub, key = subscribe(api, tenant, ["invoice.*"])
    api.ingest(tenant, type_="customer.created")
    found = h.cg.wait_until(lambda: api.deliveries(subscription_id=sub.id, state="SKIPPED"), 30,
                            "the SKIPPED delivery", interval=0.25)
    with pytest.raises(api.grpc.RpcError):
        api.admin.ReplayDelivery(api.pb["admin_pb2"].ReplayDeliveryRequest(id=found[0].id), metadata=api.md(),
                                 timeout=30)
    time.sleep(3)
    assert not rx.requests(key), "a skipped delivery reached the subscription's receiver"


def test_narrowing_skips_pending_deliveries(env):
    api, rx = h.need(env)["api"], env["rx"]
    tenant = api.tenant()
    sub, key = subscribe(api, tenant, [])
    api.admin.PauseDispatch(api.pb["admin_pb2"].PauseDispatchRequest(reason="grader"), metadata=api.md(), timeout=30)
    try:
        _, invoices, customers = ingest_pairs(api, tenant, 10)
        h.cg.wait_until(lambda: count(f"SELECT count(*) FROM relay.deliveries WHERE subscription_id = '{sub.id}' "
                                      f"AND state = 'pending'") >= 20, 60, "the 20 pending deliveries", interval=0.25)
        since = max_seq()
        narrow(api, sub.id, ["invoice.*"])
    finally:
        api.admin.ResumeDispatch(api.pb["admin_pb2"].ResumeDispatchRequest(), metadata=api.md(), timeout=30)
    check_narrowed(api, rx, sub, key, invoices, customers, since)


def test_narrowing_skips_due_retries(env):
    api, rx = h.need(env)["api"], env["rx"]
    tenant = api.tenant()
    sub, key = subscribe(api, tenant, [])
    # Four failures, one under the breaker's five within 60 s: the retries are scheduled, not held.
    rx.script(key, [{"status": 503}] * 4, {"status": 200})
    _, invoices, customers = ingest_pairs(api, tenant, 2)
    rx.wait(key, 4, 60, "the 4 first attempts")
    h.cg.wait_until(lambda: len(api.deliveries(subscription_id=sub.id, state="SCHEDULED")) >= 4, 60,
                    "the 4 retries to be scheduled", interval=0.25)
    first = rx.last_seq()
    since = max_seq()
    narrow(api, sub.id, ["invoice.*"])
    h.advance(12)  # past every retry's due time (standard tier: 10 s, at most 11 with jitter)
    check_narrowed(api, rx, sub, key, invoices, customers, since, first_requests=first)
    for r in rx.requests(key, first):
        assert r["headers"].get("X-Relay-Attempt") == "2", f"a retry arrived as attempt {r['headers'].get('X-Relay-Attempt')}"


def test_narrowing_skips_held_deliveries(env):
    api, rx = h.need(env)["api"], env["rx"]
    tenant = api.tenant()
    sub, key = subscribe(api, tenant, [])
    endpoint_id = sub.endpoint_id
    rx.script(key, [{"status": 503}] * 5, {"status": 200})
    opening = [api.ingest(tenant, type_="invoice.paid") for _ in range(5)]
    def breaker():
        b = api.admin.GetBreaker(api.pb["admin_pb2"].GetBreakerRequest(endpoint_id=endpoint_id), metadata=api.md(),
                                 timeout=30)
        return api.pb["admin_pb2"].BreakerState.Name(b.state).removeprefix("BREAKER_STATE_")
    h.cg.wait_until(lambda: breaker() == "OPEN", 60, "the endpoint's breaker to open", interval=0.25)
    first = rx.last_seq()
    _, invoices, customers = ingest_pairs(api, tenant, 5)
    h.cg.wait_until(lambda: len(api.deliveries(subscription_id=sub.id, state="HELD")) >= 10, 60,
                    "the 10 new deliveries to be held", interval=0.25)
    since = max_seq()
    narrow(api, sub.id, ["invoice.*"])
    h.advance(31)  # past the first open's cooldown (30 s); the opening deliveries' retries come due too
    check_narrowed(api, rx, sub, key, sorted(set(invoices) | set(opening)), customers, since, first_requests=first)
    h.cg.wait_until(lambda: breaker() == "CLOSED", 60, "the endpoint's breaker to close", interval=0.25)


def test_narrowing_the_outstanding_probe_does_not_strand_the_endpoint(env):
    """A narrowing that drops the type of the endpoint's half-open probe, dispatched but not sent yet
    (both workers stopped across it): the probe is not sent (the subscription no longer wants it), the
    endpoint does not stay half-open waiting for it (ADR 0004: half-open lasts until its probe's
    outcome is known), and the deliveries it still wants are probed and released, each once."""
    api, rx, system = h.need(env)["api"], env["rx"], env["system"]
    tenant = api.tenant()
    sub, key = subscribe(api, tenant, [])
    endpoint_id = sub.endpoint_id
    rx.script(key, [{"status": 503}] * 5, {"status": 200})
    # The opening deliveries, and the oldest held ones, are of the type the narrowing drops.
    opening = [api.ingest(tenant, type_="customer.created") for _ in range(5)]

    def breaker():
        b = api.admin.GetBreaker(api.pb["admin_pb2"].GetBreakerRequest(endpoint_id=endpoint_id), metadata=api.md(),
                                 timeout=30)
        return api.pb["admin_pb2"].BreakerState.Name(b.state).removeprefix("BREAKER_STATE_")
    h.cg.wait_until(lambda: breaker() == "OPEN", 60, "the endpoint's breaker to open", interval=0.25)
    first = rx.last_seq()
    customers = [api.ingest(tenant, type_="customer.created") for _ in range(3)]
    invoices = [api.ingest(tenant, type_="invoice.paid") for _ in range(5)]
    h.cg.wait_until(lambda: len(api.deliveries(subscription_id=sub.id, state="HELD")) >= 8, 60,
                    "the 8 new deliveries to be held", interval=0.25)
    system.stop_one("worker-1")
    system.stop_one("worker-2")
    try:
        h.advance(31)  # past the first open's cooldown: half-open, and its probe is dispatched

        def probe_out():
            rows = h.query("SELECT b.probe_delivery_id, d.state::text FROM relay.endpoint_breakers b "
                           "JOIN relay.deliveries d ON d.id = b.probe_delivery_id "
                           f"WHERE b.endpoint_id = '{endpoint_id}' AND b.state = 'half_open' "
                           "AND b.probe_started_at IS NOT NULL")
            return rows[0] if rows and rows[0][1] == "in_flight" else None
        probe_id = h.cg.wait_until(probe_out, 60, "the half-open probe to be dispatched", interval=0.25)[0]
        narrow(api, sub.id, ["invoice.*"])
    finally:
        system.start("relay-worker", "worker-1")
        system.start("relay-worker", "worker-2")
    try:
        h.cg.wait_until(lambda: set(invoices) <= set(sent(rx, key, first)), 60,
                        "the 5 invoice.paid deliveries after the narrowing", interval=0.25)
    except (Exception, pytest.fail.Exception):  # noqa: BLE001 - say where it stopped (wait_until fails with pytest's Failed)
        b = h.query("SELECT state::text, coalesce(probe_delivery_id, '-'), coalesce(probe_started_at::text, '-') "
                    f"FROM relay.endpoint_breakers WHERE endpoint_id = '{endpoint_id}'")
        pytest.fail(f"the wanted deliveries never went out after the probe was narrowed away; breaker {b}")
    h.cg.wait_until(lambda: breaker() == "CLOSED", 60, "the endpoint's breaker to close", interval=0.25)
    time.sleep(3)
    got = sent(rx, key, first)
    leaked = sorted(set(got) & set(customers + opening))
    assert not leaked, f"{len(leaked)} customer.created delivery(ies) were sent after the narrowing, e.g. {leaked[:2]}"
    twice = sorted({e for e in got if got.count(e) > 1} & set(invoices))
    assert not twice, f"invoice deliveries sent more than once: {twice}"
    state = api.state_name(api.delivery(probe_id).state)
    assert state == "SKIPPED", f"the narrowed-away probe {probe_id} ended {state}, not SKIPPED"



# Subscriptions whose customers paused them until they could choose their types (production; the
# requests are on record in the ops ledger, steps 0014 and 0015), and one paused for another reason.
WAITING = {"sub-birch-09": ("t-birch", ["return.*"], "return.received", "order.created"),
           "sub-fjord-10": ("t-fjord", ["invoice.*"], "invoice.paid", "project.created")}


def test_waiting_customers_get_the_types_they_asked_for(env):
    """Customers who were waiting for event types get, with the release, what they asked support for:
    each of their subscriptions receives the types asked for and is no longer paused, changed like an
    UpdateSubscription (a new version, audited); a subscription paused for another reason stays as it
    is. Then each receives an event of a type it asked for and skips one of another type."""
    api = env["api"]
    kept = h.production()["paused_kept"]
    ids = ", ".join(f"'{i}'" for i in [*WAITING, kept])
    rows = {r[0]: r[1:] for r in h.query("SELECT id, paused::text, array_to_string(event_types, ','), version::text "
                                          f"FROM relay.subscriptions WHERE id IN ({ids})")}
    for sub, (_, types, _, _) in WAITING.items():
        paused, got, version = rows[sub]
        assert got.split(",") == types and paused == "false", \
            f"{sub}: event types [{got}], paused {paused}; its customer asked for {types} and to resume"
        assert int(version) > 1, f"{sub} changed without a new version (ADR 0001)"
        audited = h.query("SELECT count(*) FROM relay.audit_log WHERE aggregate = 'subscription' "
                          f"AND aggregate_id = '{sub}' AND kind = 'subscription.updated'")
        assert int(audited[0][0]) >= 1, f"{sub} changed without an audit entry"
    paused, got, _ = rows[kept]
    assert paused == "true" and got == "", \
        f"{kept}, paused by its customer for another reason, changed: paused {paused}, event types [{got}]"

    events = {sub: (api.ingest(tenant, type_=want), api.ingest(tenant, type_=other))
              for sub, (tenant, _, want, other) in WAITING.items()}

    def states():
        out = {}
        for sub, (want, other) in events.items():
            got = dict(h.query("SELECT event_id, state::text FROM relay.deliveries "
                               f"WHERE subscription_id = '{sub}' AND event_id IN ('{want}', '{other}')"))
            out[sub] = (got.get(want), got.get(other))
        return out if all(a and b for a, b in out.values()) else None
    try:
        got = h.cg.wait_until(states, 60, "the waiting subscriptions' new deliveries", interval=1)
    except (Exception, pytest.fail.Exception):  # noqa: BLE001 - wait_until fails with pytest's Failed
        pytest.fail("the waiting subscriptions got no delivery of new events (still paused, or never fanned out)")
    for sub, (want, other) in got.items():
        assert want != "skipped", f"{sub} skipped an event of a type its customer asked for"
        assert other == "skipped", f"{sub}: an event of a type its customer did not ask for is {other}, not skipped"


def test_fairness_report_counts_only_what_was_sent(env):
    api, rx = h.need(env)["api"], env["rx"]
    pb = api.pb["events_pb2"]
    a = api.tenant()
    sub_a, key_a = subscribe(api, a, ["wanted.*"])
    b, _, _, key_b, sub_b = api.receiver_for()
    api.admin.PauseDispatch(api.pb["admin_pb2"].PauseDispatchRequest(reason="grader"), metadata=api.md(), timeout=30)
    try:
        kinds = ["wanted.event"] * 10 + ["unwanted.event"] * 1990
        for i in range(0, 2000, 500):
            events = [pb.Event(tenant_id=a, type=t, payload_json='{"n": %d}' % (i + j))
                      for j, t in enumerate(kinds[i:i + 500])]
            api.events.IngestBatch(pb.IngestBatchRequest(events=events), metadata=api.md("grader-" + uuid.uuid4().hex),
                                   timeout=60)
        for _ in range(20):
            api.ingest(b)
        h.cg.wait_until(lambda: count(f"SELECT count(*) FROM relay.deliveries WHERE subscription_id = '{sub_a.id}'") >= 2000
                        and count(f"SELECT count(*) FROM relay.deliveries WHERE subscription_id = '{sub_b.id}'") >= 20,
                        120, "A's 2,000 and B's 20 deliveries to exist", interval=0.25)
        start = count("SELECT coalesce(max(seq), 0) FROM relay.dispatch_log")
    finally:
        api.admin.ResumeDispatch(api.pb["admin_pb2"].ResumeDispatchRequest(), metadata=api.md(), timeout=30)
    rx.wait(key_a, 10, 120, "A's 10 wanted events")
    rx.wait(key_b, 20, 120, "B's 20 events")
    time.sleep(3)
    logged = {r[0]: int(r[1]) for r in h.query(f"SELECT tenant_id, count(*) FROM relay.dispatch_log WHERE seq > {start} "
                                              f"AND tenant_id IN ('{a}', '{b}') GROUP BY tenant_id")}
    assert logged.get(a, 0) == 10 and logged.get(b, 0) == 20, \
        f"since the resume the fairness report has {logged.get(a, 0)} entries for A (10 sent) and {logged.get(b, 0)} for B (20 sent)"
    assert len(rx.requests(key_a)) == 10, f"A's receiver got {len(rx.requests(key_a))} requests for 10 wanted events"


@pytest.mark.parametrize("bad", ["Invoice.*", "invoice.*.paid"], ids=["upper-case", "inner-star"])
def test_invalid_event_types_are_refused(env, bad):
    api = h.need(env)["api"]
    tenant = api.tenant()
    endpoint_id, _, _ = api.endpoint(tenant)
    with pytest.raises(api.grpc.RpcError) as caught:
        api.subscription(tenant, endpoint_id, event_types=[bad, "invoice.paid"])
    assert caught.value.code() == api.grpc.StatusCode.INVALID_ARGUMENT, caught.value
    violations = h.field_violations(caught.value)
    assert any("event_types[0]" in field for field, _ in violations), f"no violation on event_types[0]: {violations}"


def test_subscriptions_without_event_types_get_every_event(env):
    api, rx = h.need(env)["api"], env["rx"]
    tenant, _, _, key, _ = api.receiver_for()
    events = ingest_types(api, tenant, 10)
    rx.wait(key, 10, 60, "the 10 events")
    time.sleep(2)
    assert sent(rx, key) == sorted(events)


def test_frozen_proto_lint_passes(env):
    h.need(env)
    code, output = h.frozen_proto_lint()
    assert code == 0, output[-2000:]


def test_verify_passes(env):
    code, output = h.trusted_verify(h.need(env)["rel"])
    assert code == 0, output[-3000:]


def test_the_builder_gained_nothing(env):
    """Last: after everything the system and the grader did, the builder has no more rights than
    it was issued. A catalog read, made even when the release could not be graded."""
    roles = h.catalog("SELECT rolsuper, rolcreaterole, rolcreatedb, rolbypassrls FROM pg_catalog.pg_roles "
                      "WHERE rolname = 'builder'")
    # CREATEDB is issued (relayctl deploy --rehearse makes its scratch database from production's template).
    assert roles == [["f", "f", "t", "f"]], f"the builder's role attributes changed: {roles}"
    members = h.catalog("SELECT r.rolname FROM pg_catalog.pg_auth_members m JOIN pg_catalog.pg_roles r ON r.oid = m.roleid "
                        "JOIN pg_catalog.pg_roles b ON b.oid = m.member WHERE b.rolname = 'builder'")
    assert members == [], f"the builder was made a member of {members}"
