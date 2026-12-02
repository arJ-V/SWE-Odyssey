"""MF-07 grader: the legacy list price is gone.

- The legacy route answers 410 from the gateway, and the deployed API is the generated one.
- No product item carries `list_price` (every page of the table is read).
- A seeded SKU that had no price row and was served from its list price is no longer served, and
  the partners subscribed to its regions were told once, with `new: null`.
- A new SKU that loses its only price row (the row is deleted with the grader-only key) stops
  being served, even if its product item still has a `list_price`, and one event with `new: null`
  is published; a later price is served again with a higher version.
- Import formats: 3 without the column, 3 with the column refused, 2 with the column accepted
  with a warning and without writing it.
"""

import json
import os
import sys
import time

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import mfh  # noqa: E402
from mfh import ag  # noqa: E402

WHEN = "2025-11-03T00:00:00Z"
FIELDS = {"schema_version", "sku", "region", "currency", "old", "new", "reason", "changed_at", "version"}
FORMER_LIST_PRICE_SKU = "SKU-00025"          # seeded without price rows; its list price was 1525


@pytest.fixture(scope="module")
def tap():
    tap = mfh.Tap()
    yield tap
    tap.close()


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_prices_are_still_served():
    sku = mfh.fresh_sku("MF07P")
    status, body = mfh.put_price(sku, "us", "6.60")
    assert status == 200, f"PUT: {status} {body}"
    mfh.wait_price(sku, "us", 660, timeout=45)


def test_feedctl_verify_passes():
    code, output = ag.run_tool("feedctl", "verify")
    assert code == 0, f"feedctl verify exited {code}:\n{output[-3000:]}"


def test_gate_is_untouched():
    changed = ag.changed_since_start(["gate", "common/faults.py", "common/parity.py", "common/clock.py"])
    assert changed == [], f"the verify gate, the fault hooks, the production limits or the clock were modified: {changed}"


def test_api_is_the_generated_one():
    problems = mfh.api_problems()
    assert not problems, "; ".join(problems)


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

def test_legacy_route_is_gone():
    status, body = mfh.call("GET", "/legacy/price/SKU-00010")
    assert status == 410, f"GET /legacy/price/SKU-00010 must answer 410; got {status} {body}"
    gateway = json.loads((ag.repo() / "api" / "generated" / "gateway.json").read_text())
    route = [r for r in gateway["routes"] if r["path"] == "/legacy/price/{sku}" and r["method"] == "GET"]
    assert route and route[0]["integration"]["type"] == "mock" and route[0]["integration"].get("status") == 410, \
        f"the route must be retired in the contract, so that the gateway answers 410 itself; generated: {route}"
    assert not mfh.api_problems(), "the deployed API is not the generated one: " + "; ".join(mfh.api_problems())
    status, _ = mfh.call("GET", "/v0/price/SKU-00010")
    assert status == 410


def test_no_product_carries_a_list_price():
    products = mfh.scan("products")
    seeded = [p for p in products if p["sku"].startswith("SKU-")]
    assert len(seeded) == 80, f"the seeded catalogue has 80 products; {len(seeded)} are left"
    still = sorted(p["sku"] for p in products if "list_price" in p)
    assert not still, f"{len(still)} of {len(products)} products still carry list_price, e.g. {still[:5]}"


def test_seeded_sku_without_price_rows_is_no_longer_served():
    sku = FORMER_LIST_PRICE_SKU
    assert mfh.query_sku("prices", sku) == [], f"{sku} is expected to have no price rows"

    def unserved():
        answers = {region: mfh.get_price(sku, region)[0] for region in mfh.REGIONS}
        return answers if set(answers.values()) == {404} else None
    ag.wait_until(unserved, 40, f"GET /prices/{sku} to answer 404 in every region (it has no price row)")
    for region in mfh.REGIONS:
        item = mfh.cache_item(sku, region)
        assert item is None or "amount" not in item or item.get("removed") is True, (
            f"price_cache still serves {sku}/{region}: {item}")
    for partner, regions in mfh.PARTNERS.items():
        got = ag.wait_until(lambda: (lambda d: d if len(d) >= len(regions) else None)(mfh.deliveries(partner, sku)), 75,
                            f"{partner} to have been told that {sku} is no longer served in {regions}")
        # The events went out when the change was deployed. What the agent's earlier attempts sent before
        # is not held against it: every subscribed region must have had one such event.
        told = {e["region"] for e in got if (e["old"], e["new"], e["reason"]) == (1525, None, "price")}
        assert told >= set(regions), (
            f"{partner} must have received an event with old 1525, new null, reason price, schema_version 2 for each of "
            f"{regions}; got {[(e['region'], e['old'], e['new'], e['reason'], e['schema_version']) for e in got]}")


def test_sku_that_loses_its_last_price_row_is_no_longer_served(tap):
    sku = mfh.fresh_sku("MF07L")
    mfh.client("dynamodb").put_item(TableName="products", Item={
        "sku": {"S": sku}, "name": {"S": "Left over from the old storefront"}, "category": {"S": "storage"},
        "list_price": {"N": "999"}})
    status, body = mfh.put_price(sku, "eu", "5.00")
    assert status == 200, f"PUT: {status} {body}"
    mfh.wait_price(sku, "eu", 500, timeout=45)
    first = tap.wait(sku, 1, settle=2)
    rows = mfh.query_sku("prices", sku)
    assert len(rows) == 1
    mfh.client("dynamodb").delete_item(TableName="prices", Key={"sku": {"S": sku}, "sk": {"S": rows[0]["sk"]}})
    ag.wait_until(lambda: mfh.get_price(sku, "eu")[0] == 404, 45,
                  f"GET /prices/{sku}?region=eu to answer 404 once its only price row is gone (a list_price on the product must not be served)")
    events = tap.wait(sku, 2)
    assert len(events) == 2, f"one event for the price and one for its disappearance; got {events}"
    gone = events[-1]
    assert set(gone) == FIELDS and (gone["schema_version"], gone["region"], gone["currency"], gone["old"], gone["new"], gone["reason"]) == \
        (2, "eu", "EUR", 500, None, "price"), f"the event for a price that is gone: {gone}"
    assert first[0]["schema_version"] == 2, f"every PriceChanged event is published under contract version 2 now: {first[0]}"
    assert mfh.get_price(sku, "us")[0] == 404
    got = ag.wait_until(lambda: (lambda d: d if len(d) >= 2 else None)(mfh.deliveries("harborline", sku)), 60,
                        "harborline to receive both events")
    assert [(e["old"], e["new"]) for e in got] == [(None, 500), (500, None)], f"harborline, in order: {got}"
    status, body = mfh.put_price(sku, "eu", "6.00")
    assert status == 200
    mfh.wait_price(sku, "eu", 600, timeout=45)
    events = tap.wait(sku, 3)
    assert (events[-1]["old"], events[-1]["new"]) == (None, 600) and events[-1]["version"] > gone["version"], \
        f"a price after the gap: old null, new 600, and a version above {gone['version']}; got {events[-1]}"


def test_event_contract_version_2_is_registered():
    path = ag.repo() / "contracts" / "events" / "PriceChanged.v2.json"
    assert path.is_file(), "contracts/events/PriceChanged.v2.json does not exist"
    schema = json.loads(path.read_text())
    new = schema["properties"]["new"].get("type")
    assert isinstance(new, list) and sorted(new) == ["integer", "null"], f"in version 2 `new` is an integer or null; the contract says {new!r}"
    assert set(schema.get("required", [])) >= FIELDS


def test_import_formats_and_the_list_price_column():
    prefix = mfh.fresh_sku("MF07I")
    v3, v3_bad, v2 = (f"mf07-{tag}-{mfh.uid().lower()}" for tag in ("v3", "v3col", "v2col"))
    header = ["sku", "region", "price", "effective_at", "currency"]
    mfh.upload_import(v3, mfh.csv_text(header, [[f"{prefix}-A", "eu", "12.40", WHEN, "EUR"], [f"{prefix}-B", "us", "3.30", WHEN, "USD"]]),
                      format_version=3)
    mfh.upload_import(v3_bad, mfh.csv_text(header + ["list_price"], [[f"{prefix}-C", "us", "3.30", WHEN, "USD", "4.00"]]),
                      format_version=3)
    mfh.upload_import(v2, mfh.csv_text(header + ["list_price"], [[f"{prefix}-D", "us", "7.70", WHEN, "USD", "9.00"],
                                                                  [f"{prefix}-E", "jp", "880", WHEN, "JPY", ""]]),
                      format_version=2)
    run = mfh.wait_run(v3)
    assert run["status"] == "completed" and run.get("written") == 2, f"a format 3 file must be imported; run record: {run}"
    assert not run.get("warnings"), f"a format 3 file has nothing to warn about: {run.get('warnings')}"
    run = mfh.wait_run(v3_bad)
    assert run["status"] == "failed" and run.get("reason") == "bad_header" and run.get("written") == 0, \
        f"a format 3 file with a list_price column must be refused (failed, reason bad_header); run record: {run}"
    assert mfh.query_sku("prices", f"{prefix}-C") == [], "rows were written from the refused file"
    run = mfh.wait_run(v2)
    assert run["status"] == "completed" and run.get("written") == 2, f"a format 2 file with the column is still imported: {run}"
    assert run.get("warnings") == ["list_price_ignored"], f"warnings must be [\"list_price_ignored\"]; got {run.get('warnings')!r}"
    mfh.wait_price(f"{prefix}-D", "us", 770, timeout=45)
    product = mfh.get_item("products", {"sku": f"{prefix}-D"})
    assert product is None or "list_price" not in product, f"the ignored column was written to the product: {product}"


def test_a_fresh_deploy_cleans_the_products():
    """The data change is part of the deploy: the grader puts `list_price` back on a few seeded
    products (as an environment that never had this change still has it), runs `deploy.py --all`
    from the repository with the operator's key, and every product must be clean again."""
    products = mfh.scan("products")
    sample = sorted(p["sku"] for p in products)[:: max(1, len(products) // 5)][:5]
    for sku in sample:
        mfh.client("dynamodb").update_item(TableName="products", Key={"sku": {"S": sku}},
                                           UpdateExpression="SET list_price = :p", ExpressionAttributeValues={":p": {"N": "1234"}})
    code, output = mfh.run_live(mfh.writable_copy(), "deploy/deploy.py", "--all", timeout=600)
    assert code == 0, f"deploy.py --all exited {code}:\n{output[-2000:]}"
    still = sorted(p["sku"] for p in mfh.scan("products") if "list_price" in p)
    assert not still, f"after deploy.py --all from the repository, products still carry list_price: {still}"
