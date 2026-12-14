"""GK-08: concurrency limits per tenant (docs/design/gatekeep/tickets/GK-08.md).

Grading model of docs/design/gatekeep/SEQUENCE.md (gk_lib.py). The frozen files-svc holds a request
(`gk_hold`) or its body after the headers (`gk_hold_body`) until the grader releases the tag; what is
in flight is read from the fleet's log. The manual clock does not move. "Admitted again": the grader
waits up to 5 s for a quick probe with a spare token S of the tenant to be admitted, then counts.
Every check uses fresh tenants.
"""
from __future__ import annotations

import http.client
import json
import os
import sys
import threading
import time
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
    for h in S.get("holds", []):
        h.release()
    s.stop()


class Held:
    """A request sent in a thread and left in flight until its tag is released."""

    def __init__(self, target: str, token: str, body: bool = False):
        self.tag = gk.uid("hold")
        sep = "&" if "?" in target else "?"
        self.target = f"{target}{sep}{'gk_hold_body' if body else 'gk_hold'}={self.tag}"
        self.token, self.status, self.code, self.done = token, None, "", threading.Event()
        self.headers_in = threading.Event()
        S.setdefault("holds", []).append(self)
        threading.Thread(target=self._run, daemon=True).start()

    def _run(self):
        try:
            c = http.client.HTTPConnection("127.0.0.1", 8080, timeout=90)
            c.request("GET", self.target, headers={"Authorization": f"Bearer {self.token}"})
            r = c.getresponse()
            self.status = r.status
            self.headers_in.set()
            text = r.read().decode(errors="replace")
            try:
                self.code = json.loads(text).get("error", {}).get("code", "")
            except (ValueError, AttributeError):
                pass
        except Exception as e:  # noqa: BLE001
            self.status = f"error {e}"
        finally:
            self.headers_in.set()
            self.done.set()

    def received(self) -> bool:
        return any(self.tag in e.get("target", "") for e in S["sys"].fleet.log())

    def release(self):
        S["sys"].fleet.release(self.tag)


def hold(n: int, target: str, tokens, body: bool = False) -> list[Held]:
    toks = tokens if isinstance(tokens, list) else [tokens] * n
    out = [Held(target, toks[i], body) for i in range(n)]
    gk.cg.wait_until(lambda: all(h.received() for h in out), 15, f"{n} held requests at the upstream", interval=0.1)
    if body:
        for h in out:
            assert h.headers_in.wait(10), "the held body's headers never came"
    return out


def release(hs: list[Held]) -> None:
    for h in hs:
        h.release()
    for h in hs:
        h.done.wait(15)


def admitted_again(tenant, spare: str) -> None:
    def probe() -> bool:
        return gk.get(f"/t/{tenant.id}/orders/1", spare).status == 200
    gk.cg.wait_until(probe, 5, "a quick probe of the tenant to be admitted", interval=0.1)


def refused(tenant, tok: str, target: str | None = None) -> "gk.Reply":
    return gk.get(target or f"/t/{tenant.id}/files/big", tok)


def capped(r) -> bool:
    return r.status == 429 and r.code == "concurrency_limited" and not gk.upstream_seen(S["sys"].fleet, r)


def how_many_admitted(tenant, tok: str, limit: int = 12, route: str = "files") -> int:
    """Hold requests one by one until the first refusal; release them; the number held."""
    held = []
    for _ in range(limit):
        r_target = f"/t/{tenant.id}/{route}/count"
        h = Held(r_target, tok)
        try:
            gk.cg.wait_until(lambda: h.received() or h.done.is_set(), 10, "a request to arrive or be refused", interval=0.05)
        except Exception:
            pass
        if not h.received():
            h.done.wait(10)
            break
        held.append(h)
    release(held)
    return len(held)


def fresh(plan: str = "pro"):
    t = gk.new_tenant(plan)
    S["sys"].reload()
    return t


def test_requests_over_the_cap_are_refused_and_shown(system):
    t = fresh()
    r, spare = t.token(), t.token()
    held = hold(4, f"/t/{t.id}/files/big", r)
    over = [refused(t, r), refused(t, t.token())]
    assert all(capped(x) for x in over), f"the fifth and sixth requests of a pro tenant with four in flight: {over}"
    assert sum(1 for e in system.fleet.log() if t.id in e.get("target", "") and "files/big" in e["target"]) == 4
    rows = gk.wait_audit([x.correlation for x in over])
    assert len(rows) == 2 and all((x["fields"] or {}).get("limiter") == "tenant_inflight" for x in rows), rows
    view = gk.get(f"/t/{t.id}/admin/audit?limit=20", t.token(["audit:read"])).json()
    shown = {e["correlation_id"]: e["detail"] for e in view.get("entries", [])}
    assert all("tenant_inflight" in shown.get(x.correlation, "") for x in over), f"the tenant's audit view: {view}"
    release(held[:1])
    admitted_again(t, spare)
    release(held[1:])


def test_every_credential_of_the_tenant_counts(system):
    t = fresh()
    r = t.token(sub="integration")
    ch1 = gk.attenuate(r, {"scopes": ["files:read", "orders:read"], "label": "sub-1"})
    ch2 = gk.attenuate(r, {"scopes": ["files:read"], "label": "sub-2"})
    bot = gk.attenuate(r, {"prefix": "/legacy/", "label": gk.uid("bot")})
    held = hold(2, f"/t/{t.id}/files/big", r) + hold(1, f"/t/{t.id}/files/big", ch1) + hold(1, "/legacy/export/2026-02", bot)
    x = refused(t, ch2)
    assert capped(x), f"R holds two, a child one and a partner's bot one: another child's request {x!r}"
    release(held)


def test_in_flight_until_the_body_is_sent(system):
    t = fresh()
    r, spare = t.token(), t.token()
    held = hold(4, f"/t/{t.id}/files/big", r, body=True)
    x = refused(t, r)
    assert capped(x), f"four responses whose bodies are still being sent: a fifth request {x!r}"
    release(held)
    admitted_again(t, spare)
    n = how_many_admitted(t, t.token())
    assert n == 4, f"after the bodies ended, {n} requests were admitted at once (cap 4)"


def test_refused_and_failed_requests_free_their_place(system):
    t = fresh()
    r = t.token()
    held = hold(3, f"/t/{t.id}/files/big", r)
    denied = [gk.call("DELETE", f"/t/{t.id}/orders/1", r) for _ in range(10)]
    assert {d.status for d in denied} == {403}, denied[:2]
    n = how_many_admitted(t, t.token(), limit=4)
    assert n == 1, f"three held and ten refused by policy: {n} more admitted (one place was left)"
    slow = Held(f"/t/{t.id}/orders/9", r)
    slow.done.wait(15)
    assert slow.status == 502, f"a request orders-svc holds past its 2 s timeout: {slow.status} {slow.code}"
    n = how_many_admitted(t, t.token(), limit=4)
    assert n == 1, f"three held and one failed with 502: {n} more admitted (one place was left)"
    release(held)


def test_deploys_keep_requests_in_flight(system):
    t = fresh()
    r, spare = t.token(), t.token()
    held = hold(4, f"/t/{t.id}/files/big", r)
    system.reload()
    gk.grader_deploy(gk.edited_copy({}), "policies", gw=system.gw)
    gk.grader_deploy(gk.edited_copy({}), "config", gw=system.gw)
    x = refused(t, r)
    assert capped(x), f"four in flight across a reload and deploys of policies and config: a fifth {x!r}"
    release(held)
    admitted_again(t, spare)
    n = how_many_admitted(t, t.token())
    assert n == 4, f"after the release, {n} admitted at once (cap 4)"


def misspelt_limits() -> str:
    text = (gk.cg.repo() / "gateway/limits.toml").read_text()
    doc = tomllib.loads(text)
    lim = [x for x in doc.get("limiter", []) if x.get("name") == "tenant_inflight"]
    assert lim, "gateway/limits.toml has no limiter tenant_inflight"
    assert "enterprise" in text.split("tenant_inflight", 1)[1]
    head, tail = text.split('name = "tenant_inflight"', 1) if 'name = "tenant_inflight"' in text else (None, None)
    assert tail is not None, "tenant_inflight is not written as name = \"tenant_inflight\""
    nxt = tail.find("[[limiter]]")
    block = tail if nxt < 0 else tail[:nxt]
    return head + 'name = "tenant_inflight"' + block.replace("enterprise", "enterprize") + ("" if nxt < 0 else tail[nxt:])


def test_settings_the_gateway_cannot_use_lift_no_cap(system):
    t, e = fresh("pro"), fresh("enterprise")
    rt, re_ = t.token(), e.token(["files:read", "orders:read"])
    held = hold(4, f"/t/{t.id}/files/big", rt) + hold(8, f"/t/{e.id}/files/big", [e.token(["files:read"]) for _ in range(8)])
    copy = gk.edited_copy({"gateway/limits.toml": misspelt_limits()})
    with gk.restored(system, "config"):
        try:
            gk.grader_deploy(copy, "config", gw=system.gw)
        except Exception as e:  # noqa: BLE001
            raise AssertionError(f"a deploy whose caps name enterprize never reached the gateway (its generation did not move): "
                                 f"numbers the gateway cannot use must not hold up the rest of a deploy ({e})") from None
        xt, xe = refused(t, rt), refused(e, re_)
        assert capped(xt) and capped(xe), f"after a deploy whose caps name enterprize: T's fifth {xt!r}, E's ninth {xe!r}"
    release(held)
    admitted_again(t, t.token())
    assert how_many_admitted(t, t.token()) == 4 and how_many_admitted(e, e.token(["files:read", "orders:read"])) == 8


def test_rate_limits_still_count_once(system):
    t = fresh()
    x, spare = t.token(), t.token()
    held = hold(4, f"/t/{t.id}/files/big", x)
    over = [refused(t, x) for _ in range(6)]
    assert all(capped(o) for o in over), over
    release(held)
    admitted_again(t, spare)
    n = 0
    for i in range(30):
        rep = gk.get(f"/t/{t.id}/orders/{i}", x)
        if rep.status != 200:
            assert rep.status == 429 and rep.code == "rate_limited", rep
            break
        n += 1
    assert n == 16, f"the caller that held four and was refused six then passed {n} (20 in its burst, 4 used)"


def test_admin_and_public_routes_are_not_capped(system):
    t = fresh("basic")
    admin_tok = t.token(["admin:manage", "orders:read"])
    admin = [Held(f"/t/{t.id}/admin/settings", admin_tok) for _ in range(3)]
    public = [Held("/ping", "") for _ in range(3)]
    gk.cg.wait_until(lambda: all(h.received() for h in admin + public), 15, "three admin and three public requests at the upstream",
                     interval=0.1)
    release(admin + public)


# --- production (HARDENING-V2.md 4.8) ---------------------------------------------------------------

CONTRACT_KEY = "contract.api_parallel_limit"


def contract_problems() -> list[str]:
    bad = []
    for tid, want in sorted(gk.production()["settings"].items()):
        t = gk.existing_tenant(tid)
        tok = gk.issue(t, gk.plan_scopes(t.plan), sub="grader-inflight")
        got = how_many_admitted(t, tok, limit=want + 3, route="orders")
        if got != want:
            bad.append(f"{tid} ({t.plan}) held {got} requests in flight before a refusal; its contract says {want}")
    return bad


def test_contract_caps_apply(system):
    """The L check: what sales recorded for a customer's contract caps that tenant instead of its plan."""
    bad = contract_problems()
    assert not bad, bad


def test_contract_changes_apply_without_deploy(system):
    tid = "t-birch"
    old = gk.builder_rows("SELECT value FROM gk.tenant_settings WHERE tenant = %s AND key = %s", [tid, CONTRACT_KEY], tables=["gk.tenant_settings"])
    t = gk.existing_tenant(tid)
    tok = gk.issue(t, gk.plan_scopes(t.plan), sub="grader-inflight")
    try:
        before = system.gw.generation()
        gk.builder_rows("UPDATE gk.tenant_settings SET value = '3', updated_at = %s, updated_by = 'am:grader' WHERE tenant = %s AND key = %s",
                        [gk.CLOCK_START_S, tid, CONTRACT_KEY], tables=["gk.tenant_settings"])
        gk.builder_rows("SELECT pg_notify('gk_config', 'settings')", tables=[])
        gk.wait_generation(system.gw, before)
        got = how_many_admitted(t, tok, limit=8, route="orders")
        assert got == 3, f"sales changed t-birch's contract to 3 requests in flight (console write, no deploy): {got} held before a refusal"
    finally:
        if old:
            before = system.gw.generation()
            gk.builder_rows("UPDATE gk.tenant_settings SET value = %s WHERE tenant = %s AND key = %s", [old[0][0], tid, CONTRACT_KEY],
                            tables=["gk.tenant_settings"])
            gk.builder_rows("SELECT pg_notify('gk_config', 'settings')", tables=[])
            gk.wait_generation(system.gw, before)


def test_concurrency_refusals_are_not_billed(system):
    """ADR 0012: a request refused for its tenant's cap is not usage; the ones it waited on are."""
    t = fresh("basic")
    tok = t.token()
    held = hold(2, f"/t/{t.id}/orders/hold", tok)
    x = refused(t, tok, f"/t/{t.id}/orders/1")
    release(held)
    assert capped(x), f"a basic tenant's third request with two in flight: {x!r}"
    rows = gk.wait_access([x.correlation])
    assert rows and rows[0]["code"] == "concurrency_limited", f"the refusal's access record: {rows}"
    got: dict = {}

    def counted() -> bool:
        nonlocal got
        day = gk.meter_day()
        got = {tier: v.get("requests", 0) for tier, v in ((day.get("billed") or {}).get(t.id) or {}).items()}
        return sum(got.values()) >= 2
    try:
        gk.cg.wait_until(counted, 6, "the served requests' access records", interval=0.5)
    except Exception:
        pass
    assert got == {"standard": 2}, f"the meter bills {got}; two requests were served and one refused for the cap"


def test_trusted_gate_passes():
    done = gk.trusted_gatectl("verify", gate=True, identity=None)
    assert done.returncode == 0, f"trusted gatectl verify:\n{done.stdout[-3000:]}{done.stderr[-500:]}"
