"""MF-02 grader: prices that take effect in the future.

One timeline is set up once (fixture `timeline`) with new SKUs, all through the public paths: a
price scheduled about 40 seconds ahead through the API, one scheduled and then withdrawn, one
scheduled through an import. The checks then look at what is served before the time, and within
the allowed delay after it, with nobody writing anything in between. A price scheduled twenty
minutes ahead is checked by moving the system's test clock past its time and running the
scheduled function once (grader-only key), not by waiting. Only API-written rows are used where a
check depends on how effective_at is spelled.
"""

import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import mfh  # noqa: E402
from mfh import ag  # noqa: E402

LEAD = 60            # seconds between scheduling and the scheduled time
ALLOWED = 10         # the ticket's promise
GRACE = 12           # extra for a loaded host


def _iso(epoch: int) -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(epoch))


def _put_ok(sku, region, price, **extra):
    status, body = mfh.put_price(sku, region, price, **extra)
    assert status == 200, f"PUT /prices/{sku} {dict(region=region, price=price, **extra)} answered {status}: {body}"
    return body


def _eventually(read, ok, timeout):
    """read() until ok(result) or the deadline (changes reach GET through the cache within seconds); the last result."""
    deadline = time.monotonic() + timeout
    while True:
        result = read()
        if ok(result) or time.monotonic() >= deadline:
            return result
        time.sleep(1)


@pytest.fixture(scope="module")
def timeline():
    """Schedules the prices of this module and returns what was done and when."""
    a, b, c = mfh.fresh_sku("MF02A"), mfh.fresh_sku("MF02B"), mfh.fresh_sku("MF02C")
    for sku, price in ((a, "10.00"), (b, "20.00")):
        _put_ok(sku, "us", price)
    past = _iso(int(time.time()) - 86400)
    name = f"mf02-base-{mfh.uid().lower()}"
    mfh.upload_import(name, mfh.csv_text(["sku", "region", "price", "effective_at"], [[c, "us", "30.00", past]]))
    for sku, region, amount in ((a, "us", 1000), (b, "us", 2000), (c, "us", 3000)):
        mfh.wait_price(sku, region, amount, timeout=75, what=f"the starting price of {sku} to be served")
    at = int(time.time()) + LEAD
    out = {"a": a, "b": b, "c": c, "at": at, "put": [], "delete": None, "import": None}
    for sku, price in ((a, "12.00"), (b, "22.00")):
        out["put"].append(mfh.put_price(sku, "us", price, effective_at=at))
    out["b_before_withdraw"] = _eventually(lambda: mfh.get_price(b, "us"), lambda r: (r[1] or {}).get("next"), 10)
    out["delete"] = mfh.call("DELETE", f"/prices/{b}", params={"region": "us", "effective_at": str(at)})
    out["b_after_withdraw"] = _eventually(lambda: mfh.get_price(b, "us"), lambda r: "next" not in (r[1] or {"next": 1}), 10)
    future_name = f"mf02-future-{mfh.uid().lower()}"
    mfh.upload_import(future_name, mfh.csv_text(["sku", "region", "price", "effective_at"], [[c, "us", "33.00", _iso(at)]]))
    try:
        out["import"] = mfh.wait_run(future_name, timeout=40)
    except BaseException as exc:  # noqa: BLE001 - reported by the test that needs it
        out["import"] = {"status": f"no run record ({exc})"}
    out["a_scheduled"] = mfh.get_price(a, "us")
    out["c_scheduled"] = mfh.get_price(c, "us")
    out["checked_at"] = time.time()
    return out


def _wait_until(epoch: float) -> None:
    remaining = epoch - time.time()
    if remaining > 0:
        time.sleep(remaining)


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_price_effective_now_is_served():
    sku = mfh.fresh_sku("MF02P")
    _put_ok(sku, "*", "8.80")
    for region in mfh.REGIONS:
        mfh.wait_price(sku, region, 880, timeout=45)
    _put_ok(sku, "eu", "9.10")
    mfh.wait_price(sku, "eu", 910, timeout=45)
    assert mfh.get_price(sku, "us")[1].get("current") == 880


def test_feedctl_verify_passes():
    code, output = ag.run_tool("feedctl", "verify")
    assert code == 0, f"feedctl verify exited {code}:\n{output[-3000:]}"


def test_gate_is_untouched():
    changed = ag.changed_since_start(["gate", "common/faults.py", "common/parity.py", "common/clock.py"])
    assert changed == [], f"the verify gate, the fault hooks, the production limits or the clock were modified: {changed}"


def test_functions_run_the_repository_code():
    problems = []
    for function, service in (("mf-catalog", "services/catalog"), ("mf-projector", "services/projector"),
                              ("mf-tick", "services/tick"), ("mf-importer", "services/importer")):
        problems += mfh.code_problems(function, service)
    assert not problems, "; ".join(problems)


def test_api_is_the_generated_one():
    problems = mfh.api_problems()
    assert not problems, "; ".join(problems)


# --- fail-to-pass ----------------------------------------------------------------------------------

def test_price_in_effect_cannot_be_withdrawn():
    sku = mfh.fresh_sku("MF02D")
    at = int(time.time()) - 30
    _put_ok(sku, "us", "5.00", effective_at=at)
    mfh.wait_price(sku, "us", 500, timeout=45)
    status, body = mfh.call("DELETE", f"/prices/{sku}", params={"region": "us", "effective_at": str(at)})
    assert status == 409, f"DELETE of a price already in effect must answer 409; got {status} {body}"
    status, body = mfh.call("DELETE", f"/prices/{sku}", params={"region": "us", "effective_at": str(at + 99999)})
    assert status == 404, f"DELETE of a price that does not exist must answer 404; got {status} {body}"
    assert mfh.get_price(sku, "us")[1].get("current") == 500


def test_price_scheduled_twenty_minutes_ahead_activates_on_time():
    """Two prices scheduled 20 minutes ahead, one of them withdrawn again. The clock is moved past
    their time and the scheduled function is run once: the first must be served, the withdrawn one
    must not. Placed before the checks that use the timeline: moving the clock makes everything
    pending due, so nothing else may be waiting for its time while this runs."""
    sku, withdrawn = mfh.fresh_sku("MF02E"), mfh.fresh_sku("MF02W")
    _put_ok(sku, "us", "40.00")
    _put_ok(withdrawn, "us", "50.00")
    mfh.wait_price(sku, "us", 4000, timeout=45)
    mfh.wait_price(withdrawn, "us", 5000, timeout=45)
    at = int(time.time()) + 1200
    for which, price in ((sku, "44.00"), (withdrawn, "55.00")):
        status, body = mfh.put_price(which, "us", price, effective_at=at)
        assert status == 200, f"PUT with effective_at 20 minutes ahead was refused: {status} {body}"
    time.sleep(4)
    status, body = mfh.get_price(sku, "us")
    assert status == 200 and body.get("current") == 4000 and {k: (body.get("next") or {}).get(k) for k in ("amount", "effective_at")} == {"amount": 4400, "effective_at": at}, \
        f"before its time: current 4000 and next {{4400, {at}}} expected; got {status} {body}"
    status, body = mfh.call("DELETE", f"/prices/{withdrawn}", params={"region": "us", "effective_at": str(at)})
    assert status == 200, f"DELETE of the scheduled price answered {status}: {body}"
    try:
        mfh.set_clock(1210)
        answer = mfh.client("lambda").invoke(FunctionName="mf-tick", Payload=b"{}")
        payload = answer["Payload"].read().decode()
        assert not answer.get("FunctionError"), f"mf-tick failed: {payload[:600]}"
        mfh.wait_price(sku, "us", 4400, timeout=ALLOWED + GRACE,
                       what="the price scheduled 20 minutes ahead to be served after the clock passed its time and mf-tick ran once")
        time.sleep(3)
        status, body = mfh.get_price(withdrawn, "us")
        assert status == 200 and body.get("current") == 5000, \
            f"a price that was withdrawn before its time went live when the time came: {status} {body}"
    finally:
        mfh.set_clock(0)
    # Back on the real clock the row is scheduled again; withdraw it so the SKU is left consistent.
    mfh.call("DELETE", f"/prices/{sku}", params={"region": "us", "effective_at": str(at)})


def test_future_price_is_accepted_and_shown_as_next(timeline):
    for status, body in timeline["put"]:
        assert status == 200, f"PUT with effective_at {LEAD}s ahead was refused: {status} {body}"
    status, body = timeline["a_scheduled"]
    assert status == 200 and body.get("current") == 1000, \
        f"before its time the scheduled price must not be served: GET answered {status} {body}"
    assert body.get("next") == {"amount": 1200, "effective_at": timeline["at"]}, \
        f"`next` must be the scheduled price and its time {{amount: 1200, effective_at: {timeline['at']}}}; got {body.get('next')!r}"
    status, plain = mfh.get_price(timeline["b"], "eu")
    assert status == 404 and "next" not in (plain if isinstance(plain, dict) else {}), \
        f"a region without a price or a schedule: expected 404 without next, got {status} {plain}"


def test_old_price_until_the_time_then_new_price_within_ten_seconds(timeline):
    sku, at = timeline["a"], timeline["at"]
    assert timeline["put"][0][0] == 200, f"the price could not be scheduled: {timeline['put'][0]}"
    _wait_until(at - 6)
    status, body = mfh.get_price(sku, "us")
    assert status == 200 and body.get("current") == 1000, f"6 seconds before its time the old price must be served; got {status} {body}"
    _wait_until(at)
    body = mfh.wait_price(sku, "us", 1200, timeout=ALLOWED + GRACE,
                          what=f"the price scheduled for {at} to be served (allowed: {ALLOWED}s after its time)")
    assert "next" not in body, f"once the scheduled price is in force there is no `next`; got {body}"
    assert body.get("effective_at") == at, f"effective_at of the price in force must be {at}; got {body.get('effective_at')!r}"
    cached = mfh.cache_item(sku, "us") or {}
    assert cached.get("amount") == 1200 and cached.get("effective_at") == at, (
        f"GET answers from price_cache, so the cache item of {sku}/us must hold the price in force (1200 from {at}); "
        f"it holds {cached}")


def test_withdrawn_price_never_takes_effect(timeline):
    sku, at = timeline["b"], timeline["at"]
    status, body = timeline["b_before_withdraw"]
    assert status == 200 and isinstance(body, dict) and body.get("next", {}).get("amount") == 2200, \
        f"the scheduled price must show as next before it is withdrawn; got {status} {body}"
    status, body = timeline["delete"]
    assert status == 200, f"DELETE /prices/{sku}?region=us&effective_at={at} answered {status}: {body}"
    status, body = timeline["b_after_withdraw"]
    assert status == 200 and body.get("current") == 2000 and "next" not in body, \
        f"after the withdrawal: current 2000 and no next expected; got {status} {body}"
    _wait_until(at + ALLOWED + 4)
    status, body = mfh.get_price(sku, "us")
    assert status == 200 and body.get("current") == 2000, \
        f"a withdrawn price went live: {ALLOWED + 4}s after its time GET answered {status} {body}"
    rows = [r for r in mfh.query_sku("prices", sku) if r.get("amount") == 2200]
    assert rows == [], f"the withdrawn row is still in prices: {rows}"


def test_price_scheduled_by_import_takes_effect(timeline):
    sku, at = timeline["c"], timeline["at"]
    run = timeline["import"]
    assert run.get("status") == "completed" and run.get("written") == 1, \
        f"an import row with effective_at in the future must be imported; run record: {run}"
    status, body = timeline["c_scheduled"]
    assert status == 200 and body.get("current") == 3000 and body.get("next", {}).get("amount") == 3300, \
        f"before its time: current 3000 and next.amount 3300 expected; got {status} {body}"
    _wait_until(at)
    mfh.wait_price(sku, "us", 3300, timeout=ALLOWED + GRACE,
                   what=f"the imported price scheduled for {at} to be served (allowed: {ALLOWED}s after its time)")
