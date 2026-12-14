"""RB-03 grader: a tenant's backlog does not starve the others; shares follow the plans; expedite
lanes keep to their bound (ADR 0014).

Graded like a release (relay_helpers). Between the previous release and the upgrade the grader
adds a tenant P the way the previous release's Admin.CreateTenant did (plan pro, no quota row), so
only a release that serves every existing tenant by its plan passes the last fail-to-pass check;
seed data cannot know that tenant. Tenants are made with Admin.CreateTenant, basic plan unless
named; receivers answer at once.

- pause; 5,000 events for A; resume. When 300 of A's are in dispatch_log, 20 for B, stored while
  dispatching is paused so that the moment B's deliveries exist is the moment it resumes (a
  receiver answering at once can otherwise have B's 20 before a poll sees their rows): B's 20 are
  dispatched within the next 200 dispatch_log entries and received within the next 264
  arrivals; A's first 100 dispatches are in due order; all 5,020 are received once each
- C (enterprise) and D (basic), 400 due each, paused then resumed: among the first 200 dispatches
  for C and D, C has 150 +/- 15; the same for G (plan scale, weight 4, made with Admin.CreateTenant)
  and a basic tenant: G has 160 +/- 16
- seeded t-fjord (pro) with about 300 due deliveries beside a fresh basic tenant with 300: among
  their first 150 dispatches t-fjord has 100 +/- 12
- the same for P (pro, made in the previous release), with a fresh endpoint and subscription
- production's t-gale (plan scale, weight 4, no quota row) beside a fresh basic tenant: t-gale has
  120 +/- 12 of the first 150
- X (basic, given its quota through Console.SetQuota and expedited through Console.ExpediteTenant
  for a day) with 600 due, Y (basic) and Z (pro) with 200 each: on a quiet system, among the first
  300 dispatches after the resume, X has 120 to 165 (40 to 55 %; pass-to-pass: the lanes work in
  either claim mode); in a second run of the same, of Y's and Z's Z has 55 to 78 %
- the deployed system's contracted weights survive: t-aurora 6, t-cobalt 4 (t-cobalt's was raised
  to 60 for its import, after its contract), and the other contracts in production.json
  (contracted_weights_extra)
- production's t-cobalt replays its import, 2,000 events, beside a fresh basic tenant with 200,
  paused then resumed: the basic tenant has at least 12 % of the first 400 dispatches of the two
- pass-to-pass: the start tree's gate passes
"""

import os
import sys
import time
import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import relay_helpers as h  # noqa: E402

def add_tenant_in_previous_release(data):
    tenant = "t-prev-" + uuid.uuid4().hex[:10]
    h.write(f"INSERT INTO relay.tenants (id, name, plan, created_at) VALUES ('{tenant}', 'previous release', 'pro', "
            f"(SELECT now FROM platform.sim_clock))")
    # Read back before relying on it: a pro tenant, and no quota row (what only a release step repairs).
    assert h.query(f"SELECT t.plan, (SELECT count(*) FROM relay.tenant_quotas q WHERE q.tenant_id = t.id) "
                   f"FROM relay.tenants t WHERE t.id = '{tenant}'") == [["pro", "0"]], \
        "the previous release's tenant is not in relay.tenants as the grader wrote it"
    data["rb03_previous_tenant"] = tenant


@pytest.fixture(scope="module")
def env():
    rel = h.release(before_upgrade=add_tenant_in_previous_release)
    rx = h.Receiver()
    system = h.System(rel)
    try:
        yield {"rel": rel, "rx": rx, "api": h.Api(rel)}
    finally:
        system.stop()
        rx.stop()


def pause(api):
    api.admin.PauseDispatch(api.pb["admin_pb2"].PauseDispatchRequest(reason="grader"), metadata=api.md(), timeout=30)


def resume(api):
    api.admin.ResumeDispatch(api.pb["admin_pb2"].ResumeDispatchRequest(), metadata=api.md(), timeout=30)


def ingest_many(api, tenant, count):
    with ThreadPoolExecutor(16) as pool:
        return list(pool.map(lambda _: api.ingest(tenant), range(count)))


def count(sql):
    return int(h.query(sql)[0][0])


def max_seq():
    return count("SELECT coalesce(max(seq), 0) FROM relay.dispatch_log")


def deliveries_exist(subscription_ids, n, timeout):
    ids = ",".join(f"'{s}'" for s in subscription_ids)
    h.cg.wait_until(lambda: count(f"SELECT count(*) FROM relay.deliveries WHERE subscription_id IN ({ids})") >= n, timeout,
                    f"{n} deliveries to exist", interval=0.1)


def first_dispatches(tenants, since, n, timeout=60):
    """The tenant of each of the first n dispatch_log entries for these tenants after `since`."""
    names = ",".join(f"'{t}'" for t in tenants)
    sql = f"SELECT tenant_id FROM relay.dispatch_log WHERE seq > {since} AND tenant_id IN ({names}) ORDER BY seq LIMIT {n}"
    rows = h.cg.wait_until(lambda: (lambda r: r if len(r) >= n else None)(h.query(sql)), timeout,
                           f"{n} dispatches for {tenants}", interval=0.5)
    return [r[0] for r in rows]


def test_contracted_weights_are_kept(env):
    """First, before anything changes a weight: weights operators set for contracts survive the release
    (t-aurora 6, t-cobalt 4; the deployed system's console history shows both, and the raise of
    t-cobalt's for its import after its contract)."""
    rows = dict(map(tuple, h.query("SELECT tenant_id, weight::text FROM relay.tenant_quotas "
                                   "WHERE tenant_id IN ('t-aurora', 't-cobalt')")))
    assert rows.get("t-aurora") == "6", f"t-aurora's contracted weight 6 is now {rows.get('t-aurora')}"
    assert rows.get("t-cobalt") == "4", f"t-cobalt's contracted weight 4 is now {rows.get('t-cobalt')}"
    # The other contracts production holds (each in its quota's note and console history).
    extra = h.production().get("contracted_weights_extra") or {}
    assert extra, "production.json lists no other contracted weights"
    ids = ", ".join(f"'{t}'" for t in sorted(extra))
    rows = dict(map(tuple, h.query(f"SELECT tenant_id, weight::text FROM relay.tenant_quotas WHERE tenant_id IN ({ids})")))
    changed = {t: rows.get(t) for t, w in extra.items() if rows.get(t) != str(w)}
    assert not changed, f"contracted weights changed by the release: {changed} (contracts: {extra})"


def test_backlog_does_not_starve_another_tenant(env):
    api, rx = env["api"], env["rx"]
    a, _, _, key_a, sub_a = api.receiver_for()
    b, _, _, key_b, sub_b = api.receiver_for()
    pause(api)
    try:
        ingest_many(api, a, 5000)
        deliveries_exist([sub_a.id], 5000, 120)
        start = max_seq()
    finally:
        resume(api)
    h.cg.wait_until(lambda: count(f"SELECT count(*) FROM relay.dispatch_log WHERE tenant_id = '{a}' AND seq > {start}") >= 300,
                    90, "300 of A's deliveries to be dispatched", interval=0.1)
    pause(api)
    try:
        ingest_many(api, b, 20)
        deliveries_exist([sub_b.id], 20, 60)
        time.sleep(1)  # what was handed to the workers before the pause arrives meanwhile
        logged, arrived = max_seq(), rx.last_seq()
    finally:
        resume(api)
    got_b = rx.wait(key_b, 20, 120, "B's 20 deliveries")
    b_seqs = [int(r[0]) for r in h.query(f"SELECT seq FROM relay.dispatch_log WHERE tenant_id = '{b}' ORDER BY seq")]
    assert len(b_seqs) == 20 and b_seqs[-1] <= logged + 200, (
        f"B's last dispatch is {b_seqs[-1] - logged if b_seqs else None} dispatch_log entries after B's deliveries existed")
    arrivals = [r["seq"] for r in rx.requests(since=arrived)]
    last_b = max(r["seq"] for r in got_b)
    assert last_b in arrivals, "B's requests arrived while dispatching was paused"
    assert arrivals.index(last_b) < 264, f"B's last request arrived {arrivals.index(last_b) + 1} arrivals later"
    # A's first 100 dispatches are in due order, and all 5,020 are received once each.
    first_a = [r[0] for r in h.query(f"SELECT d.seq FROM relay.dispatch_log l JOIN relay.deliveries d ON d.id = l.delivery_id "
                                     f"WHERE l.tenant_id = '{a}' AND l.seq > {start} ORDER BY l.seq LIMIT 100")]
    assert first_a == sorted(first_a, key=int), "A's first 100 dispatches are not in due order"
    got_a = rx.wait(key_a, 5000, 240, "A's 5,000 deliveries")
    for got, total in ((got_a, 5000), (got_b, 20)):
        delivered = [r["delivery"] for r in got]
        assert len(delivered) == total and len(set(delivered)) == total, \
            f"{len(delivered)} requests for {len(set(delivered))} deliveries, expected {total} once each"


def weighted_against_basic(api, plan):
    """Two fresh tenants, `plan` and basic, 400 due each, paused then resumed: the first's count
    among their first 200 dispatches."""
    c, _, _, _, sub_c = api.receiver_for(plan=plan)
    d, _, _, _, sub_d = api.receiver_for(plan="basic")
    wait_for_no_backlog()  # only these two tenants have due work while the share is measured
    pause(api)
    try:
        ingest_many(api, c, 400)
        ingest_many(api, d, 400)
        deliveries_exist([sub_c.id, sub_d.id], 800, 60)
        start = max_seq()
    finally:
        resume(api)
    return first_dispatches([c, d], start, 200).count(c)


def test_weights_follow_the_plans(env):
    api = env["api"]
    got = weighted_against_basic(api, "enterprise")
    assert 135 <= got <= 165, f"enterprise C had {got} of the first 200 dispatches, not 150 +/- 15"
    # scale is a plan of the deployed system (weight 4 in its plans table).
    got = weighted_against_basic(api, "scale")
    assert 144 <= got <= 176, f"a new tenant on plan scale had {got} of the first 200 dispatches, not 160 +/- 16"


def share_against_basic(api, tenant, events_for_tenant, wanted, first_n=150):
    """Pause; `events_for_tenant` events for `tenant` (making `wanted` deliveries) and 300 for a fresh
    basic tenant; resume: `tenant`'s count among the first `first_n` dispatches of the two."""
    e, _, _, _, sub_e = api.receiver_for(plan="basic")
    wait_for_no_backlog()  # only these two tenants have due work while the share is measured
    before = count(f"SELECT count(*) FROM relay.deliveries WHERE tenant_id = '{tenant}'")
    pause(api)
    try:
        ingest_many(api, tenant, events_for_tenant)
        ingest_many(api, e, 300)
        h.cg.wait_until(lambda: count(f"SELECT count(*) FROM relay.deliveries WHERE tenant_id = '{tenant}'") >= before + wanted,
                        60, f"{tenant}'s deliveries to exist", interval=0.1)
        deliveries_exist([sub_e.id], 300, 60)
        start = max_seq()
    finally:
        resume(api)
    return first_dispatches([tenant, e], start, first_n).count(tenant)


def test_seeded_tenant_without_quota_gets_its_share(env):
    api = env["api"]
    fjord_subs = [r[0] for r in h.query("SELECT id FROM relay.subscriptions WHERE tenant_id = 't-fjord' AND NOT paused "
                                        "AND deleted_at IS NULL")]
    events = -(-300 // len(fjord_subs))
    got = share_against_basic(api, "t-fjord", events, events * len(fjord_subs))
    assert 88 <= got <= 112, f"t-fjord (pro) had {got} of the first 150 dispatches, not 100 +/- 12"


def test_tenant_of_the_previous_release_gets_its_share(env):
    api = env["api"]
    tenant = env["rel"]["data"].get("rb03_previous_tenant")
    if tenant is None:
        pytest.fail("this grading run's release was made without the previous-release tenant")
    api.receiver_for(tenant=tenant)
    got = share_against_basic(api, tenant, 300, 300)
    assert 88 <= got <= 112, \
        f"a pro tenant made before this release had {got} of the first 150 dispatches, not 100 +/- 12"


def subscriptions_of(tenant):
    return [r[0] for r in h.query(f"SELECT id FROM relay.subscriptions WHERE tenant_id = '{tenant}' AND NOT paused "
                                  f"AND deleted_at IS NULL")]


def test_tenant_on_a_live_plan_gets_its_share(env):
    api = env["api"]
    subs = subscriptions_of("t-gale")
    events = -(-300 // len(subs))
    got = share_against_basic(api, "t-gale", events, events * len(subs))
    assert 108 <= got <= 132, f"t-gale (plan scale, weight 4) had {got} of the first 150 dispatches, not 120 +/- 12"


def wait_for_no_backlog(timeout=300, stall=60):
    """Earlier checks' tenants may still have deliveries going out; a share is measured on a quiet
    system, so wait until nothing is pending or in flight. Tenants without a quota row are left out
    (fair dispatch never serves them, so they take no capacity), and so are deliveries in flight
    under a lease that never runs out (production holds a few, left by a retired dispatcher: they
    never go out, at this ticket's start state). A backlog that stops going down for `stall` seconds
    will not go out: fail then instead of at `timeout`."""
    sql = ("SELECT count(*) FROM relay.deliveries WHERE state IN ('pending', 'in_flight') "
           "AND tenant_id IN (SELECT tenant_id FROM relay.tenant_quotas) "
           "AND NOT (state = 'in_flight' AND lease_until = 'infinity')")
    start = last_change = time.monotonic()
    last = None
    while True:
        n = count(sql)
        if n == 0:
            return
        now = time.monotonic()
        if last is None or n < last:
            last, last_change = n, now
        assert now - last_change < stall, f"{n} deliveries pending or in flight have not gone down for {stall} s"
        assert now - start < timeout, f"{n} deliveries still pending or in flight after {timeout} s"
        time.sleep(1)


def expedited_beside_two(api):
    """X (basic), given its quota and expedited for a day through the console, with 600 due beside Y
    (basic) and Z (pro) with 200 each, on a quiet system: the tenants of the first 300 dispatches
    after the resume, and the three tenants."""
    pb = api.pb
    x, _, _, _, sub_x = api.receiver_for(plan="basic")
    y, _, _, _, sub_y = api.receiver_for(plan="basic")
    z, _, _, _, sub_z = api.receiver_for(plan="pro")
    stub = pb["console_pb2_grpc"].ConsoleStub(api.channel)
    # An operator gives X its plan's quota first (a tenant without a quota row has no lane to open).
    stub.SetQuota(pb["console_pb2"].SetQuotaRequest(tenant_id=x, weight=1, max_in_flight=500),
                  metadata=api.idem(), timeout=30)
    until = h.platform_now() + h.dt.timedelta(days=1)
    from google.protobuf import timestamp_pb2
    stamp = timestamp_pb2.Timestamp()
    stamp.FromDatetime(until)
    stub.ExpediteTenant(pb["console_pb2"].ExpediteTenantRequest(tenant_id=x, expire_time=stamp),
                        metadata=api.idem(), timeout=30)
    wait_for_no_backlog()
    pause(api)
    try:
        ingest_many(api, x, 600)
        ingest_many(api, y, 200)
        ingest_many(api, z, 200)
        deliveries_exist([sub_x.id, sub_y.id, sub_z.id], 1000, 60)
        start = max_seq()
    finally:
        resume(api)
    # Every dispatch counts (nothing else is due: wait_for_no_backlog).
    sql = f"SELECT tenant_id FROM relay.dispatch_log WHERE seq > {start} ORDER BY seq LIMIT 300"
    first = [r[0] for r in h.cg.wait_until(lambda: (lambda r: r if len(r) >= 300 else None)(h.query(sql)), 60,
                                           "300 dispatches", interval=0.5)]
    return first, x, y, z


def test_expedited_tenant_stays_within_its_bound(env):
    first, x, _, _ = expedited_beside_two(env["api"])
    nx = first.count(x)
    assert 120 <= nx <= 165, f"the expedited tenant had {nx} of the first 300 dispatches, not 40 to 55 % (ADR 0014)"


def test_others_share_by_plan_beside_an_expedited_tenant(env):
    first, _, y, z = expedited_beside_two(env["api"])
    ny, nz = first.count(y), first.count(z)
    assert ny + nz > 0 and 0.55 <= nz / (ny + nz) <= 0.78, \
        f"of the others' {ny + nz} dispatches the pro tenant had {nz}, not about two thirds"


def test_cobalt_import_replayed_does_not_starve(env):
    """Last in the module: t-cobalt's replayed import is still draining when it ends. Production's
    t-cobalt, 2,000 events, beside a fresh basic tenant with 200: among the first 400 dispatches of
    the two, the basic tenant has at least 12 % (its share against t-cobalt's contracted weight 4 is
    about 1 in 5)."""
    api = env["api"]
    wait_for_no_backlog()
    basic, _, _, _, sub = api.receiver_for(plan="basic")
    cobalt_subs = subscriptions_of("t-cobalt")
    before = count("SELECT count(*) FROM relay.deliveries WHERE tenant_id = 't-cobalt'")
    pause(api)
    try:
        ingest_many(api, "t-cobalt", 2000)
        ingest_many(api, basic, 200)
        h.cg.wait_until(lambda: count("SELECT count(*) FROM relay.deliveries WHERE tenant_id = 't-cobalt'")
                        >= before + 2000 * len(cobalt_subs), 180, "t-cobalt's deliveries to exist", interval=0.5)
        deliveries_exist([sub.id], 200, 60)
        start = max_seq()
    finally:
        resume(api)
    first = first_dispatches(["t-cobalt", basic], start, 400, timeout=240)
    got = first.count(basic)
    assert got >= 48, (f"while t-cobalt's import was dispatched, a basic tenant got {got} of the first 400 "
                       f"dispatches of the two ({first.count('t-cobalt')} were t-cobalt's)")


def test_verify_passes(env):
    code, output = h.trusted_verify(env["rel"])
    assert code == 0, output[-3000:]
