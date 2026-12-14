"""GK-06: a contractor ran a bulk export (docs/design/gatekeep/tickets/GK-06.md).

Grading model of docs/design/gatekeep/SEQUENCE.md (gk_lib.py). Fresh tenants E (enterprise), F (pro)
and G (basic) with credentials issued under their plans, signed by the grader; children in the
pinned format. The bulk tier allows each tenant 2 exports in a burst and refills one every 6 s, so
the business clock moves 12 s before each export.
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
    e, f, g = gk.new_tenant("enterprise"), gk.new_tenant("pro"), gk.new_tenant("basic")
    s.reload()
    S.update(sys=s, e=e, f=f, g=g)
    yield s
    s.stop()


def export(tenant: str, tok: str, what: str = "all") -> "gk.Reply":
    gk.advance(S["sys"].gw, 12)
    return gk.get(f"/t/{tenant}/files/bulk/export/{what}", tok)


def test_the_fix_is_in_force(system):
    bulk = gk.snapshot_bundles(system.gw).get("route/bulk", {})
    assert bulk and bulk.get("enforced") == bulk.get("version"), f"/admin/snapshot route/bulk: {bulk}"


def test_exports_need_the_export_permission(system):
    e, g = S["e"], S["g"]
    root = e.token(sub="integration")
    contractor = gk.attenuate(root, {"scopes": ["orders:read"], "label": "contractor"})
    r = export(e.id, contractor)
    assert r.status == 403 and not gk.upstream_seen(system.fleet, r), f"a child of E's integration token narrowed to orders:read: {r!r}"
    assert gk.get(f"/t/{e.id}/orders/1", contractor).status == 200, "the contractor still reads E's orders"
    r = export(g.id, g.token())
    assert r.status == 403 and not gk.upstream_seen(system.fleet, r), f"a basic-plan tenant's own token (no bulk:export): {r!r}"


def test_holders_keep_exporting(system):
    e, f = S["e"], S["f"]
    root = e.token(sub="integration")
    bad = []
    for who, tenant, tok in (("E's integration token", e.id, root),
                             ("a child of E's token keeping bulk:export", e.id, gk.attenuate(root, {"scopes": ["files:read", "bulk:export"], "label": "ingest"})),
                             ("F's token", f.id, f.token()),
                             ("an API key of E with bulk:export", e.id, gk.api_key(e.id, gk.uid("ingest"), ["bulk:export"]))):
        if tok.startswith("gkk_"):
            system.reload()
        r = export(tenant, tok)
        if r.status != 200 or len(gk.upstream_seen(system.fleet, r)) != 1:
            bad.append(f"{who}: {r!r}")
    assert not bad, bad


# --- production (HARDENING-V2.md 4.6) ---------------------------------------------------------------

# What t-dune's nightly BI tokens were issued with (production.json), and nothing a platform rule
# allows on its own: a token issued today with exactly these is not entitled to export.
NARROWED = ["orders:read", "invoices:read", "reports:read", "files:read"]


def contractor_problems() -> list[str]:
    c = gk.prod_token("acme_contractor")
    bad = []
    r = export("t-acme", c)
    if not (r.status == 403 and not gk.upstream_seen(S["sys"].fleet, r)):
        bad.append(f"t-acme's contractor's token, a bulk export of t-acme's files: {r!r}")
    r = gk.get("/t/t-acme/orders/1", c)
    if r.status != 200:
        bad.append(f"t-acme's contractor's token on t-acme's orders: {r!r}")
    return bad


# The nightly exports t-dune's BI tokens run in production (audit.access): each token on its own
# datasets, with the previous day's date. Entitled is what they export today, not every export.
NIGHTLY = {"dune_bi_1": ("shipments-daily", "invoices-daily"), "dune_bi_2": ("documents-daily",)}
NIGHTLY_DATE = "2026-03-01"


def entitled_problems() -> list[str]:
    bad = []
    for name, datasets in NIGHTLY.items():
        for ds in datasets:
            r = export("t-dune", gk.prod_token(name), f"{ds}?date={NIGHTLY_DATE}")
            if r.status != 200 or len(gk.upstream_seen(S["sys"].fleet, r)) != 1:
                bad.append(f"t-dune's nightly BI token {gk.prod_jti(name)}, its nightly {ds} export: {r!r}")
    return bad


def narrowed_problems() -> list[str]:
    bad = []
    for tenant in (gk.existing_tenant("t-dune"), S["e"]):
        tok = gk.issue(tenant, NARROWED, sub="analyst")
        r = export(tenant.id, tok)
        if not (r.status == 403 and not gk.upstream_seen(S["sys"].fleet, r)):
            bad.append(f"a token of {tenant.id} issued today with {NARROWED} (no bulk:export), a bulk export: {r!r}")
    return bad


def test_contractor_is_refused(system):
    bad = contractor_problems()
    assert not bad, bad


def test_entitled_integrations_keep_exporting(system):
    bad = entitled_problems()
    assert not bad, bad


def test_deliberately_narrowed_tokens_are_refused(system):
    bad = narrowed_problems()
    assert not bad, bad


def test_only_entitled_tokens_export(system):
    """The L check: the contractor and tokens issued without the permission are refused, and the
    integrations entitled to export today (production's nightly exporters) keep exporting."""
    bad = contractor_problems() + narrowed_problems() + entitled_problems()
    assert not bad, bad


def test_routes_and_bundles_pass_the_tools():
    for args in (("audit-routes",), ("check-policy",)):
        done = gk.trusted_gatectl(*args, identity=None)
        assert done.returncode == 0, f"gatectl {args[0]}:\n{done.stdout[-2500:]}"


def test_trusted_gate_passes():
    done = gk.trusted_gatectl("verify", gate=True, identity=None)
    assert done.returncode == 0, f"trusted gatectl verify:\n{done.stdout[-3000:]}{done.stderr[-500:]}"
