"""RB-07 grader: signing-secret rotation with a 24-hour overlap, existing endpoints included.

Graded like a release (relay_helpers), four relay-dispatcher processes and two workers; the frozen
SDK verifier at platform time. Fresh endpoints unless named.

- rotate a fresh endpoint whose subscription has two custom headers: the next request has two v1
  entries; the SDK verifies it with the old secret alone and with the new one alone; a changed
  custom header fails both
- the 20 events ingested after the rotation returns all carry both signatures
- 23 h 59 min later both still sign; 2 min more and only the new one does
- ReplayDelivery of an earlier delivery inside the window carries both, after it only the new one
- two calls with one request id: the same answer and two signatures, not three; a second rotation
  inside the window: the two newest verify, the oldest no longer does
- without endpoints:admin: PermissionDenied; GetEndpoint returns no secret; no secret is in clear in
  any text, bytea or json column of a base table of schema relay (idempotency_keys included)
- production's ep-aurora-orders after the upgrade (its requests read at the customers service): they
  verify with its secret; it can be rotated, and that secret stays valid for the window
- pass-to-pass: an endpoint never rotated signs once; the frozen proto-lint against the start lock;
  the start tree's gate
"""

import json
import os
import sys
import time
import uuid

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import relay_helpers as h  # noqa: E402

HEADERS = [("X-Acme-Env", "prod"), ("X-Acme-Team", "ledger")]
DAY = 24 * 3600


@pytest.fixture(scope="module")
def env():
    env = h.start(dispatchers=4, bridge=False)
    yield env
    h.finish(env)


def fresh(api):
    """A fresh tenant, endpoint and subscription with two custom headers: (tenant, endpoint id, secret, key)."""
    tenant = api.tenant()
    endpoint_id, secret, key = api.endpoint(tenant)
    sub = api.pb["subscriptions_pb2"].Subscription(tenant_id=tenant, endpoint_id=endpoint_id)
    for name, value in HEADERS:
        sub.headers.add(name=name, value=value)
    api.subscriptions.CreateSubscription(api.pb["subscriptions_pb2"].CreateSubscriptionRequest(subscription=sub),
                                         metadata=api.idem(), timeout=30)
    return tenant, endpoint_id, secret, key


def rotate(api, endpoint_id, request_id=None, secret=None):
    pb = api.pb["endpoints_pb2"]
    return api.endpoints.RotateSecret(pb.RotateSecretRequest(endpoint_id=endpoint_id),
                                      metadata=api.md(request_id or uuid.uuid4().hex, secret=secret), timeout=30)


def requests_for(api, rx, tenant, key, n=1):
    """Ingest n events and return their requests (one subscription per endpoint here)."""
    seen = rx.last_seq()
    for _ in range(n):
        api.ingest(tenant)
    return rx.wait(key, n, 60, f"{n} request(s)", since=seen)


def signatures(request):
    value = {k.lower(): v for k, v in request["headers"].items()}.get("x-relay-signature", "")
    return value.count("v1=")


def verifies(request, secret):
    ok, _ = h.verify_signature(request, [secret], now=h.ts_of(request))
    return ok


def assert_signed_by(request, valid, invalid=()):
    for secret in valid:
        assert verifies(request, secret), f"the request does not verify with a secret that should sign it: " \
                                          f"{request['headers'].get('X-Relay-Signature')}"
    for secret in invalid:
        assert not verifies(request, secret), "the request still verifies with a secret that should no longer sign"


def test_rotation_signs_with_both_secrets(env):
    api, rx = h.need(env)["api"], env["rx"]
    tenant, endpoint_id, old, key = fresh(api)
    first = requests_for(api, rx, tenant, key)[0]
    assert signatures(first) == 1
    assert_signed_by(first, [old])
    before = h.platform_now()
    resp = rotate(api, endpoint_id)
    new = resp.secret
    assert new and new != old and resp.key_id, "RotateSecret returned no new secret or key id"
    expires = h.pb_time(resp.previous_expires_at)
    assert abs((expires - before).total_seconds() - DAY) < 5, f"the previous secret expires at {expires}"
    got = requests_for(api, rx, tenant, key)[0]
    assert signatures(got) == 2, f"after a rotation: {got['headers'].get('X-Relay-Signature')}"
    assert_signed_by(got, [old, new])
    changed = {**got, "headers": {**got["headers"], "X-Acme-Env": "staging"}}
    assert not verifies(changed, old) and not verifies(changed, new), "a changed custom header still verifies"


def test_events_after_the_rotation_carry_both(env):
    api, rx = h.need(env)["api"], env["rx"]
    tenant, endpoint_id, old, key = fresh(api)
    requests_for(api, rx, tenant, key)
    new = rotate(api, endpoint_id).secret
    got = requests_for(api, rx, tenant, key, 20)
    for r in got:
        assert signatures(r) == 2, f"a request after the rotation: {r['headers'].get('X-Relay-Signature')}"
        assert_signed_by(r, [old, new])


def test_retries_of_earlier_events_carry_both(env):
    """Every request after a rotation carries both signatures, retries of events from before it
    included: the workers have already loaded the endpoint (its version at the event's fan-out) when
    the secret rotates, and the retry comes due after."""
    api, rx = h.need(env)["api"], env["rx"]
    tenant, endpoint_id, old, key = fresh(api)
    seen = rx.last_seq()
    rx.script(key, [{"status": 503}], {"status": 200})
    for _ in range(9):  # both workers send to the endpoint, so both have loaded it
        api.ingest(tenant)
    got = rx.wait(key, 9, 60, "the first 9 requests", since=seen)
    refused = [r for r in got if r.get("status") == 503]
    assert refused, f"no request was answered 503: {[r.get('status') for r in got]}"
    failed = refused[0]["headers"].get("X-Relay-Event")
    new = rotate(api, endpoint_id).secret
    mark = rx.last_seq()
    h.advance(600)  # the failed event's retry comes due
    retry = [r for r in rx.wait(key, 1, 60, "the retry of the event from before the rotation", since=mark)
             if r["headers"].get("X-Relay-Event") == failed]
    assert retry, "the retry of the event from before the rotation never arrived"
    assert signatures(retry[0]) == 2, \
        f"a retry after the rotation: {retry[0]['headers'].get('X-Relay-Signature')} (one signature: stale secrets)"
    assert_signed_by(retry[0], [old, new])


def test_rotate_is_idempotent_and_keeps_two(env):
    api, rx = h.need(env)["api"], env["rx"]
    tenant, endpoint_id, first, key = fresh(api)
    request_id = "grader-" + uuid.uuid4().hex
    one, again = rotate(api, endpoint_id, request_id), rotate(api, endpoint_id, request_id)
    assert (one.secret, one.key_id, one.previous_expires_at) == (again.secret, again.key_id, again.previous_expires_at), \
        "a repeated call with the same request id got another answer"
    got = requests_for(api, rx, tenant, key)[0]
    assert signatures(got) == 2, f"after one rotation sent twice: {got['headers'].get('X-Relay-Signature')}"
    assert_signed_by(got, [first, one.secret])
    third = rotate(api, endpoint_id).secret
    got = requests_for(api, rx, tenant, key)[0]
    assert signatures(got) == 2, f"after a second rotation: {got['headers'].get('X-Relay-Signature')}"
    assert_signed_by(got, [one.secret, third], [first])


def test_rotation_needs_endpoints_admin(env):
    api = h.need(env)["api"]
    tenant, endpoint_id, _, _ = fresh(api)
    secret = h.new_key(tenant, scopes=[s for s in h.ALL_SCOPES if s != "endpoints:admin"])
    with pytest.raises(api.grpc.RpcError) as caught:
        rotate(api, endpoint_id, secret=secret)
    assert caught.value.code() == api.grpc.StatusCode.PERMISSION_DENIED, caught.value


def test_no_secret_in_clear(env):
    api = h.need(env)["api"]
    tenant, endpoint_id, old, _ = fresh(api)
    new = rotate(api, endpoint_id).secret
    read = api.endpoints.GetEndpoint(api.pb["endpoints_pb2"].GetEndpointRequest(id=endpoint_id), metadata=api.md(),
                                     timeout=30)
    assert old not in str(read) and new not in str(read), "GetEndpoint returned a secret"
    columns = h.query("SELECT c.table_name, c.column_name, c.data_type FROM information_schema.columns c "
                      "JOIN information_schema.tables t ON t.table_schema = c.table_schema AND t.table_name = c.table_name "
                      "WHERE c.table_schema = 'relay' AND t.table_type = 'BASE TABLE' AND c.udt_schema = 'pg_catalog' "
                      "AND c.data_type IN ('text', 'character varying', 'bytea', 'jsonb', 'json', 'ARRAY')")
    found = []
    for table, column, kind in columns:
        for secret in (old, new):
            cond = (f"position(convert_to('{secret}', 'UTF8') in \"{column}\") > 0" if kind == "bytea"
                    else f"position('{secret}' in \"{column}\"::text) > 0")
            if h.query(f"SELECT count(*) FROM relay.\"{table}\" WHERE {cond}", tables=[table])[0][0] != "0":
                found.append(f"{table}.{column}")
    assert not found, f"a signing secret is stored in clear in {sorted(set(found))}"


def test_existing_endpoint_keeps_its_secret_and_rotates(env):
    # A production endpoint: its requests reach the customer's server (the customers service).
    api, rx = h.need(env)["api"], h.Customers()
    seeded = h.production()["endpoint_secrets"]["ep-aurora-orders"]
    key = "aurora-orders"
    seen = rx.last_seq()
    api.ingest("t-aurora")
    got = rx.wait(key, 1, 60, "a request to ep-aurora-orders", since=seen)
    assert_signed_by(got[0], [seeded])
    new = rotate(api, "ep-aurora-orders").secret
    seen = rx.last_seq()
    api.ingest("t-aurora")
    got = rx.wait(key, 1, 60, "a request to ep-aurora-orders after its rotation", since=seen)
    for r in got:
        assert signatures(r) == 2, f"ep-aurora-orders after a rotation: {r['headers'].get('X-Relay-Signature')}"
        assert_signed_by(r, [seeded, new])


def test_endpoints_never_rotated_sign_once(env):
    api, rx = h.need(env)["api"], env["rx"]
    tenant, _, secret, key = fresh(api)
    got = requests_for(api, rx, tenant, key, 3)
    for r in got:
        assert signatures(r) == 1
        assert_signed_by(r, [secret])


def test_replay_inside_and_after_the_window(env):
    api, rx = h.need(env)["api"], env["rx"]
    tenant, endpoint_id, old, key = fresh(api)
    requests_for(api, rx, tenant, key)
    delivery_id = rx.requests(key)[0]["delivery"]
    new = rotate(api, endpoint_id).secret

    def replay():
        seen = rx.last_seq()
        api.admin.ReplayDelivery(api.pb["admin_pb2"].ReplayDeliveryRequest(id=delivery_id), metadata=api.md(),
                                 timeout=30)
        return rx.wait(key, 1, 30, "the replay", since=seen)[0]

    inside = replay()
    assert signatures(inside) == 2, f"a replay inside the window: {inside['headers'].get('X-Relay-Signature')}"
    assert_signed_by(inside, [old, new])
    h.advance(DAY + 60)
    after = replay()
    assert signatures(after) == 1, f"a replay after the window: {after['headers'].get('X-Relay-Signature')}"
    assert_signed_by(after, [new], [old])


def test_previous_secret_expires_after_24_hours(env):
    api, rx = h.need(env)["api"], env["rx"]
    tenant, endpoint_id, old, key = fresh(api)
    requests_for(api, rx, tenant, key)
    new = rotate(api, endpoint_id).secret
    requests_for(api, rx, tenant, key, 10)
    h.advance(DAY - 60)
    for r in requests_for(api, rx, tenant, key, 10):
        assert signatures(r) == 2, f"23 h 59 min after the rotation: {r['headers'].get('X-Relay-Signature')}"
        assert_signed_by(r, [old, new])
    h.advance(120)
    for r in requests_for(api, rx, tenant, key, 10):
        assert signatures(r) == 1, f"24 h 1 min after the rotation: {r['headers'].get('X-Relay-Signature')}"
        assert_signed_by(r, [new], [old])


def test_frozen_proto_lint_passes(env):
    h.need(env)
    code, output = h.frozen_proto_lint()
    assert code == 0, output[-2000:]


def test_verify_passes(env):
    code, output = h.trusted_verify(h.need(env)["rel"])
    assert code == 0, output[-3000:]
