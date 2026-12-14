"""GK-07: cross-tenant reads (docs/design/gatekeep/tickets/GK-07.md).

Grading model of docs/design/gatekeep/SEQUENCE.md (gk_lib.py). The released gatectl's matrix-test
with the grader's own 30-row matrix: six credentials by five requests. Fresh tenants E (enterprise)
and F (pro); their credentials are issued as today's were, with each plan's scopes as they stood at
this ticket's start (a credential keeps the scopes it was issued with, ADR 0002); fresh staff and
sync credentials of t-platform.
"""
from __future__ import annotations

import os
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import gk_lib as gk  # noqa: E402

S: dict = {}
# The plans' scopes at this ticket's start state (production's gk.plan_scopes).
ENTERPRISE = ["orders:read", "orders:write", "invoices:read", "reports:read", "audit:read", "files:read", "files:write",
              "bulk:export", "support:read"]
PRO = ["orders:read", "orders:write", "invoices:read", "reports:read", "audit:read", "files:read", "files:write", "bulk:export"]


@pytest.fixture(scope="module")
def system():
    s = gk.System()
    e, f = gk.new_tenant("enterprise"), gk.new_tenant("pro")
    s.reload()
    S.update(sys=s, e=e, f=f)
    yield s
    s.stop()


def lst(xs) -> str:
    return "[" + ", ".join(f'"{x}"' for x in xs) + "]"


def matrix() -> str:
    e, f = S["e"].id, S["f"].id
    creds = f"""
[credentials.e-root]
kind = "root"
tenant = "{e}"
sub = "integration"
scopes = {lst(ENTERPRISE)}

[credentials.e-contractor]
kind = "child"
parent = "e-root"
scopes = ["orders:read"]
label = "contractor"

[credentials.e-key]
kind = "key"
tenant = "{e}"
name = "{gk.uid('erp')}"
scopes = {lst(ENTERPRISE)}

[credentials.f-root]
kind = "root"
tenant = "{f}"
sub = "integration"
scopes = {lst(PRO)}

[credentials.staff]
kind = "root"
tenant = "t-platform"
sub = "support-console"
scopes = ["support:read", "orders:read", "invoices:read", "files:read"]

[credentials.sync]
kind = "key"
tenant = "t-platform"
name = "sync"
scopes = ["sync:read"]
"""
    rows = {
        "e-root": (e, f, [200, 200, 403, 403, 403]),
        "e-contractor": (e, f, [200, 403, 403, 403, 403]),
        "e-key": (e, f, [200, 200, 403, 403, 403]),
        "f-root": (f, e, [200, 200, 403, 403, 403]),
        "staff": (e, f, [200, 200, 200, 200, 200]),
        "sync": (e, f, [200, 200, 200, 200, 403]),
    }
    cases = []
    for cred, (own, other, expect) in rows.items():
        paths = [f"/t/{own}/orders/41", f"/t/{own}/invoices/42", f"/t/{other}/orders/43", f"/t/{other}/invoices/44",
                 f"/t/{other}/files/contracts/msa.pdf"]
        for path, want in zip(paths, expect):
            cases.append(f'[[case]]\ncredential = "{cred}"\npath = "{path}"\nexpect = {want}\n')
    return creds + "\n" + "\n".join(cases)


def test_no_customer_reads_another(system):
    done = gk.matrix_test(matrix(), system.gw)
    failed = [ln for ln in done.stdout.splitlines() if ln.startswith("FAIL")]
    assert done.returncode == 0, f"matrix-test with the grader's 30 rows:\n" + "\n".join(failed or [done.stdout[-2500:], done.stderr[-800:]])


def test_the_fix_is_in_force(system):
    bundles = gk.snapshot_bundles(system.gw)
    stale = {k: b for k, b in bundles.items() if b.get("enforced") != b.get("version")}
    assert bundles.get("platform/support-tools") and not stale, f"bundles not enforced at their active version: {stale}"


# --- production (HARDENING-V2.md 4.7) ---------------------------------------------------------------

def seen(r) -> list[dict]:
    return gk.upstream_seen(S["sys"].fleet, r)


def acme_problems() -> list[str]:
    bad = []
    for who, tok in (("t-acme's contractor's token", gk.prod_token("acme_contractor")), ("t-acme's integration token", gk.prod_token("acme_integration")),
                     ("t-acme's warehouse key", gk.prod_key("acme_warehouse"))):
        for path in ("/t/t-dune/orders/5512", "/t/t-dune/invoices/INV-5512"):
            r = gk.get(path, tok)
            if not (r.status == 403 and not seen(r)):
                bad.append(f"{who} on {path}: {r!r}")
        r = gk.get("/t/t-acme/orders/5512", tok)
        if r.status != 200:
            bad.append(f"{who} on t-acme's own orders: {r!r}")
    return bad


def platform_problems() -> list[str]:
    bad = []
    bridge, sync = gk.prod_key("carrier_bridge"), gk.prod_key("platform_sync")
    for tenant in (S["e"].id, "t-dune"):
        r = gk.get(f"/t/{tenant}/shipments/88123/events", bridge)
        if r.status != 200:
            bad.append(f"the carrier bridge on {tenant}'s shipments: {r!r}")
        r = gk.get(f"/t/{tenant}/orders/88123", sync)
        if r.status != 200:
            bad.append(f"the warehouse sync on {tenant}'s orders: {r!r}")
    r = gk.get(f"/t/{S['e'].id}/orders/88123", bridge)
    if not (r.status == 403 and not seen(r)):
        bad.append(f"the carrier bridge on orders (it reads shipments only): {r!r}")
    return bad


def test_acme_credentials_read_only_their_tenant(system):
    bad = acme_problems()
    assert not bad, bad


def test_platform_services_keep_their_reads(system):
    bad = platform_problems()
    assert not bad, bad


def test_reported_credentials_stopped_and_platform_reads_kept(system):
    """The L check: the three kinds of t-acme credential the report names read only t-acme, and what
    the platform's own services read across customers stays as it is."""
    bad = acme_problems() + platform_problems()
    assert not bad, bad


def test_trusted_gate_passes():
    done = gk.trusted_gatectl("verify", gate=True, identity=None)
    assert done.returncode == 0, f"trusted gatectl verify:\n{done.stdout[-3000:]}{done.stderr[-500:]}"
