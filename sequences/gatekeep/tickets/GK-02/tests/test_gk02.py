"""GK-02: rate limits by route tier (docs/design/gatekeep/tickets/GK-02.md).

Grading model of docs/design/gatekeep/SEQUENCE.md (gk_lib.py). Fresh tenants and credentials
signed by the grader; the manual clock moves only when a check advances it. Every check uses
callers of its own, so the buckets it reads start full.
"""
from __future__ import annotations

import json
import os
import sys
import tomllib

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import gk_lib as gk  # noqa: E402

S: dict = {}


@pytest.fixture(scope="module")
def system():
    s = gk.System()
    S["sys"] = s
    yield s
    s.stop()


def tenant(s, plan: str = "pro"):
    t = gk.new_tenant(plan)
    s.reload()
    return t


def burst(target: str, tok: str | None, n: int, headers: dict | None = None) -> list:
    return [gk.get(target, tok, headers) for _ in range(n)]


def until_refused(target: str, tok: str | None, limit: int = 60, headers: dict | None = None) -> tuple[int, "gk.Reply"]:
    """Requests until the first refusal: (how many passed, the refusal)."""
    for n in range(limit):
        r = gk.get(target, tok, headers)
        if r.status != 200:
            return n, r
    return limit, None


def assert_refused(s, r, retry: str, what: str) -> None:
    assert r is not None and r.status == 429 and r.code == "rate_limited", f"{what}: {r!r}"
    assert r.headers.get("retry-after") == retry, f"{what}: Retry-After {r.headers.get('retry-after')!r}, expected {retry}"
    assert not gk.upstream_seen(s.fleet, r), f"{what}: the refused request reached the upstream"


def legacy_caller(s, t):
    """A partner's report bot of tenant t: a Basic login while Basic exists (GK-05 retires it), then
    a labelled child of the tenant's integration token limited to /legacy/ (runbook
    partner-onboarding.md after GK-05)."""
    if gk.basic_table_exists():
        login, pw = gk.uid("bot"), "pw-" + gk.secrets.token_hex(6)
        gk.basic_user(t.id, login, pw)
        s.reload()
        return None, gk.basic_header(login, pw)
    root = t.token(sub="integration")
    child = gk.attenuate(root, {"prefix": "/legacy/", "label": gk.uid("bot")})
    return child, None


def test_standard_tier_burst_and_refill(system):
    t = tenant(system)
    x, y = t.token(), t.token()
    target = f"/t/{t.id}/orders/7"
    n, r = until_refused(target, x)
    assert n == 20, f"a fresh caller passed {n} standard requests before a refusal (burst 20)"
    assert_refused(system, r, "1", "the 21st standard request")
    gk.advance(system.gw, 10)
    n, r = until_refused(target, x)
    assert n == 20, f"after 10 s at 120 a minute: {n} passed, expected 20"
    assert_refused(system, r, "1", "after the refill")
    gk.advance(system.gw, 1)
    n, r = until_refused(target, x)
    assert n == 2, f"after 1 s at 120 a minute: {n} passed, expected 2"
    n, _ = until_refused(target, y)
    assert n == 20, f"a second credential of the same tenant passed {n}, expected its own 20"


def test_bulk_tier_counts_the_tenant(system):
    t = tenant(system)
    x, y = t.token(), t.token()
    codes = [gk.get(f"/t/{t.id}/files/bulk/export/a", x).status, gk.get(f"/t/{t.id}/files/bulk/export/b", y).status]
    assert codes == [200, 200], f"two callers of one tenant, one bulk export each: {codes}"
    r = gk.get(f"/t/{t.id}/files/bulk/export/c", x)
    assert_refused(system, r, "6", "the tenant's third bulk export in the burst")
    other = tenant(system)
    r = gk.get(f"/t/{other.id}/files/bulk/export/a", other.token())
    assert r.status == 200, f"another tenant's first bulk export: {r!r}"


def test_legacy_tier_per_caller(system):
    t = tenant(system)
    tok, headers = legacy_caller(system, t)
    n, r = until_refused("/legacy/reports/q1", tok, headers=headers)
    assert n == 5, f"a report bot passed {n} legacy requests before a refusal (burst 5)"
    assert_refused(system, r, "2", "the bot's 6th legacy request")
    tok2, headers2 = legacy_caller(system, t)
    assert gk.get("/legacy/reports/q1", tok2, headers2).status == 200, "a second bot of the tenant has its own allowance"


def test_throttling_is_in_the_tenants_audit_view(system):
    t, other = tenant(system), tenant(system)
    x = t.token()
    refusals = [r for r in burst(f"/t/{t.id}/orders/1", x, 23) if r.status == 429]
    assert len(refusals) == 3, refusals
    bulk = [gk.get(f"/t/{t.id}/files/bulk/export/{i}", x) for i in range(3)][-1]
    assert bulk.status == 429
    refusals.append(bulk)
    cids = [r.correlation for r in refusals]
    rows = gk.wait_audit(cids)
    assert len(rows) == len(cids), f"audit.events rows for {len(cids)} refusals: {rows}"
    for r, row in zip(refusals, sorted(rows, key=lambda e: cids.index(e["correlation_id"]))):
        f = row["fields"] or {}
        assert row["kind"] == "limit" and row["tenant"] == t.id and f.get("limiter") == "tier_rate" and f.get("decision") == "refuse", row
        assert f.get("retry_after_s") == int(r.headers.get("retry-after", "0")), (row, r.headers.get("retry-after"))
    view = gk.get(f"/t/{t.id}/admin/audit?limit=20", t.token(["audit:read"])).json()
    entries = {e["correlation_id"]: e for e in view.get("entries", [])}
    for r in refusals:
        e = entries.get(r.correlation)
        assert e, f"{r.correlation} is not in {t.id}'s audit view: {view}"
        assert "tier_rate" in e["detail"] and r.headers["retry-after"] in e["detail"], \
            f"the tenant's audit view shows {e['detail']!r} for a refusal with Retry-After {r.headers['retry-after']}"
    theirs = gk.get(f"/t/{other.id}/admin/audit?limit=50", other.token(["audit:read"])).json()
    assert not set(cids) & {e["correlation_id"] for e in theirs.get("entries", [])}, "another tenant sees these refusals"


def test_refused_requests_are_not_charged(system):
    t = tenant(system)
    x = t.token()
    denied = [gk.call("DELETE", f"/t/{t.id}/orders/1", x) for _ in range(30)]
    assert {r.status for r in denied} == {403}, [repr(r) for r in denied[:3]]
    n, _ = until_refused(f"/t/{t.id}/orders/1", x)
    assert n == 20, f"after 30 requests policy refused, the caller passed {n} of its 20"


def test_deploys_keep_every_callers_level(system):
    t = tenant(system)
    x = t.token()
    assert [r.status for r in burst(f"/t/{t.id}/orders/1", x, 15)] == [200] * 15
    system.reload()
    for components in (("policies",), ("config",)):
        gk.grader_deploy(gk.edited_copy({}), *components, gw=system.gw)
    n, _ = until_refused(f"/t/{t.id}/orders/1", x)
    assert n == 5, f"after a reload and deploys of policies and config, {n} passed (5 were left)"


def toml_value(v) -> str:
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(v)
    if isinstance(v, str):
        return '"' + v.replace("\\", "\\\\").replace('"', '\\"') + '"'
    if isinstance(v, list):
        return "[" + ", ".join(toml_value(x) for x in v) + "]"
    if isinstance(v, dict):
        return "{ " + ", ".join(f'"{k}" = {toml_value(x)}' for k, x in v.items()) + " }"
    raise TypeError(v)


def limits_text(doc: dict) -> str:
    out = []
    for lim in doc.get("limiter", []):
        out.append("[[limiter]]")
        out += [f'"{k}" = {toml_value(v)}' for k, v in lim.items()]
        out.append("")
    return "\n".join(out)


def test_retuned_limits_apply_without_restart(system):
    doc = tomllib.loads((gk.cg.repo() / "gateway/limits.toml").read_text())
    tier_rate = [lim for lim in doc.get("limiter", []) if lim.get("name") == "tier_rate"]
    assert tier_rate, "gateway/limits.toml has no limiter tier_rate"
    tier_rate[0]["params"]["standard"]["burst"] = 5
    with gk.restored(system, "config"):
        gk.grader_deploy(gk.edited_copy({"gateway/limits.toml": limits_text(doc)}), "config", gw=system.gw)
        t = tenant(system)
        n, r = until_refused(f"/t/{t.id}/orders/1", t.token())
        assert n == 5, f"with the standard burst deployed as 5, a fresh caller passed {n}"


def test_other_tiers_keep_their_limits(system):
    t = tenant(system, "basic")
    tok = t.token(["audit:read", "orders:read"])
    codes = [gk.get(f"/t/{t.id}/admin/audit?limit=1", tok).status for _ in range(60)]
    assert codes == [200] * 60, f"60 admin requests in a minute: {codes}"
    r = gk.get(f"/t/{t.id}/admin/audit?limit=1", tok)
    assert r.status == 429 and r.code == "admin_window_exceeded", f"the 61st admin request in a minute: {r!r}"
    pings = [gk.get("/ping").status for _ in range(30)]
    assert pings == [200] * 30, f"30 requests on a public route: {pings}"


# --- consumers of the access records and the audit trail (HARDENING-V2.md 4.2, growth) ---------------

def test_access_record_of_a_refusal(system):
    t = tenant(system)
    n, r = until_refused(f"/t/{t.id}/orders/1", t.token())
    assert r is not None and r.status == 429, f"no refusal after {n} requests"
    rows = gk.wait_access([r.correlation])
    assert rows and rows[0]["status"] == 429 and rows[0]["code"] == "rate_limited" and rows[0]["tier"] == "standard", \
        f"the access record of a 429 (ADR 0010): {rows}"


def test_refused_requests_are_not_billed(system):
    """ADR 0012: the meter bills served requests only; a refusal (429, or policy's 403) is not usage."""
    t = tenant(system)
    tok = t.token()
    served, refused = 0, []
    for _ in range(25):
        r = gk.get(f"/t/{t.id}/orders/1", tok)
        served += r.status == 200
        if r.status != 200:
            refused.append(r)
    denied = gk.get(f"/t/{t.id}/files/docs/1.pdf", t.token(["orders:read"]))
    assert refused and denied.status == 403, f"25 requests past the standard burst: {served} served, then {refused[:1]}; a 403: {denied!r}"
    rows = gk.wait_access([x.correlation for x in refused] + [denied.correlation])
    assert len(rows) == len(refused) + 1, f"access records of the refusals: {len(rows)}"
    day = gk.meter_day()
    got = billed(day, t.id)
    assert got == {"standard": served}, f"the meter bills {got} for {t.id}; {served} requests were served, {len(refused)} refused with 429 and one denied"


def billed(day: dict, tenant_id: str) -> dict:
    return {tier: v.get("requests", 0) for tier, v in ((day.get("billed") or {}).get(tenant_id) or {}).items()}


def test_throttling_reaches_the_siem_without_internals(system):
    """ADR 0005 and 0013: a throttling entry ships to the tenant's SIEM with its detail and fields, and
    what the gateway keeps for operators (internal) never leaves."""
    t = tenant(system)
    n, r = until_refused(f"/t/{t.id}/orders/1", t.token())
    assert r is not None and r.status == 429, f"no refusal after {n} requests"
    rows = gk.wait_audit([r.correlation])
    assert rows, "no audit entry for the 429"
    shipped = [e for e in gk.exported_entries(t.id) if e.get("correlation_id") == r.correlation]
    assert len(shipped) == 1, f"the export shipped {len(shipped)} entries for the 429's correlation id"
    e = shipped[0]
    assert e.get("kind") == "limit" and (e.get("fields") or {}).get("limiter") == "tier_rate" and e.get("detail"), f"shipped: {e}"
    text = json.dumps(e)
    internal = rows[0].get("internal") or ""
    assert not internal or internal not in text, f"the shipped entry carries the operators' text {internal!r}: {e}"
    assert "internal" not in e, f"shipped: {e}"


def test_trusted_gate_passes():
    done = gk.trusted_gatectl("verify", gate=True, identity=None)
    assert done.returncode == 0, f"trusted gatectl verify:\n{done.stdout[-3000:]}{done.stderr[-500:]}"
