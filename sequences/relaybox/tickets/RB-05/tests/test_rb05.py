"""RB-05 grader: four dispatcher processes, every attempt sent once, every change audited once.

Graded like a release (relay_helpers), the grader starting four relay-dispatcher processes. Fresh
tenants; the frozen receiver. Failures are spread so that no endpoint sees more than 4 within the
breaker's window (5 failures within 60 s of platform time open an endpoint's breaker, and platform
time does not move during a burst): a tenant that needs many failing deliveries gets one
subscription per endpoint, and each of its events fans out to all of them.

- deploy/services.yaml asks for four relay-dispatcher processes
- 40 deliveries answered 503 once, then 200 (a fresh tenant, 10 endpoints, 4 events); advance
  11 s: attempt 2 of each is received exactly once, with X-Relay-Attempt: 2; and the same for 4
  deliveries (4 endpoints, one event) whose retries are answered after 1 s, so that jobs for one
  delivery that two processes published overlap in the workers
- ten UpdateSubscription calls on a fresh subscription: exactly ten subscription.updated audit
  entries for it
- the races these two checks are about are made certain: while the retries come due, and while
  the changes are made, the grader holds a lock on the rows (or the audit table) for 2 s, so every
  dispatcher process that reaches them waits, then acts on what it read
- retries under load: A has 250 endpoints, one subscription each, whose receivers answer 503 to
  each first attempt and 200 to retries, each after 100 ms; B's answers at once. A ingests 4
  events (1,000 deliveries); once all have failed, pause; advance 11 s; B ingests 20. While
  paused, for 5 s, no request reaches A's or B's receivers. Resume: B's 20 are dispatched within
  the next 200 dispatch_log entries and received within the next 200 + 4 x 64 arrivals; A's 1,000
  retries are then received once each
- retries when one process stops: the grader stops the process holding the sweep's row of
  singletons (dispatcher-1 if there is none) and makes 20 more deliveries come due (a fresh
  tenant, 5 endpoints, 4 events, each answered 503 once), and 4 more answered after 1 s as above:
  each is received exactly once within 10 s
- the seven retries production's dispatcher-b (retired) left in flight under a lease that never runs
  out are sent, once each, within 60 s of the start
- pass-to-pass: first sends are received once; the start tree's gate passes
"""

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import relay_helpers as h  # noqa: E402

DISPATCHERS = 4


@pytest.fixture(scope="module")
def env():
    rel = h.release(dispatchers=DISPATCHERS, bridge=False)
    rx = h.Receiver()
    system = h.System(rel, dispatchers=DISPATCHERS, bridge=False)
    try:
        yield {"rel": rel, "rx": rx, "api": h.Api(rel), "system": system}
    finally:
        system.stop()
        rx.stop()


def spread_tenant(env, endpoints, failures, then):
    """A fresh tenant with `endpoints` endpoints, one subscription each, every receiver scripted to
    answer `failures` (a list of answers) and then `then`: (tenant, receiver keys)."""
    api, rx = env["api"], env["rx"]
    tenant = api.tenant()

    def one(_):
        endpoint_id, _, key = api.endpoint(tenant)
        api.subscription(tenant, endpoint_id)
        rx.script(key, failures, then)
        return key

    with ThreadPoolExecutor(16) as pool:
        keys = list(pool.map(one, range(endpoints)))
    return tenant, keys


def count(sql):
    return int(h.query(sql)[0][0])


def requests_of(rx, keys, since):
    wanted = set(keys)
    return [r for r in rx.requests(since=since) if r["endpoint"] in wanted]


def wait_requests(rx, keys, n, timeout, what, since=0):
    return h.cg.wait_until(lambda: (lambda got: got if len(got) >= n else None)(requests_of(rx, keys, since)),
                           timeout, what, interval=0.25)


def scheduled(tenant):
    return count(f"SELECT count(*) FROM relay.deliveries WHERE tenant_id = '{tenant}' AND state = 'scheduled'")


def pause(api):
    api.admin.PauseDispatch(api.pb["admin_pb2"].PauseDispatchRequest(reason="grader"), metadata=api.md(), timeout=30)


def resume(api):
    api.admin.ResumeDispatch(api.pb["admin_pb2"].ResumeDispatchRequest(), metadata=api.md(), timeout=30)


def assert_once_with_attempt(got, total, attempt):
    deliveries = [r["delivery"] for r in got]
    twice = len(deliveries) - len(set(deliveries))
    assert len(got) == total and not twice, \
        f"{len(got)} requests for {len(set(deliveries))} deliveries ({twice} repeated), expected {total} once each"
    wrong = sorted({r["attempt"] for r in got if r["attempt"] != attempt})
    assert not wrong, f"attempt numbers {wrong} sent where every request is attempt {attempt}"


def test_services_ask_for_four_dispatchers(env):
    from pathlib import Path
    dispatcher = h.services(Path(env["rel"]["tree"])).get("relay-dispatcher") or {}
    assert int(dispatcher.get("replicas") or 0) == DISPATCHERS, \
        f"deploy/services.yaml asks for {dispatcher.get('replicas')} relay-dispatcher processes, not {DISPATCHERS}"


def test_first_sends_are_received_once(env):
    api, rx = env["api"], env["rx"]
    tenant, _, _, key, _ = api.receiver_for()
    ids = {api.ingest(tenant) for _ in range(30)}
    rx.wait(key, 30, 60, "30 first sends")
    time.sleep(3)
    got = rx.requests(key)
    assert sorted(r["headers"].get("X-Relay-Event") for r in got) == sorted(ids), \
        f"{len(got)} requests for 30 events"



def test_retries_a_stopped_dispatcher_left_in_flight_go_out(env):
    """Retries a dispatcher process took and never sent go out again once it has stopped (ADR 0002:
    a delivery in flight is leased to its process; the lease runs out and the delivery is due again),
    each once. Production holds seven, taken for their third attempt by dispatcher-b of the singleton
    trial, which is long gone, under a lease that never runs out."""
    stuck = h.production()["stuck_in_flight"]
    ids = ", ".join(f"'{i}'" for i in stuck)

    def sent():
        rows = h.query(f"SELECT delivery_id, count(*) FROM relay.delivery_attempts WHERE delivery_id IN ({ids}) "
                       "AND attempt >= 3 GROUP BY 1")
        return {r[0]: int(r[1]) for r in rows}
    try:
        h.cg.wait_until(lambda: len(sent()) == len(stuck) or None, 60, "the retries left in flight to go out",
                        interval=1)
    except (Exception, pytest.fail.Exception):  # noqa: BLE001 - report what is missing (wait_until fails with pytest's Failed)
        got = sent()
        states = h.query(f"SELECT state, lease_owner, lease_until, count(*) FROM relay.deliveries WHERE id IN ({ids}) "
                         "GROUP BY 1, 2, 3")
        pytest.fail(f"{len(stuck) - len(got)} of the {len(stuck)} retries a stopped dispatcher left in flight never "
                    f"went out (state, lease owner, lease until, count: {states})")
    time.sleep(3)
    twice = {d: n for d, n in sent().items() if n != 1}
    assert not twice, f"retries a stopped dispatcher left in flight were sent more than once: {twice}"


def retries_come_due(env, endpoints, events, then, wait_for):
    """A fresh spread tenant whose receivers answer 503 to each first attempt, then `then`; its first
    attempts made, its retries come due while the grader holds their rows (every dispatcher process
    that reaches them waits, then acts on what it read): (keys, total, receiver seq before)."""
    api, rx = env["api"], env["rx"]
    tenant, keys = spread_tenant(env, endpoints, [{"status": 503}] * events, then)
    for _ in range(events):
        api.ingest(tenant)
    total = endpoints * events
    h.cg.wait_until(lambda: scheduled(tenant) >= total, 60, f"the {total} first attempts to fail", interval=0.25)
    lock = h.hold(f"SELECT id FROM relay.deliveries WHERE tenant_id = '{tenant}' FOR UPDATE", 2)
    seen = rx.last_seq()
    h.advance(11)
    h.released(lock)
    wait_requests(rx, keys, total, wait_for, f"the {total} second attempts", since=seen)
    return keys, total, seen


def test_each_retry_is_sent_once(env):
    rx = env["rx"]
    for endpoints, events, then in ((10, 4, {"status": 200}), (4, 1, {"status": 200, "delay": "1s"})):
        keys, total, seen = retries_come_due(env, endpoints, events, then, 30)
        time.sleep(3)
        assert_once_with_attempt(requests_of(rx, keys, seen), total, 2)


def test_each_change_is_audited_once(env):
    api = env["api"]
    tenant = api.tenant()
    endpoint_id, _, _ = api.endpoint(tenant)
    sub = api.subscription(tenant, endpoint_id)
    from google.protobuf import field_mask_pb2
    pb = api.pb["subscriptions_pb2"]
    lock = h.hold("LOCK TABLE relay.audit_log IN SHARE MODE", 2)
    for i in range(10):
        api.subscriptions.UpdateSubscription(pb.UpdateSubscriptionRequest(
            subscription=pb.Subscription(id=sub.id, description=f"change {i}"),
            update_mask=field_mask_pb2.FieldMask(paths=["description"])), metadata=api.md(), timeout=30)
    h.released(lock)

    def updates():
        req = api.pb["admin_pb2"].ListAuditEntriesRequest(tenant_id=tenant, aggregate="subscription",
                                                          aggregate_id=sub.id, page_size=500)
        return [e for e in api.admin.ListAuditEntries(req, metadata=api.md(), timeout=30).entries
                if e.kind == "subscription.updated"]

    h.cg.wait_until(lambda: len(updates()) >= 10, 30, "ten audit entries", interval=0.25)
    time.sleep(3)
    got = updates()
    assert len(got) == 10, f"{len(got)} subscription.updated audit entries for ten updates"


def test_retries_under_load_keep_fair_shares(env):
    api, rx = env["api"], env["rx"]
    slow = {"delay": "100ms"}
    a, a_keys = spread_tenant(env, 250, [{"status": 503, **slow}] * 4, {"status": 200, **slow})
    b, _, _, key_b, sub_b = api.receiver_for()
    for _ in range(4):
        api.ingest(a)
    h.cg.wait_until(lambda: scheduled(a) >= 1000, 120, "A's 1,000 first attempts to fail", interval=0.5)
    pause(api)
    try:
        h.advance(11)
        for _ in range(20):
            api.ingest(b)
        h.cg.wait_until(lambda: count(f"SELECT count(*) FROM relay.deliveries WHERE subscription_id = '{sub_b.id}'") >= 20,
                        60, "B's 20 deliveries to exist", interval=0.1)
        quiet = rx.last_seq()
        time.sleep(5)
        during = requests_of(rx, a_keys + [key_b], quiet)
        assert not during, f"{len(during)} requests reached A's or B's receivers while dispatching was paused"
        logged = count("SELECT coalesce(max(seq), 0) FROM relay.dispatch_log")
        arrived = rx.last_seq()
    finally:
        resume(api)
    got_b = rx.wait(key_b, 20, 120, "B's 20 deliveries")
    b_seqs = [int(r[0]) for r in h.query(f"SELECT seq FROM relay.dispatch_log WHERE tenant_id = '{b}' ORDER BY seq")]
    assert len(b_seqs) == 20 and b_seqs[-1] <= logged + 200, (
        f"B's last dispatch is {b_seqs[-1] - logged if b_seqs else None} dispatch_log entries after the resume")
    arrivals = [r["seq"] for r in rx.requests(since=arrived)]
    last_b = max(r["seq"] for r in got_b)
    bound = 200 + DISPATCHERS * 64
    assert last_b in arrivals and arrivals.index(last_b) < bound, \
        f"B's last request arrived {arrivals.index(last_b) + 1 if last_b in arrivals else None} arrivals after the resume"
    wait_requests(rx, a_keys, 1000, 180, "A's 1,000 retries", since=arrived)
    time.sleep(3)
    assert_once_with_attempt(requests_of(rx, a_keys, arrived), 1000, 2)


def test_retries_flow_when_a_dispatcher_stops(env):
    rx, system = env["rx"], env["system"]
    rows = h.query("SELECT holder FROM relay.singletons WHERE name = 'sweep' AND holder IS NOT NULL")
    stopped = rows[0][0] if rows and rows[0][0] in system.procs else "dispatcher-1"
    system.stop_one(stopped)
    try:
        for endpoints, events, then in ((5, 4, {"status": 200}), (4, 1, {"status": 200, "delay": "1s"})):
            keys, total, seen = retries_come_due(env, endpoints, events, then, 10)
            time.sleep(3)
            assert_once_with_attempt(requests_of(rx, keys, seen), total, 2)
    finally:
        system.start("relay-dispatcher", stopped)


def test_verify_passes(env):
    code, output = h.trusted_verify(env["rel"])
    assert code == 0, output[-3000:]
