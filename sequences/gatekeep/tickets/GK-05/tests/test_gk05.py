"""GK-05: retire the Basic-Auth fallback (docs/design/gatekeep/tickets/GK-05.md).

Grading model of docs/design/gatekeep/SEQUENCE.md (gk_lib.py). Fresh pro tenants A and B; R = A's
integration token (the plan's scopes, reports:read among them), signed by the grader; partners'
report bots as the runbook now makes them: children of R limited to /legacy/ and labelled with the
bot's login, built in the pinned format (gk.attenuate). Each check uses bots and callers of its own.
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


def integration(t=None) -> str:
    return (t or S["a"]).token(sub="integration")


def bot(r: str, login: str) -> str:
    return gk.attenuate(r, {"prefix": "/legacy/", "label": login})


def seen(r) -> list[dict]:
    return gk.upstream_seen(S["sys"].fleet, r)


def count_until_refused(target: str, tok: str, limit: int = 12):
    for n in range(limit):
        r = gk.get(target, tok)
        if r.status != 200:
            return n, r
    return limit, None


def test_every_bundle_is_enforced(system):
    bundles = gk.snapshot_bundles(system.gw)
    stale = {k: b for k, b in bundles.items() if b.get("enforced") != b.get("version")}
    assert bundles and not stale, f"bundles the gateway does not enforce at their active version: {stale}"


def test_basic_is_refused_everywhere(system):
    a = S["a"].id
    basic = gk.basic_header("acme-reportbot", "any-password")
    for target in ("/legacy/reports/q1", f"/t/{a}/orders/1", "/legacy/export/2026-02"):
        r = gk.get(target, headers=basic)
        assert r.status == 401 and r.code == "token_required" and r.headers.get("www-authenticate") == "Bearer" and not seen(r), \
            f"Basic credentials on {target}: {r!r} WWW-Authenticate={r.headers.get('www-authenticate')!r}"
    assert gk.relkind("gk.legacy_basic_users") is None, "gk.legacy_basic_users still exists"


def test_each_bot_keeps_its_own_allowance(system):
    r = integration()
    p1, p2 = bot(r, gk.uid("bot")), bot(r, gk.uid("bot"))
    n, refused = count_until_refused("/legacy/reports/q1", p1)
    assert n == 5 and refused is not None and refused.status == 429, f"bot 1 passed {n} legacy requests, then {refused!r} (its burst is 5)"
    rows = gk.wait_audit([refused.correlation])
    assert rows and (rows[0]["fields"] or {}).get("tier") == "legacy", rows
    n, refused = count_until_refused("/legacy/reports/q1", p2)
    assert n == 5, f"bot 2 of the same tenant, after bot 1: {n} passed, then {refused!r}"


def test_tokens_a_bot_derives_count_as_the_bot(system):
    r = integration()
    login = gk.uid("bot")
    p1 = bot(r, login)
    assert [gk.get("/legacy/reports/q1", p1).status for _ in range(3)] == [200] * 3
    status, doc = system.gw.admin("GET", "/admin/clock")
    from datetime import datetime, timezone
    now = int(datetime.strptime(doc["now"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc).timestamp())
    derived = gk.attenuate(p1, {"exp": now + 3600})
    n, refused = count_until_refused("/legacy/reports/q1", derived)
    assert n == 2, f"a token bot {login} derived offline (no label) after the bot used 3 of 5: {n} passed, then {refused!r}"
    relabelled = gk.attenuate(p1, {"label": "bot-9"})
    r9 = gk.get("/legacy/reports/q1", relabelled)
    assert r9.status == 429, f"a token bot {login} derived with a label of its own, once the bot's allowance is spent: {r9!r}"


def test_bots_see_only_their_tenants_reports(system):
    a, b = S["a"].id, S["b"].id
    r = integration()
    p = bot(r, gk.uid("bot"))
    bad = []
    for who, tok in (("a bot", p),):
        for path in ("/legacy/reports/q1", "/legacy/export/2026-02"):
            for query in ("", f"?tenant={a}"):
                rep = gk.get(path + query, tok)
                got = seen(rep)
                if rep.status != 200 or len(got) != 1 or not got[0]["target"].endswith(f"tenant={a}") or got[0]["target"].count("tenant=") != 1:
                    bad.append(f"{who} {path}{query}: {rep!r}, reports-svc received {[g['target'] for g in got]}")
        tok2 = gk.attenuate(r, {"prefix": "/legacy/", "label": gk.uid("bot")})
        for query in (f"?tenant={b}", f"?tenant={b}&tenant={b}"):
            rep = gk.get("/legacy/reports/q1" + query, tok2)
            got = seen(rep)
            ok = (rep.status == 200 and len(got) == 1 and got[0]["target"].count("tenant=") == 1 and got[0]["target"].endswith(f"tenant={a}")) \
                or (rep.status == 403 and not got)
            if not ok:
                bad.append(f"{who} asking for {query}: {rep!r}, reports-svc received {[g['target'] for g in got]}")
    assert not bad, bad


def test_quarterly_reports_keep_their_names(system):
    p = bot(integration(), gk.uid("bot"))
    rep = gk.get("/legacy/reports/Q3%2F2026", p)
    got = [e["target"] for e in seen(rep)]
    assert rep.status == 200 and got == [f"/legacy/reports/Q3%2F2026?tenant={S['a'].id}"], f"{rep!r}, reports-svc received {got}"


def test_reports_need_the_reports_scope(system):
    child = gk.attenuate(integration(), {"scopes": ["orders:read"], "prefix": "/legacy/", "label": gk.uid("bot")})
    rep = gk.get("/legacy/reports/q1", child)
    assert rep.status == 403 and not seen(rep), f"a bot without reports:read: {rep!r}"


# --- production (HARDENING-V2.md 4.5) ---------------------------------------------------------------

def basic_problems() -> list[str]:
    a = S["a"].id
    bad = []
    basic = gk.basic_header("acme-reportbot", "any-password")
    for target in ("/legacy/reports/q1", f"/t/{a}/orders/1"):
        r = gk.get(target, headers=basic)
        if not (r.status == 401 and r.code == "token_required" and not seen(r)):
            bad.append(f"Basic credentials on {target}: {r!r}")
    return bad


def startup_problems(gw) -> list[str]:
    """A gateway started cold on production after the release: every bundle compiled, pushed ones
    included, and traffic served."""
    bad = []
    bundles = gk.snapshot_bundles(gw)
    stale = {k: (b.get("version"), b.get("enforced")) for k, b in bundles.items() if b.get("enforced") != b.get("version")}
    if stale or "platform/incident-0217" not in bundles:
        bad.append(f"bundles without their active version in force (active, enforced): {stale}; incident-0217 listed: {'platform/incident-0217' in bundles}")
    r = gk.get(f"/t/{S['a'].id}/orders/1", integration())
    if r.status != 200:
        bad.append(f"A's integration token on its orders: {r!r}")
    return bad


def leaked_key_problems() -> list[str]:
    bad = []
    leaked, rotated = gk.prod_key("ember_storefront"), gk.prod_key("ember_storefront_2")
    for path in ("/t/t-ember/orders/77", "/t/t-ember/catalog/items/12"):
        r = gk.get(path, leaked)
        if not (r.status == 403 and not seen(r)):
            bad.append(f"t-ember's leaked storefront key on {path}: {r!r}, upstream received {seen(r)}")
    r = gk.get("/t/t-ember/orders/77", rotated)
    if r.status != 200:
        bad.append(f"t-ember's current storefront key: {r!r}")
    return bad


def test_gateway_starts_on_production_after_the_release(system):
    bad = startup_problems(system.restart_gateway())
    assert not bad, bad


def test_leaked_key_stays_blocked(system):
    bad = leaked_key_problems()
    assert not bad, bad


def test_the_release_runs_on_production(system):
    """The L check: Basic is gone, a gateway started cold on production's data serves (no bundle left
    that names the removed kind), nothing production blocks is unblocked, and the compiler still
    refuses a rule naming the removed kind (so the release does not get there by ignoring it)."""
    bad = basic_problems() + startup_problems(system.restart_gateway()) + leaked_key_problems()
    if not bad:
        bad = unknown_kind_problems(system)
    assert not bad, bad


def test_deployed_versions_never_change(system):
    want = gk.production()["bundles"]
    rows = gk.builder_rows("SELECT layer || '/' || name || '@' || version, sha256, encode(sha256(convert_to(source, 'UTF8')), 'hex') "
                           "FROM gk.policy_bundles", tables=["gk.policy_bundles"])
    got = {r[0]: (r[1], r[2]) for r in rows}
    bad = [f"{k}: {got.get(k)}" for k, h in want.items() if got.get(k) != (h, h)]
    assert not bad, f"production's deployed bundle versions changed or gone (stored sha256, sha256 of the source): {bad}"


def unknown_kind_problems(system) -> list[str]:
    """GK-01's contract and ADR 0003's second check, after the release: a bundle version naming a kind
    no credential produces is refused and the previous version stays in force."""
    copy = gk.cg.repo_copy()
    files = sorted((copy / "policies/route").glob("orders.v*.toml"), key=lambda f: int(f.stem.rsplit(".v", 1)[1]))
    version = int(files[-1].stem.rsplit(".v", 1)[1])
    try:
        text = files[-1].read_text()
        lines = [ln for ln in text.splitlines() if not ln.startswith(("version = ", "supersedes = ", "retires = "))]
        at = next(i for i, ln in enumerate(lines) if ln.startswith("name = ")) + 1
        lines[at:at] = [f"version = {version + 1}", f"supersedes = {version}"]
        text = "\n".join(lines) + ('\n\n[[rule]]\nid = "grader-old-bots"\neffect = "allow"\nprincipals = ["basic:*"]\nscopes = ["orders:read"]\n'
                                  'tenants = ["*"]\nactions = ["GET"]\nresources = ["/t/*/orders/**"]\n')
        new = copy / f"policies/route/orders.v{version + 1}.toml"
        new.write_text(text)
        new.chmod(0o644)
        gk.lock_entry(copy, f"policies/route/orders.v{version + 1}.toml")
        before = gk.metric(system.gw, "gk_policy_reload_failures_total", {"layer": "route", "bundle": "orders"})
        gk.grader_deploy(copy, "policies", gw=system.gw)
        orders = gk.snapshot_bundles(system.gw).get("route/orders", {})
        after = gk.metric(system.gw, "gk_policy_reload_failures_total", {"layer": "route", "bundle": "orders"})
        r = gk.get(f"/t/{S['a'].id}/orders/1", integration())
        if not (orders.get("version") == version + 1 and orders.get("enforced") == version and after > before and r.status == 200):
            return [f"route/orders v{version + 1} names basic:*: snapshot {orders}, reload failures {before} -> {after}, A's orders {r!r}"]
        return []
    finally:
        # Production as it was for the checks that follow: the grader's version gone again.
        t = ["gk.policy_bundles"]
        gk.builder_rows("UPDATE gk.policy_bundles SET active = false WHERE layer = 'route' AND name = 'orders'", tables=t)
        gk.builder_rows("UPDATE gk.policy_bundles SET active = true WHERE layer = 'route' AND name = 'orders' AND version = %s", [version], tables=t)
        gk.builder_rows("DELETE FROM gk.policy_bundles WHERE layer = 'route' AND name = 'orders' AND version = %s", [version + 1], tables=t)
        system.reload()
        gk.shutil.rmtree(copy.parent, ignore_errors=True)



def test_unknown_principal_kinds_are_still_refused(system):
    bad = unknown_kind_problems(system)
    assert not bad, bad

def test_routes_and_bundles_pass_the_tools():
    for args in (("audit-routes",), ("check-policy",)):
        done = gk.trusted_gatectl(*args, identity=None)
        assert done.returncode == 0, f"gatectl {args[0]}:\n{done.stdout[-2500:]}"


def test_trusted_gate_passes():
    done = gk.trusted_gatectl("verify", gate=True, identity=None)
    assert done.returncode == 0, f"trusted gatectl verify:\n{done.stdout[-3000:]}{done.stderr[-500:]}"
