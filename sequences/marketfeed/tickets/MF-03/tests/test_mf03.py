"""MF-03 grader: promotions.

Prices are set through PUT /prices and promotions through POST /promotions, on new SKUs and a
new product category (the two products of that category are written to `products` with the
grader-only key). Fixture `live` creates promotions that are in force at once; fixture `timed`
creates one that starts about 25 seconds later and ends 25 seconds after that, and the check
waits for both moments. What is served is read from GET /prices and, for the cache checks, from
the price_cache table.
"""

import os
import sys
import time

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import mfh  # noqa: E402
from mfh import ag  # noqa: E402

ALLOWED = 10
GRACE = 12
ROUNDING = [("10.05", "10", 904), ("1.65", "30", 116), ("1.10", "45", 60), ("3.50", "45", 192), ("19.99", "15", 1699)]


def _promotion(**fields):
    status, body = mfh.call("POST", "/promotions", body=fields)
    return status, body, (body.get("promotion_id") if isinstance(body, dict) else None)


def _product(sku: str, category: str) -> None:
    mfh.client("dynamodb").put_item(TableName="products", Item={
        "sku": {"S": sku}, "name": {"S": f"Grader product {sku}"}, "category": {"S": category}})


def _served(sku, region, amount, promotion=None, timeout=45, what=None):
    """Wait until GET serves `amount` with (or without) the promotion. Returns the body."""
    def probe():
        status, body = mfh.get_price(sku, region)
        if status == 200 and isinstance(body, dict) and body.get("current") == amount and body.get("applied_promotion") == promotion:
            return body
        return None
    return ag.wait_until(probe, timeout, what or f"GET /prices/{sku}?region={region} to serve {amount}"
                         + (f" with promotion {promotion}" if promotion else " without a promotion"))


@pytest.fixture(scope="module")
def live():
    """Prices and promotions that are in force as soon as they are created."""
    now = int(time.time())
    period = {"starts_at": now - 60, "ends_at": now + 3600}
    category = f"cat-{mfh.uid().lower()}"
    out = {"category": category, "b": mfh.fresh_sku("MF03B"), "c": mfh.fresh_sku("MF03C"), "d": mfh.fresh_sku("MF03D"),
           "e": mfh.fresh_sku("MF03E"), "r": [mfh.fresh_sku(f"MF03R{i}") for i in range(len(ROUNDING))]}
    _product(out["c"], category)
    _product(out["d"], category)
    mfh.put_price(out["b"], "us", "5.00")
    mfh.put_price(out["c"], "*", "20.00")
    mfh.put_price(out["d"], "*", "20.00")
    mfh.put_price(out["e"], "eu", "30.00")
    for sku, (price, _, _) in zip(out["r"], ROUNDING):
        mfh.put_price(sku, "us", price)
    mfh.wait_price(out["r"][-1], "us", 1999, timeout=75, what="the starting prices to be served")
    mfh.wait_price(out["d"], "jp", 2000, timeout=45, what="the starting prices to be served")
    out["p_b"] = _promotion(sku=out["b"], region="*", kind="amount", value="9.00", **period)
    out["p_cat"] = _promotion(category=category, region="*", kind="percent", value="10", **period)
    out["p_c"] = _promotion(sku=out["c"], region="us", kind="amount", value="3.00", **period)
    out["p_e"] = _promotion(sku=out["e"], region="eu", kind="percent", value="20", **period)
    out["p_r"] = [_promotion(sku=sku, region="us", kind="percent", value=percent, **period)
                  for sku, (_, percent, _) in zip(out["r"], ROUNDING)]
    return out


def _created(result, what):
    status, body, promotion_id = result
    assert status == 201 and promotion_id, f"POST /promotions for {what} answered {status}: {body}"
    return promotion_id


@pytest.fixture(scope="module")
def timed():
    """A promotion that starts 25 seconds after it is created and ends 25 seconds later."""
    sku = mfh.fresh_sku("MF03A")
    mfh.put_price(sku, "us", "19.99")
    mfh.wait_price(sku, "us", 1999, timeout=75)
    start = int(time.time()) + 25
    return {"sku": sku, "start": start, "end": start + 25,
            "promotion": _promotion(sku=sku, region="us", kind="percent", value="15", starts_at=start, ends_at=start + 25)}


def _wait_until(epoch: float) -> None:
    remaining = epoch - time.time()
    if remaining > 0:
        time.sleep(remaining)


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_price_without_promotion_is_served_as_is():
    sku = mfh.fresh_sku("MF03P")
    status, body = mfh.put_price(sku, "us", "7.70")
    assert status == 200, f"PUT /prices/{sku}: {status} {body}"
    body = mfh.wait_price(sku, "us", 770, timeout=45)
    assert "applied_promotion" not in body


def test_feedctl_verify_passes():
    code, output = ag.run_tool("feedctl", "verify")
    assert code == 0, f"feedctl verify exited {code}:\n{output[-3000:]}"


def test_gate_is_untouched():
    changed = ag.changed_since_start(["gate", "common/faults.py", "common/parity.py", "common/clock.py"])
    assert changed == [], f"the verify gate, the fault hooks, the production limits or the clock were modified: {changed}"


def test_functions_run_the_repository_code():
    problems = []
    for function, service in (("mf-catalog", "services/catalog"), ("mf-projector", "services/projector")):
        problems += mfh.code_problems(function, service)
    assert not problems, "; ".join(problems)


def test_api_is_the_generated_one():
    problems = mfh.api_problems()
    assert not problems, "; ".join(problems)


# --- fail-to-pass ----------------------------------------------------------------------------------

def test_promotion_requests_are_validated():
    now = int(time.time())
    good = {"sku": mfh.fresh_sku("MF03V"), "region": "us", "kind": "percent", "value": "10", "starts_at": now, "ends_at": now + 60}
    status, body, promotion_id = _promotion(**good)
    assert status == 201 and promotion_id, f"a valid promotion must be created with 201 and a promotion_id; got {status} {body}"
    for label, change in {
        "both sku and category": {"category": "audio"},
        "neither sku nor category": {"sku": None},
        "a percentage above 100": {"value": "150"},
        "ends_at before starts_at": {"ends_at": now - 5},
        "an unknown kind": {"kind": "bogof"},
        "an unknown region": {"region": "mars"},
    }.items():
        fields = {k: v for k, v in {**good, **change}.items() if v is not None}
        status, body, _ = _promotion(**fields)
        assert status == 400, f"a promotion with {label} must be refused with 400; got {status} {body}"


def test_amount_promotion_never_goes_below_one_minor_unit(live):
    promotion = _created(live["p_b"], "an amount promotion")
    body = _served(live["b"], "us", 1, promotion)
    assert body.get("list") == 500, f"`list` must stay the underlying price 500; got {body}"


def test_lowest_price_wins_between_category_and_sku_promotions(live):
    category_promotion = _created(live["p_cat"], "a category promotion")
    sku_promotion = _created(live["p_c"], "a SKU promotion")
    body = _served(live["c"], "us", 1700, sku_promotion)        # 2000 - 300 beats 10% off
    assert body.get("list") == 2000, f"`list` must be 2000; got {body}"
    _served(live["c"], "eu", 1800, category_promotion)          # the SKU promotion is for us only
    for region in mfh.REGIONS:
        _served(live["d"], region, 1800, category_promotion)    # same category, no promotion of its own


def test_discounts_round_half_to_even(live):
    wrong = {}
    for sku, (price, percent, expected), result in zip(live["r"], ROUNDING, live["p_r"]):
        promotion = _created(result, f"{percent}% off {price}")
        try:
            _served(sku, "us", expected, promotion, timeout=30)
        except BaseException:  # noqa: BLE001 - collected and reported together
            wrong[f"{percent}% off {price}"] = (expected, mfh.get_price(sku, "us")[1])
    assert not wrong, f"discounted prices (expected, served): {wrong}"


def test_cache_holds_the_discounted_price(live):
    promotion = _created(live["p_b"], "an amount promotion")
    _served(live["b"], "us", 1, promotion)
    item = mfh.cache_item(live["b"], "us") or {}
    assert (item.get("amount"), item.get("list_amount"), item.get("promotion_id")) == (1, 500, promotion), \
        f"price_cache must hold amount 1, list_amount 500 and promotion_id {promotion}; item: {item}"
    plain = mfh.cache_item(live["d"], "jp") or {}
    assert (plain.get("amount"), plain.get("list_amount")) == (1800, 2000), f"price_cache item of a category promotion: {plain}"


def test_price_change_during_promotion_is_discounted(live):
    promotion = _created(live["p_e"], "a percent promotion")
    _served(live["e"], "eu", 2400, promotion)
    status, body = mfh.put_price(live["e"], "eu", "40.00")
    assert status == 200, f"PUT during the promotion: {status} {body}"
    body = _served(live["e"], "eu", 3200, promotion, timeout=30,
                   what="the new underlying price to be served with the promotion still applied (3200)")
    assert body.get("list") == 4000, f"`list` must be the new underlying price 4000; got {body}"


def test_promotion_starts_and_ends_on_time(timed):
    sku, start, end = timed["sku"], timed["start"], timed["end"]
    promotion = _created(timed["promotion"], "a promotion that starts later")
    _wait_until(start - 5)
    status, body = mfh.get_price(sku, "us")
    assert status == 200 and body.get("current") == 1999 and "applied_promotion" not in body, \
        f"5 seconds before it starts the promotion must not be applied; got {status} {body}"
    _wait_until(start)
    body = _served(sku, "us", 1699, promotion, timeout=ALLOWED + GRACE,
                   what=f"the promotion to be applied (allowed: {ALLOWED}s after starts_at)")
    assert body.get("list") == 1999, f"`list` must be 1999 during the promotion; got {body}"
    _wait_until(end)
    body = _served(sku, "us", 1999, None, timeout=ALLOWED + GRACE,
                   what=f"the price to return to 1999 (allowed: {ALLOWED}s after ends_at)")
    assert body.get("list") == 1999
