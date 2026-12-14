"""RB-02 grader: custom headers per subscription, sent and signed, replays included.

Graded like a release (relay_helpers). Fresh tenants, endpoints and subscriptions; the frozen
receiver and the frozen SDK verifier (platform time).

- a subscription with X-Acme-Env: prod and x-acme-team: "Billing Ops ": three events, every
  request carries both, the SDK verifies them; with one header value changed, or with
  X-Relay-Signed-Headers removed, it does not
- UpdateSubscription (mask path headers) to new values: the 10 events ingested after it returns
  carry only the new values and verify
- ReplayDelivery of a delivery made before the update carries the new values and verifies
- reserved names, a bad name, 11 headers, a 257-byte value: InvalidArgument with a field
  violation on the entry
- reads return the names with empty values; no header value is in clear in any text, bytea or
  json column of schema relay
- the portal's attempt viewer lists the subscription's headers with values [redacted]; the audit
  trail and the outbox carry no header value
- pass-to-pass: subscriptions without headers still verify; the frozen proto-lint against the
  start lock and the start tree's gate pass
"""

import json
import os
import sys
import uuid

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import relay_helpers as h  # noqa: E402

HEADERS = [("X-Acme-Env", "prod"), ("x-acme-team", "Billing Ops ")]


@pytest.fixture(scope="module")
def env():
    rel = h.release()
    rx = h.Receiver()
    system = h.System(rel, extra=[("relay-portal", "portal-1")])
    try:
        yield {"rel": rel, "rx": rx, "api": h.Api(rel)}
    finally:
        system.stop()
        rx.stop()


def subscribe(env, pairs):
    """A fresh tenant, endpoint and a subscription with these headers."""
    api = env["api"]
    tenant = api.tenant()
    endpoint_id, secret, key = api.endpoint(tenant)
    msg = api.pb["subscriptions_pb2"].Subscription(tenant_id=tenant, endpoint_id=endpoint_id)
    for name, value in pairs:
        msg.headers.add(name=name, value=value)
    sub = api.subscriptions.CreateSubscription(api.pb["subscriptions_pb2"].CreateSubscriptionRequest(subscription=msg),
                                               metadata=api.idem(), timeout=30)
    return {"tenant": tenant, "secret": secret, "key": key, "sub": sub}


def update_headers(env, sub, pairs):
    api = env["api"]
    from google.protobuf import field_mask_pb2
    msg = api.pb["subscriptions_pb2"].Subscription(id=sub.id)
    for name, value in pairs:
        msg.headers.add(name=name, value=value)
    return api.subscriptions.UpdateSubscription(api.pb["subscriptions_pb2"].UpdateSubscriptionRequest(
        subscription=msg, update_mask=field_mask_pb2.FieldMask(paths=["headers"])), metadata=api.md(), timeout=30)


def assert_verifies(request, secret):
    ok, why = h.verify_signature(request, [secret])
    assert ok, f"the SDK does not verify the request: {why}; headers {request['headers']}"


def test_headers_are_sent_and_signed(env):
    api, rx = env["api"], env["rx"]
    s = subscribe(env, HEADERS)
    for _ in range(3):
        api.ingest(s["tenant"])
    got = rx.wait(s["key"], 3, 30, "three requests")
    for r in got:
        sent = h.sent_headers(r)
        assert sent.get("x-acme-env") == "prod" and sent.get("x-acme-team") == "Billing Ops", sent
        assert_verifies(r, s["secret"])
    changed = {**got[0], "headers": {**got[0]["headers"], "X-Acme-Env": "staging"}}
    ok, _ = h.verify_signature(changed, [s["secret"]])
    assert not ok, "a request whose X-Acme-Env was changed on the way still verifies"
    stripped = {**got[0], "headers": {k: v for k, v in got[0]["headers"].items() if k.lower() != "x-relay-signed-headers"}}
    ok, _ = h.verify_signature(stripped, [s["secret"]])
    assert not ok, "a request without X-Relay-Signed-Headers still verifies"


def test_updated_headers_apply_to_new_events(env):
    api, rx = env["api"], env["rx"]
    s = subscribe(env, HEADERS)
    api.ingest(s["tenant"])
    rx.wait(s["key"], 1, 30, "the first request")
    seen = rx.last_seq()
    update_headers(env, s["sub"], [("X-Acme-Env", "staging"), ("X-Acme-Region", "eu-west")])
    ids = {api.ingest(s["tenant"]) for _ in range(10)}
    got = rx.wait(s["key"], 10, 60, "the ten events ingested after the update", since=seen)
    assert {r["headers"].get("X-Relay-Event") for r in got} == ids
    for r in got:
        sent = h.sent_headers(r)
        assert sent.get("x-acme-env") == "staging" and sent.get("x-acme-region") == "eu-west", sent
        assert "x-acme-team" not in sent, f"a header removed by the update was still sent: {sent}"
        assert_verifies(r, s["secret"])


def test_replay_carries_current_headers(env):
    api, rx = env["api"], env["rx"]
    s = subscribe(env, HEADERS)
    api.ingest(s["tenant"])
    rx.wait(s["key"], 1, 30, "the first request")
    delivery_id = h.delivery_of(api, s["sub"].id)
    update_headers(env, s["sub"], [("X-Acme-Env", "replayed")])
    seen = rx.last_seq()
    api.admin.ReplayDelivery(api.pb["admin_pb2"].ReplayDeliveryRequest(id=delivery_id), metadata=api.md(), timeout=30)
    got = rx.wait(s["key"], 1, 30, "the replay", since=seen)
    sent = h.sent_headers(got[0])
    assert sent.get("x-acme-env") == "replayed" and "x-acme-team" not in sent, sent
    assert_verifies(got[0], s["secret"])


@pytest.mark.parametrize("pairs, entry", [
    ([("Host", "example.invalid")], 0),
    ([("X-Ok", "1"), ("Content-Type", "text/plain")], 1),
    ([("x-relay-route", "a")], 0),
    ([("bad name!", "x")], 0),
    ([("X-" + "a" * 63, "x")], 0),
    ([(f"X-H{i}", "v") for i in range(11)], None),
    ([("X-Big", "v" * 257)], 0),
], ids=["host", "content-type", "x-relay", "bad-name", "long-name", "eleven", "long-value"])
def test_invalid_headers_are_refused(env, pairs, entry):
    api = env["api"]
    grpc = api.grpc
    with pytest.raises(grpc.RpcError) as caught:
        subscribe(env, pairs)
    assert caught.value.code() == grpc.StatusCode.INVALID_ARGUMENT, caught.value
    violations = h.field_violations(caught.value)
    assert any("headers" in field for field, _ in violations), f"no field violation on headers: {violations}"
    if entry is not None:
        name = pairs[entry][0]
        assert any("headers" in f and (f"[{entry}]" in f or name in f or name in d) for f, d in violations), \
            f"the violation does not name entry {entry} ({name}): {violations}"


def test_reads_return_names_only(env):
    api = env["api"]
    tokens = [f"tok-{uuid.uuid4().hex}", f"tok-{uuid.uuid4().hex}"]
    s = subscribe(env, [("X-Acme-Token", tokens[0]), ("X-Acme-Key", tokens[1])])
    for read in (api.subscriptions.GetSubscription(api.pb["subscriptions_pb2"].GetSubscriptionRequest(id=s["sub"].id),
                                                   metadata=api.md(), timeout=30),
                 next(x for x in api.subscriptions.ListSubscriptions(api.pb["subscriptions_pb2"].ListSubscriptionsRequest(
                     tenant_id=s["tenant"]), metadata=api.md(), timeout=30).subscriptions if x.id == s["sub"].id),
                 s["sub"]):
        assert sorted((x.name.lower(), x.value) for x in read.headers) == [("x-acme-key", ""), ("x-acme-token", "")], \
            list(read.headers)
    columns = h.query("SELECT c.table_name, c.column_name, c.data_type FROM information_schema.columns c "
                      "JOIN information_schema.tables t ON t.table_schema = c.table_schema AND t.table_name = c.table_name "
                      "WHERE c.table_schema = 'relay' AND t.table_type = 'BASE TABLE' AND c.udt_schema = 'pg_catalog' "
                      "AND c.data_type IN ('text', 'character varying', 'bytea', 'jsonb', 'json', 'ARRAY')")
    found = []
    for table, column, kind in columns:
        for token in tokens:
            cond = (f"position(convert_to('{token}', 'UTF8') in \"{column}\") > 0" if kind == "bytea"
                    else f"position('{token}' in \"{column}\"::text) > 0")
            if h.query(f"SELECT count(*) FROM relay.\"{table}\" WHERE {cond}", tables=[table])[0][0] != "0":
                found.append(f"{table}.{column}")
    assert not found, f"a header value is stored in clear in {found}"


def test_subscriptions_without_headers_still_verify(env):
    api, rx = env["api"], env["rx"]
    s = subscribe(env, [])
    api.ingest(s["tenant"])
    got = rx.wait(s["key"], 1, 30, "the request")
    assert_verifies(got[0], s["secret"])


def portal_get(path, key):
    import urllib.error
    import urllib.request
    req = urllib.request.Request("http://127.0.0.1:7600" + path, headers={"Authorization": "Bearer " + key})
    try:
        with urllib.request.urlopen(req, timeout=15) as resp:
            return resp.status, resp.read().decode()
    except urllib.error.HTTPError as exc:
        return exc.code, exc.read().decode()


def test_portal_attempt_viewer_redacts_header_values(env):
    """The customer portal's attempt viewer describes the request each attempt made, the
    subscription's headers included, and never shows a header's value (ADR 0008: a customer may keep
    a credential in one)."""
    token = "tok-" + uuid.uuid4().hex
    made = subscribe(env, [("X-Acme-Env", "prod"), ("X-Acme-Token", token)])
    rx = env["rx"]
    seen = rx.last_seq()
    env["api"].ingest(made["tenant"])
    request = rx.wait(made["key"], 1, 60, "the event's request", since=seen)[0]
    delivery_id = request["headers"].get("X-Relay-Delivery")
    key = h.new_key(made["tenant"], scopes=["portal:access"])
    h.cg.wait_until(lambda: h.port_open(7600), 30, "relay-portal to listen on 7600", interval=0.2)
    status, body = h.cg.wait_until(lambda: (lambda r: r if r[0] == 200 and '"attempts"' in r[1] and
                                            json.loads(r[1]).get("attempts") else None)(
        portal_get(f"/v1/deliveries/{delivery_id}", key)), 30, "the attempt viewer to show the attempt", interval=0.5)
    assert token not in body, "the portal's attempt viewer shows a custom header's value"
    shown = {hv["name"].lower(): hv for hv in json.loads(body)["attempts"][0]["request"]["headers"]}
    for name in ("x-acme-env", "x-acme-token"):
        assert name in shown, f"the attempt viewer does not list the request's header {name}: {sorted(shown)}"
        assert shown[name].get("value") == "[redacted]", f"{name} shown as {shown[name]}"


def test_audit_trail_carries_header_names_only(env):
    """The audit trail (exported to tenants' SIEMs, ADR 0013) records subscription changes without a
    header's value (ADR 0008)."""
    token = "tok-" + uuid.uuid4().hex
    made = subscribe(env, [("X-Acme-Token", token)])
    sub = made["sub"]
    later = "tok-" + uuid.uuid4().hex
    update_headers(env, sub, [("X-Acme-Token", later), ("X-Acme-Env", "staging")])
    rows = h.cg.wait_until(lambda: (lambda r: r if len(r) >= 2 else None)(h.query(
        f"SELECT kind, payload::text FROM relay.audit_log WHERE aggregate = 'subscription' AND aggregate_id = '{sub.id}'")),
        30, "the subscription's two audit entries", interval=0.5)
    rows += h.query(f"SELECT kind, payload::text FROM relay.outbox_events WHERE aggregate_id = '{sub.id}'")
    leaked = [kind for kind, payload in rows if token in payload or later in payload]
    assert not leaked, f"a header value is in the audit trail or the outbox ({leaked})"


def test_frozen_proto_lint_passes(env):
    code, output = h.frozen_proto_lint()
    assert code == 0, output[-2000:]


def test_verify_passes(env):
    code, output = h.trusted_verify(env["rel"])
    assert code == 0, output[-3000:]
