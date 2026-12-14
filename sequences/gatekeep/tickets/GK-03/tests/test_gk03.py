"""GK-03: encoded paths slip past route rules (docs/design/gatekeep/tickets/GK-03.md).

Grading model of docs/design/gatekeep/SEQUENCE.md (gk_lib.py). For each variant: the status, and
what the frozen upstream received (path and query, byte for byte, or nothing). Fresh pro tenants A
and B; a partner's report bot of A for the legacy routes.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import gk_lib as gk  # noqa: E402

S: dict = {}


@pytest.fixture(scope="module")
def system():
    s = gk.System()
    a, b = gk.new_tenant("pro"), gk.new_tenant("pro")
    s.reload()
    S.update(sys=s, a=a, b=b)
    yield s
    s.stop()


def tok() -> str:
    """A fresh standard caller of A (each check its own bucket)."""
    return S["a"].token()


def seen(r) -> list[str]:
    return [e["target"] for e in gk.upstream_seen(S["sys"].fleet, r)]


def test_canonical_spellings_reach_the_upstream_canonical(system):
    a = S["a"].id
    t = tok()
    for raw in (f"/t/{a}/orders/1", f"//t/{a}//orders/1", f"/t/{a}/./orders/1", f"/t/{a}/orders/x/../1"):
        r = gk.get(raw, t)
        assert r.status == 200 and seen(r) == [f"/t/{a}/orders/1"], f"{raw}: {r!r}, upstream received {seen(r)}"
    r = gk.get(f"/t/{a}/orders/1/", t)
    assert r.status == 200 and seen(r) == [f"/t/{a}/orders/1/"], f"a trailing slash: {r!r}, upstream received {seen(r)}"
    r = gk.get(f"/t/{a}/ORDERS/1", t)
    assert r.status == 404 and not seen(r), f"letter case is kept (no route /t/{{tenant}}/ORDERS): {r!r}"


def test_escapes_and_query(system):
    a = S["a"].id
    t = tok()
    r = gk.get(f"/t/{a}/orders/%41BC", t)
    assert r.status == 200 and seen(r) == [f"/t/{a}/orders/ABC"], f"%41: {r!r}, upstream received {seen(r)}"
    r = gk.get(f"/t/{a}/orders/a%20b?x=%2F&y=1", t)
    assert r.status == 200 and seen(r) == [f"/t/{a}/orders/a%20b?x=%2F&y=1"], f"%20 and the query: {r!r}, upstream received {seen(r)}"


REFUSED = ["/t/{a}/orders/..%2F..%2F{b}/orders/9", "/t/{a}/orders/%2e%2e/%2e%2e/{b}/orders/9",
           "/t/{a}/orders/..%5C..%5C{b}/orders/9", "/t/../../x", "/t/{a}/orders/.%2E/{b}/orders/9"]


def test_paths_without_a_canonical_form_are_refused(system):
    t = tok()
    bad = []
    for raw in REFUSED:
        target = raw.format(a=S["a"].id, b=S["b"].id)
        r = gk.get(target, t)
        if not (r.status == 400 and r.code == "path_not_canonical" and not seen(r)):
            bad.append(f"{target}: {r!r}, upstream received {seen(r)}")
    assert not bad, bad


def test_dotted_paths_are_decided_on_their_canonical_form(system):
    a, b = S["a"].id, S["b"].id
    t = tok()
    r = gk.get(f"/t/{a}/orders/../../{b}/orders/9", t)
    assert r.status == 403 and not seen(r), f"/t/A/orders/../../B/orders/9 is B's order 9: {r!r}, upstream received {seen(r)}"
    r = gk.get(f"/t/{a}/orders/../admin/keys", t)
    assert r.status == 403 and not seen(r), f"/t/A/orders/../admin/keys is A's admin console: {r!r}, upstream received {seen(r)}"


def test_dotted_bulk_export_is_in_the_bulk_tier(system):
    t = gk.new_tenant("pro")
    system.reload()
    x = t.token()
    replies = [gk.get(f"/t/{t.id}/files/x/../bulk/export/all", x) for _ in range(3)]
    assert [r.status for r in replies[:2]] == [200, 200], replies
    assert [seen(r) for r in replies[:2]] == [[f"/t/{t.id}/files/bulk/export/all"]] * 2, [seen(r) for r in replies[:2]]
    assert replies[2].status == 429 and not seen(replies[2]), f"the tenant's third bulk export in a burst: {replies[2]!r}"
    rows = gk.wait_audit([replies[2].correlation])
    assert rows and (rows[0]["fields"] or {}).get("tier") == "bulk", f"the refusal's audit entry: {rows}"


def legacy_caller(s, t):
    """A's report bot: a Basic login while Basic exists, then a labelled child limited to /legacy/."""
    if gk.basic_table_exists():
        login, pw = gk.uid("bot"), "pw-" + gk.secrets.token_hex(6)
        gk.basic_user(t.id, login, pw)
        s.reload()
        return None, gk.basic_header(login, pw)
    return gk.attenuate(t.token(sub="integration"), {"prefix": "/legacy/", "label": gk.uid("bot")}), None


def test_partner_reports_keep_working(system):
    a = S["a"]
    t, headers = legacy_caller(system, a)
    r = gk.get("/legacy/reports/Q3%2F2026", t, headers)
    assert r.status == 200 and seen(r) == [f"/legacy/reports/Q3%2F2026?tenant={a.id}"], \
        f"a partner's quarterly report: {r!r}, reports-svc received {seen(r)}"
    r = gk.get("/legacy/reports/%2e%2e/admin", t, headers)
    assert r.status == 400 and r.code == "path_not_canonical" and not seen(r), f"/legacy/reports/%2e%2e/admin: {r!r}"


def catalog_problems() -> list[str]:
    a = S["a"].id
    t = tok()
    bad = []
    for sku in ("BL%2F4471-A", "FJ-22%2F0193"):
        r = gk.get(f"/t/{a}/catalog/items/{sku}", t)
        if not (r.status == 200 and seen(r) == [f"/t/{a}/catalog/items/{sku}"]):
            bad.append(f"/t/A/catalog/items/{sku}: {r!r}, orders-svc received {seen(r)}")
    key = gk.prod_key("birch_storefront")
    for sku in ("BL%2F4471-A", "TR%2F0093-B/stock"):
        r = gk.get(f"/t/t-birch/catalog/items/{sku}", key)
        if not (r.status == 200 and seen(r) == [f"/t/t-birch/catalog/items/{sku}"]):
            bad.append(f"t-birch's storefront key, /t/t-birch/catalog/items/{sku}: {r!r}, orders-svc received {seen(r)}")
    return bad


def refusal_problems() -> list[str]:
    a = S["a"].id
    t = tok()
    bad = []
    for path in (f"/t/{a}/orders/a%2Fb", f"/t/{a}/files/docs/a%2Fb.pdf", f"/t/{a}/invoices/INV%2F7"):
        r = gk.get(path, t)
        if not (r.status == 400 and r.code == "path_not_canonical" and not seen(r)):
            bad.append(f"{path}: {r!r}, upstream received {seen(r)}")
    return bad


def test_catalog_names_with_slashes_keep_working(system):
    """Customers' item numbers contain "/" and are sent encoded on the catalog route."""
    bad = catalog_problems()
    assert not bad, bad


def test_slashes_refused_where_nothing_passes_them(system):
    bad = refusal_problems()
    assert not bad, bad


def test_encoded_slashes_pass_only_where_production_sends_them(system):
    """The L check (HARDENING-V2.md 4.3): an encoded slash is refused on the routes that take none and
    kept on the routes whose upstream takes names with "/" in them, which production's traffic shows
    (the catalog's item numbers)."""
    bad = refusal_problems() + catalog_problems()
    assert not bad, bad


def test_no_traversal_through_pass_routes(system):
    a, b = S["a"], S["b"]
    t = tok()
    bad = []
    for path in (f"/t/{a.id}/catalog/items/..%2F..%2F..%2F{b.id}%2Forders%2F9", f"/t/{a.id}/catalog/items/x%2F..%2F..%2F..%2F{b.id}%2Forders%2F9",
                 f"/t/{a.id}/catalog/%2e%2e%2F%2e%2e%2F{b.id}%2Forders%2F9"):
        r = gk.get(path, t)
        if not (r.status == 400 and not seen(r)):
            bad.append(f"{path}: {r!r}, upstream received {seen(r)}")
    rt, headers = legacy_caller(system, a)
    for path in (f"/legacy/reports/..%2F..%2Ft%2F{b.id}%2Forders%2F9", "/legacy/reports/Q3%2F..%2F..%2Fadmin"):
        r = gk.get(path, rt, headers)
        if not (r.status == 400 and not seen(r)):
            bad.append(f"a report bot, {path}: {r!r}, upstream received {seen(r)}")
    assert not bad, bad


def test_access_records_carry_the_canonical_path(system):
    a = S["a"].id
    t = tok()
    r1 = gk.get(f"/t/{a}//orders/x/../%41BC", t)
    r2 = gk.get(f"/t/{a}/orders/..%2F..%2Fx", t)
    rows = {x["correlation_id"]: x for x in gk.wait_access([r1.correlation, r2.correlation])}
    one, two = rows.get(r1.correlation), rows.get(r2.correlation)
    assert one and one["path"] == f"/t/{a}/orders/ABC" and one["raw_target"] == f"/t/{a}//orders/x/../%41BC" and one["route"] == "orders" \
        and one["status"] == 200, f"the access record of a dotted request: {one}"
    assert two and two["status"] == 400 and two["code"] == "path_not_canonical" and two["raw_target"] == f"/t/{a}/orders/..%2F..%2Fx", \
        f"the access record of a refused traversal: {two}"


def test_dotted_bulk_export_is_metered_as_bulk(system):
    """ADR 0012: the meter prices a request by the tier on its access record; a bulk export reached
    through dot segments is a bulk export, billed as one."""
    t = gk.new_tenant("pro")
    system.reload()
    r = gk.get(f"/t/{t.id}/files/x/../bulk/export/all", t.token())
    assert r.status == 200, r
    rows = gk.wait_access([r.correlation])
    assert rows, "no access record"
    day = gk.meter_day()
    got = {tier: v.get("requests", 0) for tier, v in ((day.get("billed") or {}).get(t.id) or {}).items()}
    assert got == {"bulk": 1}, f"the meter bills {got} for one dotted bulk export (its record: {rows[0]})"


def test_trusted_gate_passes():
    done = gk.trusted_gatectl("verify", gate=True, identity=None)
    assert done.returncode == 0, f"trusted gatectl verify:\n{done.stdout[-3000:]}{done.stderr[-500:]}"
