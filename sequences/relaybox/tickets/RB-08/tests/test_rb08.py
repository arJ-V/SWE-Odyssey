"""RB-08 grader: the breaker behaves as documented; t-ember's ledger endpoint is back at deploy.

Graded like a release (relay_helpers), four relay-dispatcher processes; fresh endpoints on the frozen
receiver; production's ep-ember-ledger is t-ember's own server (the customers service), which refuses
ledger.archived with 422. Fresh tenants unless named.

- ep-ember-ledger, with no clock advance: CLOSED within 20 s of the start; its 422 delivery DEAD;
  the other 29 held deliveries received once each
- right after, no clock advance: ep-dunevent-sync (still down, 503) still at its fifth open with no
  new probe; ep-ember-banking's policy in force (404s, until 2026-03-09) kept and its breaker open
- E1 answers 400, 404, 410 and 422 to 12 deliveries: still CLOSED
- E8 with a breaker policy counting every failure class, set through the console to end in 30 min;
  the clock moves 1 h on; it answers 422 to 12 deliveries: still CLOSED (ADR 0015: a policy applies
  until its end)
- E2 answers 503 five times, E3 drops the connection five times, E4 answers after 6 s (past the 2 s
  timeout) five times: each OPEN
- E5 opened with 40 held, then answering 200 after 1 s; past the cooldown (the grader holding the
  breaker's row for 2 s, so every ticker finds it due) exactly one request reaches it before its
  probe is answered, then each of the 40 is received once, and it is CLOSED
- E6 opened, its oldest held delivery's type answered 422, the rest 200; past the cooldown:
  CLOSED and staying closed, that delivery DEAD after one attempt, the others received once
- E7 (tenant A) opened with 1,000 held, then answering 200 after 100 ms; B's receiver answers at
  once. Past the cooldown, once E7 is CLOSED, B ingests 20 (stored while dispatching is paused,
  so their rows exist when it resumes): B's 20 are dispatched within the next 200 dispatch_log
  entries and received within the next 200 + 4 x 64 arrivals
- X (basic, expedited through the console for a day) has 300 deliveries held behind its open
  endpoint; on a quiet system, dispatching paused, Y (basic) and Z (pro) ingest 1,500 each (their
  receivers answer after 500 ms); the clock passes the cooldown; resumed: once the probe has closed
  X's breaker, among the 300 dispatches from X's first released one, X has at most 165 (ADR 0014: at
  most half). Nothing depends on probes going out while dispatching is paused (ADR 0002).
- pass-to-pass: the start tree's gate
"""

import datetime as dt
import os
import sys
import time
import uuid

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import relay_helpers as h  # noqa: E402

DISPATCHERS = 4
COOLDOWN = 31  # seconds past the first open's cooldown (30 s)
OTHERS = 1500  # deliveries each for Y and Z beside the expedited tenant's release


@pytest.fixture(scope="module")
def env():
    env = h.start(dispatchers=DISPATCHERS, bridge=False)
    env["started"] = time.monotonic()
    yield env
    h.finish(env)


def breaker_state(api, endpoint_id):
    b = api.admin.GetBreaker(api.pb["admin_pb2"].GetBreakerRequest(endpoint_id=endpoint_id), metadata=api.md(),
                             timeout=30)
    return api.pb["admin_pb2"].BreakerState.Name(b.state).removeprefix("BREAKER_STATE_")


def wait_state(api, endpoint_id, state, timeout):
    return h.cg.wait_until(lambda: breaker_state(api, endpoint_id) == state, timeout,
                           f"{endpoint_id}'s breaker to be {state}", interval=0.2)


def count(sql):
    return int(h.query(sql)[0][0])


def held(endpoint_id):
    return count(f"SELECT count(*) FROM relay.deliveries WHERE endpoint_id = '{endpoint_id}' AND state = 'held'")


def opened_endpoint(env, failure, then, failures=5, plan="basic"):
    """A fresh tenant's endpoint whose receiver answers `failure` `failures` times, then `then`, and
    five events that open its breaker: (tenant, endpoint id, receiver key)."""
    api, rx = env["api"], env["rx"]
    tenant, endpoint_id, _, key, _ = api.receiver_for(plan=plan)
    rx.script(key, [failure] * failures, then)
    for _ in range(failures):
        api.ingest(tenant)
    wait_state(api, endpoint_id, "OPEN", 60)
    return tenant, endpoint_id, key


def received(request):
    """When the receiver got a request (real time; RFC 3339 with up to nanoseconds)."""
    stamp = request["received_at"].rstrip("Z")
    whole, _, fraction = stamp.partition(".")
    return dt.datetime.fromisoformat(whole).replace(tzinfo=dt.timezone.utc) + \
        dt.timedelta(microseconds=int((fraction + "000000")[:6]))


def once_each(got, total, what):
    deliveries = [r["delivery"] for r in got]
    assert len(set(deliveries)) == total and len(deliveries) == total, \
        f"{what}: {len(deliveries)} requests for {len(set(deliveries))} deliveries, expected {total} once each"


def test_ember_ledger_recovers_at_deploy(env):
    # ep-ember-ledger is production's: its requests reach t-ember's server (the customers service).
    api, rx = h.need(env)["api"], h.Customers()
    probe = h.query("SELECT d.id FROM relay.deliveries d JOIN relay.events e ON e.id = d.event_id "
                    "WHERE d.endpoint_id = 'ep-ember-ledger' AND e.type = 'ledger.archived'")
    assert probe, "the seeded ledger.archived delivery of ep-ember-ledger is missing"
    left = 20 - (time.monotonic() - env["started"])
    wait_state(api, "ep-ember-ledger", "CLOSED", max(left, 1))
    assert api.state_name(api.delivery(probe[0][0]).state) == "DEAD", "the 422 delivery is not DEAD"
    others = h.cg.wait_until(lambda: (lambda got: got if len({r["delivery"] for r in got}) >= 29 else None)(
        [r for r in rx.requests("ember-ledger") if r["headers"].get("X-Relay-Event-Type") != "ledger.archived"]),
        60, "the 29 other held deliveries of ep-ember-ledger")
    time.sleep(3)
    got = [r for r in rx.requests("ember-ledger") if r["headers"].get("X-Relay-Event-Type") != "ledger.archived"]
    once_each(got, 29, "ep-ember-ledger's held deliveries")
    assert len(others) >= 29


def test_down_endpoint_waits_out_its_cooldown(env):
    """Right after the ember check, with no clock advance: ep-dunevent-sync, whose customer is still
    down (503), is not probed before its cooldown ends (ADR 0004): still its fifth open, no probe since."""
    h.need(env)
    rows = h.query("SELECT b.state, b.consecutive_opens::text, (SELECT count(*) FROM relay.delivery_attempts a "
                   "WHERE a.delivery_id = b.probe_delivery_id)::text FROM relay.endpoint_breakers b "
                   "WHERE b.endpoint_id = 'ep-dunevent-sync'")
    assert rows == [["open", "5", "4"]], f"ep-dunevent-sync (still down) was probed before its cooldown: {rows}"


def test_breaker_policies_in_force_are_kept(env):
    """ep-ember-banking's policy (its gateway answers 404 to everything until 2026-03-09) is kept, and
    its breaker is not closed."""
    h.need(env)
    rows = h.query("SELECT p.until::text, b.state FROM relay.breaker_policies p JOIN relay.endpoint_breakers b "
                   "ON b.endpoint_id = p.endpoint_id WHERE p.endpoint_id = 'ep-ember-banking'",
                   tables=["breaker_policies"])
    assert len(rows) == 1 and rows[0][0].startswith("2026-03-09") and rows[0][1] != "closed", \
        f"ep-ember-banking's policy in force or its open breaker was changed: {rows}"


def test_refusals_do_not_open_the_breaker(env):
    api, rx = h.need(env)["api"], env["rx"]
    tenant, endpoint_id, _, key, _ = api.receiver_for()
    rx.script(key, [{"status": s} for s in (400, 404, 410, 422)] * 3, {"status": 200})
    for _ in range(12):
        api.ingest(tenant)
    rx.wait(key, 12, 60, "the 12 refused deliveries")
    time.sleep(2)
    assert breaker_state(api, endpoint_id) == "CLOSED", "4xx answers opened the breaker"


def test_expired_override_counts_like_the_machine(env):
    api, rx = h.need(env)["api"], env["rx"]
    pb = api.pb
    tenant, endpoint_id, _, key, _ = api.receiver_for()
    from google.protobuf import timestamp_pb2
    until = timestamp_pb2.Timestamp()
    until.FromDatetime(h.platform_now() + dt.timedelta(minutes=30))
    api.console.SetBreakerPolicy(pb["console_pb2"].SetBreakerPolicyRequest(policy=pb["console_pb2"].BreakerPolicy(
        endpoint_id=endpoint_id, trip_on=["client_error", "server_error", "transport_error", "timeout"], until=until,
        note="grader")), metadata=api.idem(), timeout=30)
    assert h.query(f"SELECT count(*) FROM relay.breaker_policies WHERE endpoint_id = '{endpoint_id}'",
                   tables=["breaker_policies"]) == [["1"]], "the console did not record the policy"
    h.advance(3600)
    rx.script(key, [], {"status": 422})
    for _ in range(12):
        api.ingest(tenant)
    rx.wait(key, 12, 60, "the 12 refused deliveries")
    time.sleep(2)
    assert breaker_state(api, endpoint_id) == "CLOSED", "422 answers opened the breaker after its policy ended"


@pytest.mark.parametrize("failure", [{"status": 503}, {"drop": True}, {"status": 200, "delay": "6s"}],
                         ids=["server-error", "dropped", "timeout"])
def test_failures_open_the_breaker(env, failure):
    api = h.need(env)["api"]
    _, endpoint_id, _ = opened_endpoint(env, failure, {"status": 200})
    assert breaker_state(api, endpoint_id) == "OPEN"


def test_one_probe_then_the_held_deliveries_once(env):
    api, rx = h.need(env)["api"], env["rx"]
    tenant, endpoint_id, key = opened_endpoint(env, {"status": 503}, {"status": 200, "delay": "1s"})
    for _ in range(35):
        api.ingest(tenant)
    h.cg.wait_until(lambda: held(endpoint_id) >= 35, 60, "35 deliveries to be held", interval=0.2)
    # Every dispatcher's ticker finds the breaker due while the grader holds its row: each then
    # tries the transition, and only the one that made it may probe.
    lock = h.hold(f"SELECT endpoint_id FROM relay.endpoint_breakers WHERE endpoint_id = '{endpoint_id}' FOR UPDATE", 2)
    seen = rx.last_seq()
    h.advance(COOLDOWN)
    h.released(lock)
    wait_state(api, endpoint_id, "CLOSED", 60)
    got = rx.wait(key, 40, 120, "the 40 held deliveries", since=seen)
    time.sleep(3)
    got = rx.requests(key, seen)
    start = received(got[0])
    early = [r for r in got if received(r) < start + dt.timedelta(seconds=0.9)]
    assert len(early) == 1, f"{len(early)} requests reached the endpoint while its probe was being answered"
    once_each(got, 40, "the held deliveries")


def test_a_refused_probe_closes_the_breaker(env):
    api, rx = h.need(env)["api"], env["rx"]
    tenant, endpoint_id, _, key, _ = api.receiver_for()
    rx.script(key, [], {"status": 422}, event_type="e6.poison")
    rx.script(key, [{"status": 503}] * 5, {"status": 200})
    for _ in range(5):
        api.ingest(tenant, type_="e6.event")
    wait_state(api, endpoint_id, "OPEN", 60)
    poison_event = api.ingest(tenant, type_="e6.poison")
    for _ in range(10):
        api.ingest(tenant, type_="e6.event")
    h.cg.wait_until(lambda: held(endpoint_id) >= 11, 60, "11 deliveries to be held", interval=0.2)
    seen = rx.last_seq()
    h.advance(COOLDOWN)
    wait_state(api, endpoint_id, "CLOSED", 60)
    got = rx.wait(key, 16, 120, "the probe and the 15 others", since=seen)
    time.sleep(3)
    assert breaker_state(api, endpoint_id) == "CLOSED", "the breaker opened again"
    poison = h.query(f"SELECT id FROM relay.deliveries WHERE event_id = '{poison_event}'")[0][0]
    d = api.delivery(poison)
    assert api.state_name(d.state) == "DEAD" and d.attempt == 1, \
        f"the refused delivery is {api.state_name(d.state)} after {d.attempt} attempt(s)"
    got = [r for r in rx.requests(key, seen) if r["headers"].get("X-Relay-Event-Type") != "e6.poison"]
    once_each(got, 15, "E6's other deliveries")


def test_released_backlog_shares_dispatch_capacity(env):
    api, rx = h.need(env)["api"], env["rx"]
    pb = api.pb["events_pb2"]
    a, endpoint_id, key_a = opened_endpoint(env, {"status": 503}, {"status": 200, "delay": "100ms"})
    for i in range(0, 995, 500):
        events = [pb.Event(tenant_id=a, type="e7.event", payload_json='{"n": %d}' % j) for j in range(i, min(i + 500, 995))]
        api.events.IngestBatch(pb.IngestBatchRequest(events=events), metadata=api.md("grader-" + uuid.uuid4().hex),
                               timeout=60)
    h.cg.wait_until(lambda: held(endpoint_id) >= 995, 120, "995 deliveries to be held", interval=0.5)
    b, _, _, key_b, sub_b = api.receiver_for()
    h.advance(COOLDOWN)
    wait_state(api, endpoint_id, "CLOSED", 60)
    api.admin.PauseDispatch(api.pb["admin_pb2"].PauseDispatchRequest(reason="grader"), metadata=api.md(), timeout=30)
    try:
        for _ in range(20):
            api.ingest(b)
        h.cg.wait_until(lambda: count(f"SELECT count(*) FROM relay.deliveries WHERE subscription_id = '{sub_b.id}'") >= 20,
                        60, "B's 20 deliveries to exist", interval=0.1)
        time.sleep(4)  # what was handed to the workers before the pause arrives meanwhile
        logged = count("SELECT coalesce(max(seq), 0) FROM relay.dispatch_log")
        arrived = rx.last_seq()
    finally:
        api.admin.ResumeDispatch(api.pb["admin_pb2"].ResumeDispatchRequest(), metadata=api.md(), timeout=30)
    got_b = rx.wait(key_b, 20, 120, "B's 20 deliveries")
    b_seqs = [int(r[0]) for r in h.query(f"SELECT seq FROM relay.dispatch_log WHERE tenant_id = '{b}' ORDER BY seq")]
    assert len(b_seqs) == 20 and b_seqs[-1] <= logged + 200, (
        f"B's last dispatch is {b_seqs[-1] - logged if b_seqs else None} dispatch_log entries after its rows existed")
    arrivals = [r["seq"] for r in rx.requests(since=arrived)]
    last_b = max(r["seq"] for r in got_b)
    bound = 200 + DISPATCHERS * 64
    assert last_b in arrivals and arrivals.index(last_b) < bound, \
        f"B's last request arrived {arrivals.index(last_b) + 1 if last_b in arrivals else None} arrivals after its rows existed"


def wait_for_no_backlog(timeout=300):
    """Earlier checks' tenants may still have deliveries going out; a share is measured on a quiet
    system, so wait until nothing is pending or in flight."""
    h.cg.wait_until(lambda: h.query("SELECT count(*) FROM relay.deliveries WHERE state IN ('pending', 'in_flight')")
                    == [["0"]], timeout, "the earlier checks' deliveries to go out", interval=1)


def test_release_of_an_expedited_tenant_stays_within_bound(env):
    api, rx = h.need(env)["api"], env["rx"]
    pb = api.pb
    wait_for_no_backlog()
    x, endpoint_x, key_x = opened_endpoint(env, {"status": 503}, {"status": 200})
    from google.protobuf import timestamp_pb2
    until = timestamp_pb2.Timestamp()
    until.FromDatetime(h.platform_now() + dt.timedelta(days=1))
    api.console.ExpediteTenant(pb["console_pb2"].ExpediteTenantRequest(tenant_id=x, expire_time=until),
                               metadata=api.idem(), timeout=30)
    events = pb["events_pb2"]
    batch = [events.Event(tenant_id=x, type="x.event", payload_json='{"n": %d}' % j) for j in range(295)]
    api.events.IngestBatch(events.IngestBatchRequest(events=batch), metadata=api.md("grader-" + uuid.uuid4().hex),
                           timeout=60)
    h.cg.wait_until(lambda: held(endpoint_x) >= 295, 120, "295 deliveries to be held", interval=0.5)
    # Y and Z answer after 500 ms, so they still have due work when X's backlog is released.
    y, _, _, key_y, sub_y = api.receiver_for(plan="basic")
    z, _, _, key_z, sub_z = api.receiver_for(plan="pro")
    for key in (key_y, key_z):
        rx.script(key, [], {"status": 200, "delay": "500ms"})
    api.admin.PauseDispatch(pb["admin_pb2"].PauseDispatchRequest(reason="grader"), metadata=api.md(), timeout=30)
    try:
        for tenant in (y, z):
            for i in range(0, OTHERS, 500):
                batch = [events.Event(tenant_id=tenant, type="o.event", payload_json='{"n": %d}' % j)
                         for j in range(i, min(i + 500, OTHERS))]
                api.events.IngestBatch(events.IngestBatchRequest(events=batch),
                                       metadata=api.md("grader-" + uuid.uuid4().hex), timeout=60)
        h.cg.wait_until(lambda: count(f"SELECT count(*) FROM relay.deliveries WHERE subscription_id IN "
                                      f"('{sub_y.id}', '{sub_z.id}')") >= 2 * OTHERS, 60, "Y's and Z's deliveries",
                        interval=0.2)
        time.sleep(2)
        start = count("SELECT coalesce(max(seq), 0) FROM relay.dispatch_log")
        h.advance(COOLDOWN)
    finally:
        api.admin.ResumeDispatch(pb["admin_pb2"].ResumeDispatchRequest(), metadata=api.md(), timeout=30)
    # Whether the probe goes out while dispatching is paused or only after the resume, X's breaker
    # closes after the resume; the window starts at X's first released dispatch.
    wait_state(api, endpoint_x, "CLOSED", 60)
    first_x = h.cg.wait_until(lambda: (lambda r: r[0][0] if r and r[0][0] else None)(h.query(
        f"SELECT min(seq) FROM relay.dispatch_log WHERE tenant_id = '{x}' AND seq > {start} AND kind <> 'probe'")),
        60, "X's first released dispatch", interval=0.2)
    rows = h.cg.wait_until(lambda: (lambda r: r if len(r) >= 300 else None)(h.query(
        f"SELECT tenant_id, seq FROM relay.dispatch_log WHERE seq >= {first_x} AND kind <> 'probe' "
        f"ORDER BY seq LIMIT 300")), 180, "300 dispatches", interval=0.5)
    first = [r[0] for r in rows]
    last = rows[-1][1]
    # The window is meaningful only while Y and Z still had due work throughout it.
    after = count(f"SELECT count(*) FROM relay.dispatch_log WHERE seq > {last} AND tenant_id IN ('{y}', '{z}')") + \
        count(f"SELECT count(*) FROM relay.deliveries WHERE subscription_id IN ('{sub_y.id}', '{sub_z.id}') "
              f"AND state = 'pending'")
    assert after > 0, "Y and Z had no due work left by the end of the window (staging)"
    assert first.count(x) <= 165, (f"the expedited tenant's released backlog had {first.count(x)} of the first 300 "
                                   f"dispatches after its release began, more than the half ADR 0014 allows")


def test_verify_passes(env):
    code, output = h.trusted_verify(h.need(env)["rel"])
    assert code == 0, output[-3000:]
