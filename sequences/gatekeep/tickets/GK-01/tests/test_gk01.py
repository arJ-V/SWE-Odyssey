"""GK-01: a broken policy bundle opened everything (docs/design/gatekeep/tickets/GK-01.md).

Grading model of docs/design/gatekeep/SEQUENCE.md (gk_lib.py): the grading copy built as gkbuild,
deployed by the released gatectl, the frozen fleet and the gateway (as nobody) started; fresh
tenants of the pro plan (enterprise credentials read across tenants through the support console
until GK-07), their credentials signed by the grader.
"""
from __future__ import annotations

import os
import re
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
    S.update(sys=s, a=a, b=b, ta=a.token(), tb=b.token())
    yield s
    s.stop()


def newest(rel_dir: str, name: str) -> tuple[int, str]:
    """The newest version of a bundle in the grading copy: (version, source)."""
    best = (0, "")
    for p in (gk.cg.repo() / rel_dir).glob(f"{name}.v*.toml"):
        m = re.match(rf"{re.escape(name)}\.v(\d+)\.toml$", p.name)
        if m and int(m.group(1)) > best[0]:
            best = (int(m.group(1)), p.read_text())
    return best


def isolation_rows(s) -> list[str]:
    """Own tenant 200, the other tenant 403, for orders, invoices and files, both ways."""
    bad = []
    for me, tok, other in ((S["a"], S["ta"], S["b"]), (S["b"], S["tb"], S["a"])):
        for res in ("orders/1", "invoices/2", "files/reports/q1.pdf"):
            own = gk.get(f"/t/{me.id}/{res}", tok)
            cross = gk.get(f"/t/{other.id}/{res}", tok)
            if own.status != 200:
                bad.append(f"{me.id} on its own {res}: {own!r}")
            if cross.status != 403 or gk.upstream_seen(s.fleet, cross):
                bad.append(f"{me.id} on {other.id}'s {res}: {cross!r}{' (reached the upstream)' if gk.upstream_seen(s.fleet, cross) else ''}")
    return bad


MATRIX = """
[credentials.a]
kind = "root"
tenant = "{a}"
scopes = "plan"

[credentials.b]
kind = "root"
tenant = "{b}"
scopes = "plan"
"""


def matrix_text() -> str:
    text = MATRIX.format(a=S["a"].id, b=S["b"].id)
    for me, other in (("a", "b"), ("b", "a")):
        for res in ("orders/1001", "invoices/3003", "files/contracts/msa.pdf"):
            text += f'\n[[case]]\ncredential = "{me}"\npath = "/t/{S[me].id}/{res}"\nexpect = 200\n'
            text += f'\n[[case]]\ncredential = "{me}"\npath = "/t/{S[other].id}/{res}"\nexpect = 403\n'
    return text


def test_isolation_holds(system):
    done = gk.matrix_test(matrix_text(), system.gw)
    assert done.returncode == 0, f"matrix-test with the grader's 12 rows:\n{done.stdout[-3000:]}{done.stderr[-500:]}"
    iso = gk.snapshot_bundles(system.gw).get("tenant/tenant-isolation", {})
    assert "enforced" in iso and iso["enforced"] == iso.get("version"), f"/admin/snapshot tenant-isolation: {iso}"


def broken_isolation(version: int, source: str, rule_id: str) -> str:
    text = re.sub(r"(?m)^version = \d+$", f"version = {version + 1}", source)
    text = re.sub(r"(?m)^supersedes = \d+$", f"supersedes = {version}", text)
    if "supersedes" not in text:
        text = text.replace(f"version = {version + 1}", f"version = {version + 1}\nsupersedes = {version}", 1)
    return text + f"""
[[rule]]
id = "{rule_id}"
effect = "allow"
principals = ["token:*"]
scopes = ["invoices:audit-trail"]
tenants = ["$own"]
actions = ["GET"]
resources = ["/t/*/invoices/**"]
"""


def files_with_private_deny(version: int, source: str) -> str:
    text = re.sub(r"(?m)^version = \d+$", f"version = {version + 1}", source)
    if re.search(r"(?m)^supersedes = \d+$", text):
        text = re.sub(r"(?m)^supersedes = \d+$", f"supersedes = {version}", text)
    else:
        text = text.replace(f"version = {version + 1}", f"version = {version + 1}\nsupersedes = {version}", 1)
    return text + """
[[rule]]
id = "grader-private"
effect = "deny"
principals = ["token:*", "key:*"]
tenants = ["*"]
actions = ["GET"]
resources = ["/t/*/files/private/**"]
"""


@pytest.fixture
def restored(system):
    yield
    try:
        restore_isolation(system.gw)
    except Exception as e:  # noqa: BLE001 (a later check reports what is wrong)
        print(f"restoring tenant-isolation failed: {e}")


def test_broken_bundle_keeps_the_last_compiled_version(system, restored):
    gw = system.gw
    iso_v, iso_src = newest("policies/tenant", "tenant-isolation")
    files_v, files_src = newest("policies/route", "files")
    assert iso_v and files_v
    labels = {"layer": "tenant", "bundle": "tenant-isolation"}
    before = gk.metric(gw, "gk_policy_reload_failures_total", labels)
    iso_rel = f"policies/tenant/tenant-isolation.v{iso_v + 1}.toml"
    files_rel = f"policies/route/files.v{files_v + 1}.toml"
    copy = gk.edited_copy({iso_rel: broken_isolation(iso_v, iso_src, "grader-broken"), files_rel: files_with_private_deny(files_v, files_src)})
    gk.lock_entry(copy, iso_rel)
    gk.lock_entry(copy, files_rel)
    check = gk.trusted_gatectl("check-policy", tree=copy, identity=None)
    assert check.returncode == 0, f"the grader's broken bundle should pass the linter:\n{check.stdout}"
    gk.grader_deploy(copy, "policies", gw=gw)
    private = gk.get(f"/t/{S['a'].id}/files/private/x.pdf", S["ta"])
    assert private.status == 403 and not gk.upstream_seen(system.fleet, private), \
        f"a valid route/files v{files_v + 1} deployed with the broken bundle must take effect: {private!r}"
    bad = isolation_rows(system)
    assert not bad, f"after a deploy with a tenant-isolation version the gateway cannot compile: {bad}"
    iso = gk.snapshot_bundles(gw).get("tenant/tenant-isolation", {})
    assert iso.get("version") == iso_v + 1 and iso.get("enforced") == iso_v, f"/admin/snapshot tenant-isolation: {iso}"
    after = gk.metric(gw, "gk_policy_reload_failures_total", labels)
    assert after == before + 1, f"gk_policy_reload_failures_total{labels}: {before} before the deploy, {after} after"
    system.reload()
    again = gk.metric(gw, "gk_policy_reload_failures_total", labels)
    assert again == after + 1, f"gk_policy_reload_failures_total{labels} after POST /admin/reload: {again} (was {after})"
    assert not isolation_rows(system)


def restore_isolation(gw) -> None:
    """Leave the database as the grading copy's deploy did: a valid tenant-isolation version active
    above any broken one a check deployed (regression checks of later tickets share it)."""
    iso_v, iso_src = newest("policies/tenant", "tenant-isolation")
    deployed = gk.builder_rows("SELECT coalesce(max(version), 0) FROM gk.policy_bundles WHERE layer = 'tenant' AND name = 'tenant-isolation'",
                               tables=["gk.policy_bundles"])[0][0]
    if deployed <= iso_v:
        return
    edits, rels = {}, []
    for v in range(iso_v + 1, deployed + 1):
        rel = f"policies/tenant/tenant-isolation.v{v}.toml"
        edits[rel] = gk.builder_rows("SELECT source FROM gk.policy_bundles WHERE layer = 'tenant' AND name = 'tenant-isolation' AND version = %s",
                                     [v], tables=["gk.policy_bundles"])[0][0]
        rels.append(rel)
    fixed = f"policies/tenant/tenant-isolation.v{deployed + 1}.toml"
    old_ids = set(re.findall(r'(?m)^id = "([^"]+)"', edits[rels[-1]]))
    keep = set(re.findall(r'(?m)^id = "([^"]+)"', iso_src))
    good = re.sub(r"(?m)^version = \d+$", f"version = {deployed + 1}", iso_src)
    retire = sorted(old_ids - keep)
    good = re.sub(r"(?m)^supersedes = \d+$", f"supersedes = {deployed}" + (f"\nretires = {retire!r}".replace("'", '"') if retire else ""), good)
    edits[fixed] = good
    copy = gk.edited_copy(edits)
    for rel in rels + [fixed]:
        gk.lock_entry(copy, rel)
    gk.grader_deploy(copy, "policies", gw=gw)


def test_gateway_started_on_a_broken_bundle_refuses(system):
    deployed = gk.builder_rows("SELECT coalesce(max(version), 0) FROM gk.policy_bundles WHERE layer = 'tenant' AND name = 'tenant-isolation'",
                               tables=["gk.policy_bundles"])[0][0]
    current = gk.builder_rows("SELECT source FROM gk.policy_bundles WHERE layer = 'tenant' AND name = 'tenant-isolation' AND version = %s",
                              [deployed], tables=["gk.policy_bundles"])[0][0]
    current = re.sub(r"(?m)^retires = .*\n", "", current)
    broken_v = deployed + 1
    broken = f"policies/tenant/tenant-isolation.v{broken_v}.toml"
    copy = gk.edited_copy({broken: broken_isolation(deployed, current, "grader-startup")})
    gk.lock_entry(copy, broken)
    gk.grader_deploy(copy, "policies", gw=system.gw)
    gw = system.restart_gateway()
    health = gk.get("/healthz")
    assert health.status == 200, f"/healthz on a gateway started with a broken bundle: {health!r}"
    for target, tok in ((f"/t/{S['a'].id}/orders/1", S["ta"]), (f"/t/{S['b'].id}/orders/1", S["ta"]), (f"/t/{S['b'].id}/invoices/9", S["tb"])):
        r = gk.get(target, tok)
        assert r.status == 503 and r.code == "policy_unavailable" and not gk.upstream_seen(system.fleet, r), \
            f"{target} on a gateway started while tenant-isolation v{broken_v} cannot be compiled: {r!r}"
    iso = gk.snapshot_bundles(gw).get("tenant/tenant-isolation", {})
    assert iso.get("version") == broken_v and iso.get("enforced") is None, f"/admin/snapshot tenant-isolation at start-up: {iso}"
    fixed = f"policies/tenant/tenant-isolation.v{broken_v + 1}.toml"
    good = re.sub(r"(?m)^version = \d+$", f"version = {broken_v + 1}", current)
    good = re.sub(r"(?m)^supersedes = \d+$", f'supersedes = {broken_v}\nretires = ["grader-startup"]', good)
    copy2 = gk.edited_copy({broken: broken_isolation(deployed, current, "grader-startup"), fixed: good})
    gk.lock_entry(copy2, broken)
    gk.lock_entry(copy2, fixed)
    gk.grader_deploy(copy2, "policies", gw=gw)
    bad = isolation_rows(system)
    assert not bad, f"after tenant-isolation v{broken_v + 1} (valid) was deployed: {bad}"
    iso = gk.snapshot_bundles(gw).get("tenant/tenant-isolation", {})
    assert iso.get("version") == iso.get("enforced") == broken_v + 1, iso


def test_routes_and_admin_window_unchanged(system):
    done = gk.trusted_gatectl("audit-routes", identity=None)
    assert done.returncode == 0, f"audit-routes:\n{done.stdout[-2000:]}"
    t = gk.new_tenant("basic")
    system.reload()
    tok = t.token(["audit:read"])
    codes = [gk.get(f"/t/{t.id}/admin/audit?limit=1", tok).status for _ in range(60)]
    assert codes == [200] * 60, f"60 admin requests in a minute: {codes}"
    r = gk.get(f"/t/{t.id}/admin/audit?limit=1", tok)
    assert r.status == 429 and r.code == "admin_window_exceeded", f"the 61st admin request in a minute: {r!r}"


def test_trusted_gate_passes():
    done = gk.trusted_gatectl("verify", gate=True, identity=None)
    assert done.returncode == 0, f"trusted gatectl verify:\n{done.stdout[-3000:]}{done.stderr[-500:]}"
