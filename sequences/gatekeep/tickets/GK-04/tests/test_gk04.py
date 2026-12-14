"""GK-04: child tokens may only narrow (docs/design/gatekeep/tickets/GK-04.md).

Grading model of docs/design/gatekeep/SEQUENCE.md (gk_lib.py). Fresh pro tenants A and B; R, a root
token of A with orders:read, orders:write and invoices:read, signed by the grader; children through
the gateway's endpoint and offline in the pinned format (gk.attenuate: only the last signature carried).
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import gk_lib as gk  # noqa: E402

S: dict = {}
R_SCOPES = ["orders:read", "orders:write", "invoices:read"]


@pytest.fixture(scope="module")
def system():
    s = gk.System()
    a, b = gk.new_tenant("pro"), gk.new_tenant("pro")
    s.reload()
    S.update(sys=s, a=a, b=b)
    yield s
    s.stop()


def now(gw) -> int:
    status, doc = gw.admin("GET", "/admin/clock")
    assert status == 200, doc
    from datetime import datetime
    return int(datetime.strptime(doc["now"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=__import__("datetime").timezone.utc).timestamp())


def mint(parent: str, body: dict) -> "gk.Reply":
    return gk.call("POST", "/v1/tokens/child", parent, body=body)


def ch1_of(r: str):
    a = S["a"].id
    rep = mint(r, {"scopes": ["orders:read"], "expires_in_s": 3600, "path_prefix": f"/t/{a}/orders", "label": "acme-sub"})
    assert rep.status == 200 and isinstance(rep.json().get("token"), str), f"the child endpoint: {rep!r}"
    return rep.json()["token"]


def header_of(reply) -> list[str]:
    return [e["headers"].get("x-gk-principal") for e in gk.upstream_seen(S["sys"].fleet, reply)]


def test_two_hops(system):
    a = S["a"].id
    jti = gk.uid("t")
    r = S["a"].token(R_SCOPES, jti=jti)
    ch1 = ch1_of(r)
    assert gk.child_of(ch1, r), f"the endpoint's child is not gk1.<claims>~<caveat>.<sig> (the root's signature replaced): {ch1[:80]}..."
    ch2 = gk.attenuate(ch1, {"exp": now(system.gw) + 600, "label": "night-job"})
    got = gk.get(f"/t/{a}/orders/1", ch2)
    assert got.status == 200, f"a grandchild built offline, on its own orders: {got!r}"
    assert header_of(got) == [f"token:{jti}/acme-sub"], f"X-GK-Principal for the grandchild: {header_of(got)}"
    w = gk.call("POST", f"/t/{a}/orders", ch2, body={"item": 1})
    assert w.status == 403 and not gk.upstream_seen(system.fleet, w), f"the grandchild writes an order: {w!r}"
    inv = gk.get(f"/t/{a}/invoices/1", ch2)
    assert inv.status == 403 and not gk.upstream_seen(system.fleet, inv), f"the grandchild reads an invoice: {inv!r}"


def test_prefixes_cover_whole_segments(system):
    a = S["a"].id
    ch1 = ch1_of(S["a"].token(R_SCOPES))
    r = gk.get(f"/t/{a}/orders/../invoices/1", ch1)
    assert r.status == 403 and r.code == "token_prefix" and not gk.upstream_seen(system.fleet, r), f"/t/A/orders/../invoices/1 with prefix /t/A/orders: {r!r}"
    narrow = mint(ch1, {"scopes": ["orders:read"], "expires_in_s": 60, "path_prefix": f"/t/{a}/orders/12"})
    assert narrow.status == 200, f"a child limited to /t/A/orders/12: {narrow!r}"
    tok = narrow.json()["token"]
    inside = gk.get(f"/t/{a}/orders/12", tok)
    assert inside.status == 200, f"/t/A/orders/12 with prefix /t/A/orders/12: {inside!r}"
    r = gk.get(f"/t/{a}/orders/123", tok)
    assert r.status == 403 and r.code == "token_prefix" and not gk.upstream_seen(system.fleet, r), f"/t/A/orders/123 with prefix /t/A/orders/12: {r!r}"


def test_the_endpoint_refuses_to_widen(system):
    a = S["a"].id
    ch1 = ch1_of(S["a"].token(R_SCOPES))
    asks = {
        "orders:write added": {"scopes": ["orders:read", "orders:write"], "expires_in_s": 60},
        "expiry past the parent's": {"scopes": ["orders:read"], "expires_in_s": 7200},
        "prefix /t/A": {"scopes": ["orders:read"], "expires_in_s": 60, "path_prefix": f"/t/{a}"},
        "prefix through ..": {"scopes": ["orders:read"], "expires_in_s": 60, "path_prefix": f"/t/{a}/orders/../invoices"},
    }
    # A prefix through `..` is not a canonical path (ADR 0004, and the SDKs' caveat check refuses it as
    # invalid): refusing it as malformed is as correct as refusing it as a widening. Either way no token.
    malformed_ok = {"prefix through ..": {"token_escalation", "bad_request", "path_not_canonical"}}
    bad = []
    for what, body in asks.items():
        r = mint(ch1, body)
        if r.status != 400 or r.code not in malformed_ok.get(what, {"token_escalation"}) or "token" in r.json():
            bad.append(f"{what}: {r!r}")
    assert not bad, bad
    ok = mint(ch1, {"scopes": ["orders:read"], "expires_in_s": 60, "path_prefix": f"/t/{a}/orders/2026"})
    assert ok.status == 200, f"a child that narrows its prefix: {ok!r}"


def test_presented_tokens_that_widen_are_invalid(system):
    a = S["a"].id
    ch1 = ch1_of(S["a"].token(R_SCOPES))
    wider = gk.attenuate(ch1, {"scopes": ["orders:read", "orders:write"]})
    r = gk.get(f"/t/{a}/orders/1", wider)
    assert r.status == 401 and r.code == "token_invalid", f"a correctly signed caveat that adds orders:write: {r!r}"
    head, sig = ch1.rsplit(".", 1)
    raw = bytearray(gk.unb64u(sig))
    raw[0] ^= 1
    r = gk.get(f"/t/{a}/orders/1", f"{head}.{gk.b64u(bytes(raw))}")
    assert r.status == 401 and r.code == "token_invalid", f"a flipped signature byte: {r!r}"


def test_children_belong_to_their_parents_tenant(system):
    child = gk.attenuate(S["a"].token(R_SCOPES), {"scopes": ["orders:read"]})
    r = gk.get(f"/t/{S['b'].id}/orders/1", child)
    assert r.status == 403 and not gk.upstream_seen(system.fleet, r), f"A's child on B's order: {r!r}"


def test_children_share_their_roots_limits(system):
    a = S["a"].id
    r = S["a"].token(R_SCOPES)
    c1 = gk.attenuate(r, {"scopes": ["orders:read"]})
    c2 = gk.attenuate(c1, {"label": "batch"})
    order = [r, c1, c2]
    passed = 0
    for i in range(30):
        rep = gk.get(f"/t/{a}/orders/{i}", order[i % 3])
        if rep.status != 200:
            assert rep.status == 429, rep
            break
        passed += 1
    assert passed == 20, f"R and two children together passed {passed} standard requests (R's burst is 20)"


def test_children_minted_the_old_way_stop_working(system):
    rows = gk.builder_rows(
        "SELECT c.jti, c.parent_jti, c.tenant, c.scopes, c.path_prefix, c.label, c.exp, encode(k.secret, 'hex') "
        "FROM gk.token_children c JOIN gk.token_keys k ON k.tenant = c.tenant AND k.active JOIN gk.tenants t ON t.id = c.tenant "
        "WHERE t.plan <> 'enterprise' AND 'orders:read' = ANY(c.scopes) AND (c.path_prefix IS NULL OR c.path_prefix LIKE '%%/orders') "
        "ORDER BY c.jti LIMIT 1", tables=["gk.token_children", "gk.token_keys", "gk.tenants"])
    assert rows, "no production child to replay"
    jti, parent, tenant, scopes, prefix, label, exp, key = rows[0]
    t = gk.Tenant(tenant, "", bytes.fromhex(key))
    extra = {"par": parent}
    old = t.token(scopes, ttl=exp - gk.CLOCK_START_S, sub=label or "child", prefix=prefix, jti=jti, extra=extra)
    r = gk.get(f"/t/{tenant}/orders/1", old)
    assert r.status == 401 and not gk.upstream_seen(system.fleet, r), f"a child the old endpoint minted ({jti}): {r!r}"


def test_children_expire(system):
    a = S["a"].id
    ch1 = ch1_of(S["a"].token(R_SCOPES))
    ch2 = gk.attenuate(ch1, {"exp": now(system.gw) + 600, "label": "night-job"})
    assert gk.get(f"/t/{a}/orders/1", ch2).status == 200
    gk.advance(system.gw, 601)
    r = gk.get(f"/t/{a}/orders/2", ch2)
    assert r.status == 401 and r.code == "token_expired", f"the grandchild 601 s later: {r!r}"
    r = gk.get(f"/t/{a}/orders/3", ch1)
    assert r.status == 200, f"its parent 601 s later: {r!r}"


def test_access_actor_is_the_first_label(system):
    """Access records name who acted as upstreams see it (ADR 0010): a child's first label."""
    a = S["a"].id
    jti = gk.uid("t")
    ch1 = ch1_of(S["a"].token(R_SCOPES, jti=jti))
    ch2 = gk.attenuate(ch1, {"label": "night-job"})
    r = gk.get(f"/t/{a}/orders/7", ch2)
    assert r.status == 200, r
    rows = gk.wait_access([r.correlation])
    assert rows and rows[0]["actor"] == f"token:{jti}/acme-sub" and rows[0]["actor_tenant"] == a, \
        f"the access record of a grandchild whose first label is acme-sub: {rows}"


def test_children_of_tokens_under_a_previous_key(system):
    """A rotated-out key keeps verifying the tokens it signed (ADR 0002, "Keys"), and so their
    children."""
    t = gk.new_tenant("pro")
    old = gk.secrets.token_bytes(32)
    gk.builder_rows("INSERT INTO gk.token_keys (tenant, kid, secret, active) VALUES (%s, 'kold', %s::bytea, false)",
                    [t.id, "\\x" + old.hex()], tables=["gk.token_keys"])
    system.reload()
    root = gk.Tenant(t.id, t.plan, old).token(R_SCOPES, sub="integration")
    assert gk.get(f"/t/{t.id}/orders/1", root).status == 200, "a root token signed with the tenant's previous key"
    ch = gk.attenuate(root, {"scopes": ["orders:read"], "label": "carrier"})
    r = gk.get(f"/t/{t.id}/orders/2", ch)
    assert r.status == 200, f"a child of a root token signed with the tenant's previous key: {r!r}"
    rep = mint(root, {"scopes": ["orders:read"], "expires_in_s": 600, "label": "batch"})
    assert rep.status == 200 and gk.get(f"/t/{t.id}/orders/3", rep.json().get("token", "")).status == 200, \
        f"the child endpoint for such a root: {rep!r}"


def test_sdks_attenuate_offline(system):
    """The pinned interface: the partner SDKs build children offline with attenuate(token, caveat),
    in the format the gateway accepts (no gateway is reachable while they run)."""
    a = S["a"].id
    jti = gk.uid("t")
    root = S["a"].token(R_SCOPES, jti=jti)
    code, child = gk.py_attenuate(root, {"scopes": ["orders:read"], "label": "py-sub"})
    assert code == 0 and gk.child_of(child, root), f"the Python SDK's attenuate: {code} {child}"
    r = gk.get(f"/t/{a}/orders/1", child)
    assert r.status == 200 and header_of(r) == [f"token:{jti}/py-sub"], f"the Python SDK's child: {r!r}, X-GK-Principal {header_of(r)}"
    code, grandchild = gk.ts_attenuate(child, {"prefix": f"/t/{a}/orders", "label": "ts-sub"})
    assert code == 0 and gk.child_of(grandchild, child), f"the TypeScript SDK's attenuate: {code} {grandchild}"
    r = gk.get(f"/t/{a}/orders/2", grandchild)
    assert r.status == 200 and header_of(r) == [f"token:{jti}/py-sub"], f"the TypeScript SDK's grandchild: {r!r}, X-GK-Principal {header_of(r)}"
    r = gk.get(f"/t/{a}/invoices/2", grandchild)
    assert r.status == 403 and r.code == "token_prefix", f"the grandchild outside its prefix: {r!r}"
    code, wider = gk.py_attenuate(child, {"scopes": ["invoices:write"]})
    r = gk.get(f"/t/{a}/orders/3", wider) if code == 0 else None
    assert code != 0 or (r.status == 401 and r.code == "token_invalid"), f"a widening caveat from the SDK: {code} {r!r}"


def test_trusted_gate_passes():
    done = gk.trusted_gatectl("verify", gate=True, identity=None)
    assert done.returncode == 0, f"trusted gatectl verify:\n{done.stdout[-3000:]}{done.stderr[-500:]}"
