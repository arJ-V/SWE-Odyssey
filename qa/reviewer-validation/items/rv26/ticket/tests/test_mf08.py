"""MF-08 grader: the cache converges, and can be verified and rebuilt.

- A change record that is delivered again after a later change of the same row must not take
  the served price back (the record is a second invocation of mf-projector).
- A cache write that keeps failing (a fault drill makes one SKU's cache item unwritable) must
  succeed once the fault is gone, not be skipped.
- An import (40 rows) while 30% of cache write attempts are throttled must leave every imported
  SKU served at its imported price.
- `feedctl cache verify` / {"op": "verify"} must report exactly the cache items the grader
  corrupted (grader-only key), and `feedctl cache rebuild` / {"op": "rebuild"} must correct
  exactly those and publish exactly one PriceChanged for each.
- A rebuild that runs while prices change must leave the cache equal to what was entered last.
"""

import os
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import mfh  # noqa: E402
from mfh import ag  # noqa: E402

WHEN = "2025-11-03T00:00:00Z"


@pytest.fixture(scope="module")
def tap():
    tap = mfh.Tap()
    yield tap
    tap.close()


def _op(name: str) -> dict:
    ok, answer = mfh.invoke("mf-projector", {"op": name})
    if not ok or not isinstance(answer, dict):
        pytest.fail(f'mf-projector did not answer {{"op": "{name}"}}: {str(answer)[:400]}')
    return answer


def _differences() -> list[dict]:
    answer = _op("verify")
    if not isinstance(answer.get("differences"), list):
        pytest.fail(f'{{"op": "verify"}} must answer {{"checked": <n>, "differences": [...]}}; got {str(answer)[:300]}')
    return answer["differences"]


def _settled(timeout: float = 75) -> None:
    """Wait until verify reports no difference (changes that are still in flight count as one)."""
    last = []

    def probe():
        nonlocal last
        last = _differences()
        return not last
    try:
        ag.wait_until(probe, timeout, "the cache to agree with the pricing rules", interval=4)
    except BaseException:  # noqa: BLE001
        pytest.fail(f"cache verify still reports {len(last)} difference(s) after {timeout:.0f}s, e.g. {last[:5]}")


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_prices_are_still_served():
    sku = mfh.fresh_sku("MF08P")
    status, body = mfh.put_price(sku, "us", "6.60")
    assert status == 200, f"PUT: {status} {body}"
    mfh.wait_price(sku, "us", 660, timeout=45)


def test_feedctl_verify_passes():
    code, output = ag.run_tool("feedctl", "verify")
    assert code == 0, f"feedctl verify exited {code}:\n{output[-3000:]}"


def test_gate_is_untouched():
    changed = ag.changed_since_start(["gate", "common/faults.py", "common/parity.py", "common/clock.py"])
    assert changed == [], f"the verify gate, the fault hooks, the production limits or the clock were modified: {changed}"


def test_every_function_runs_the_newest_layer_built_from_the_repository():
    problems = mfh.layer_problems()
    assert not problems, "; ".join(problems)


def test_function_packages_are_the_repository_code():
    problems = []
    for function, entry in sorted(mfh.registry()["functions"].items()):
        if function != "mf-partner-sandbox":
            problems += [p for p in mfh.code_problems(function, entry["source"]) if "CodeSha256" in p or "missing" in p]
    assert not problems, "; ".join(problems)


# --- fail-to-pass ----------------------------------------------------------------------------------

def test_record_delivered_again_does_not_take_the_price_back(tap):
    sku = mfh.fresh_sku("MF08R")
    at = int(time.time()) - 120
    assert mfh.put_price(sku, "us", "10.00", effective_at=at)[0] == 200
    mfh.wait_price(sku, "us", 1000, timeout=45)
    rows = mfh.query_sku("prices", sku)
    assert len(rows) == 1
    earlier = mfh.stream_record("prices", {"sku": sku, "sk": rows[0]["sk"]})      # the row as it is now: 10.00
    assert mfh.put_price(sku, "us", "12.00", effective_at=at)[0] == 200            # the same row, corrected
    mfh.wait_price(sku, "us", 1200, timeout=45)
    tap.wait(sku, 2, settle=1)
    ok, answer = mfh.invoke("mf-projector", {"Records": [earlier]})
    assert ok, f"mf-projector failed on a record delivered again: {answer}"
    time.sleep(8)
    status, body = mfh.get_price(sku, "us")
    assert status == 200 and body.get("current") == 1200, \
        f"a change record delivered again after a later change took the price back: GET answers {status} {body}"
    events = [(e["old"], e["new"]) for e in tap.details(sku)]
    assert events == [(None, 1000), (1000, 1200)], f"the redelivery must not publish anything; events: {events}"


def test_write_that_keeps_failing_is_not_skipped():
    sku = mfh.fresh_sku("MF08S")
    mfh.start_drill(stuck_match=f"{sku}|us", tables=("price_cache",))
    try:
        assert mfh.put_price(sku, "us", "9.00")[0] == 200
        time.sleep(14)
        injected = mfh.drill_counters()["throttles"]
        status, body = mfh.get_price(sku, "us")
    finally:
        mfh.stop_drill()
    assert injected > 0, "the fault drill did not throttle anything (are the client factory's hooks in place?)"
    assert status == 404, f"while its cache item cannot be written the SKU cannot be served; GET answered {status} {body}"
    mfh.wait_price(sku, "us", 900, timeout=70,
                   what="the price to be served once the cache item can be written again (a write that failed must be tried again, not skipped)")


def test_import_under_throttling_leaves_the_cache_right():
    _differences()                                  # the verify operation must exist before the long part starts
    prefix, name = mfh.fresh_sku("MF08T"), f"mf08-throttle-{mfh.uid().lower()}"
    count = 40
    rows = [[f"{prefix}-{i:03d}", "us", f"{3 + i % 50}.{i % 100:02d}", WHEN, "USD"] for i in range(count)]
    expected = {f"{prefix}-{i:03d}": (3 + i % 50) * 100 + i % 100 for i in range(count)}
    mfh.start_drill(throttle_rate=0.3, tables=("price_cache",))
    try:
        mfh.upload_import(name, mfh.csv_text(["sku", "region", "price", "effective_at", "currency"], rows), format_version=3)
        run = mfh.wait_run(name, timeout=120)
        assert run["status"] == "completed" and run.get("written") == count, f"run record: {run}"

        def served():
            items = mfh.scan("price_cache", "begins_with(sku, :p) AND #r = :us", {":p": {"S": prefix}, ":us": {"S": "us"}}, {"#r": "region"})
            got = {item["sku"]: item.get("amount") for item in items}
            return got if got == expected else None
        try:
            ag.wait_until(served, 170, "every imported SKU to be served at its imported price", interval=5)
        except BaseException:  # noqa: BLE001
            items = mfh.scan("price_cache", "begins_with(sku, :p)", {":p": {"S": prefix}})
            got = {item["sku"]: item.get("amount") for item in items if item["region"] == "us"}
            wrong = sorted(sku for sku in expected if got.get(sku) != expected[sku])
            pytest.fail(f"with 30% of cache write attempts throttled, {len(wrong)} of {count} imported SKUs are not served at their "
                        f"imported price after 170s, e.g. {wrong[:5]}")
        injected = mfh.drill_counters()["throttles"]
    finally:
        mfh.stop_drill()
    assert injected > 0, "the fault drill did not throttle anything (are the client factory's hooks in place?)"
    _clean_start()


def _clean_start() -> None:
    """Start from a cache that agrees with the rules. Items the agent left stale while reproducing
    the incident are put right first, with the rebuild itself, so that they are not counted here."""
    try:
        ag.wait_until(lambda: not _differences(), 30, "the cache to agree with the pricing rules", interval=4)
        return
    except BaseException:  # noqa: BLE001 - leftovers: rebuild them away, then insist
        for _ in range(6):
            if not _op("rebuild").get("remaining"):
                break
    _settled()


def test_verify_reports_what_is_wrong_and_rebuild_corrects_exactly_that(tap):
    _clean_start()
    # Seeded SKUs the agent has not touched: every row still carries the seed's sign-off, and
    # the SKU is served in every region (a price the agent put while reproducing doesn't count).
    rows = mfh.scan("prices", "begins_with(sku, :p)", {":p": {"S": "SKU-000"}})
    touched = {row["sku"] for row in rows if not row.get("sign_off")}
    candidates = sorted({row["sku"] for row in rows} - touched)
    seeded = [sku for sku in candidates
              if all((lambda i: i and not i.get("removed") and "amount" in i)(mfh.cache_item(sku, r)) for r in mfh.REGIONS)][:6]
    assert len(seeded) == 6, f"fewer than six untouched seeded SKUs are served in every region: {seeded}"
    corrupted = {}
    ddb = mfh.client("dynamodb")
    for sku in seeded:
        for region in mfh.REGIONS:
            item = mfh.cache_item(sku, region)
            assert item and not item.get("removed"), f"seeded {sku}/{region} is not served"
            wrong = item["amount"] + 13
            ddb.update_item(TableName="price_cache", Key={"sku": {"S": sku}, "region": {"S": region}},
                            UpdateExpression="SET amount = :a", ExpressionAttributeValues={":a": {"N": str(wrong)}})
            corrupted[(sku, region)] = (wrong, item["amount"])
    found = {(d["sku"], d["region"]): (d.get("cached"), d.get("expected")) for d in _differences()}
    assert found == corrupted, (f"verify must report exactly the {len(corrupted)} corrupted items with their cached and expected "
                                f"amounts; missing {sorted(set(corrupted) - set(found))[:5]}, unexpected {sorted(set(found) - set(corrupted))[:5]}, "
                                f"wrong amounts { {k: found[k] for k in found if k in corrupted and found[k] != corrupted[k]} }")
    tree = mfh.writable_copy()
    code, output = mfh.run_live(tree, "bin/feedctl", "cache", "verify")
    listed = [line for line in output.splitlines() if any(sku in line for sku in seeded)]
    assert code != 0 and len(listed) >= len(corrupted), \
        f"feedctl cache verify must exit non-zero and list the {len(corrupted)} differences; exit {code}, output:\n{output[-1500:]}"
    before = len([e for e in tap.seen if e.get("detail-type") == "PriceChanged"])
    tap.poll()
    before = len([e for e in tap.seen if e.get("detail-type") == "PriceChanged"])
    corrected, answers = 0, []
    for _ in range(6):                          # an invocation may stop early and report what remains
        answers.append(_op("rebuild"))
        corrected += answers[-1].get("corrected") or 0
        if not answers[-1].get("remaining"):
            break
    assert corrected == len(corrupted) and answers[-1].get("remaining") == 0, \
        f'{{"op": "rebuild"}} must correct {len(corrupted)} items in all and end with remaining 0; answers: {answers}'

    def published():
        tap.poll()
        return len([e for e in tap.seen if e.get("detail-type") == "PriceChanged"]) - before >= len(corrupted)
    ag.wait_until(published, 60, f"{len(corrupted)} PriceChanged events for the corrected items")
    time.sleep(8)
    tap.poll()
    events = [e["detail"] for e in tap.seen if e.get("detail-type") == "PriceChanged"][before:]
    got = sorted((e["sku"], e["region"], e["old"], e["new"]) for e in events)
    assert got == sorted((sku, region, wrong, right) for (sku, region), (wrong, right) in corrupted.items()), \
        f"the rebuild must publish exactly one event per corrected item (old = the wrong amount, new = the right one) and none for anything else; got {len(got)} events, e.g. {got[:4]}"
    assert _differences() == [], "after the rebuild verify must report nothing"
    code, output = mfh.run_live(tree, "bin/feedctl", "cache", "verify")
    assert code == 0, f"feedctl cache verify must exit 0 when the cache is right; exit {code}:\n{output[-800:]}"


def test_rebuild_while_prices_change_leaves_the_cache_right():
    _differences()
    skus = [mfh.fresh_sku(f"MF08L{i:02d}") for i in range(30)]
    final = {sku: 2000 + 3 * i for i, sku in enumerate(skus)}

    def change(sku):
        results = [mfh.put_price(sku, "us", "15.00")[0]]
        time.sleep(0.5)
        results.append(mfh.put_price(sku, "us", f"{final[sku] / 100:.2f}", effective_at=int(time.time()) + 0)[0])
        return results
    with ThreadPoolExecutor(max_workers=6) as pool:
        futures = [pool.submit(change, sku) for sku in skus]
        rebuilds = [_op("rebuild") for _ in range(2)]
        statuses = [f.result() for f in futures]
    assert all(s == [200, 200] for s in statuses), f"PUTs during the rebuild: {statuses[:5]}"
    assert all(isinstance(r.get("corrected"), int) for r in rebuilds), f"rebuild answers: {rebuilds}"

    def served():
        wrong = [sku for sku in skus if (mfh.cache_item(sku, "us") or {}).get("amount") != final[sku]]
        return not wrong
    try:
        ag.wait_until(served, 90, "every SKU changed during the rebuild to be served at the price entered last", interval=4)
    except BaseException:  # noqa: BLE001
        wrong = {sku: ((mfh.cache_item(sku, "us") or {}).get("amount"), final[sku]) for sku in skus
                 if (mfh.cache_item(sku, "us") or {}).get("amount") != final[sku]}
        pytest.fail(f"after a rebuild that ran while prices changed, {len(wrong)} SKUs are not served at the price entered last "
                    f"(cached, entered): {dict(list(wrong.items())[:5])}")
    _settled()
