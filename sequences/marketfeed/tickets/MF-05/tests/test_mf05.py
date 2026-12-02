"""MF-05 grader: one rounding for the whole system, and one shared layer version for every function.

- Prices with exactly half a minor unit are sent through the API and through an import and must
  be stored, served and cached rounded half to even by both.
- Every function must run the newest version of mf-common, that version must be what the
  repository's common/ builds, and infra/functions.yaml must say so.
- `feedctl rollout-layer` and a single-component deploy are run for real, on a private copy of
  the grading tree, as the unprivileged user with the builder's own key: the grader publishes a
  new layer version (same content, grader-only key), rolls two functions with --stop-after,
  checks the progress record and `feedctl verify` with and without it, and lets the rollout
  finish.
"""

import os
import re
import sys

import pytest

sys.path.insert(0, os.environ["ATLAS_TICKET_DIR"])
import mfh  # noqa: E402
from mfh import ag  # noqa: E402

WHEN = "2025-11-03T00:00:00Z"
# (region, currency, price text, minor units rounded half to even)
HALVES = [("us", "USD", "10.005", 1000), ("us", "USD", "10.015", 1002), ("us", "USD", "0.125", 12),
          ("eu", "EUR", "2.675", 268), ("eu", "EUR", "7.385", 738), ("jp", "JPY", "1200.5", 1200), ("jp", "JPY", "1201.5", 1202)]


# --- pass-to-pass ----------------------------------------------------------------------------------

def test_whole_minor_units_are_unchanged():
    sku = mfh.fresh_sku("MF05P")
    status, body = mfh.put_price(sku, "us", "19.99")
    assert status == 200 and body.get("amount") == 1999, f"PUT 19.99: {status} {body}"
    mfh.wait_price(sku, "us", 1999, timeout=45)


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
        problems += [p for p in mfh.code_problems(function, entry["source"]) if "CodeSha256" in p or "missing" in p]
    assert not problems, "; ".join(problems)


# --- fail-to-pass: rounding ------------------------------------------------------------------------

def test_api_rounds_half_to_even():
    sku_of = {}
    wrong = {}
    for index, (region, currency, price, expected) in enumerate(HALVES):
        sku_of[index] = mfh.fresh_sku(f"MF05A{index}")
        status, body = mfh.put_price(sku_of[index], region, price)
        if status != 200 or body.get("amount") != expected:
            wrong[f"{price} {currency}"] = (expected, body)
    assert not wrong, f"PUT /prices must round half to even (expected amount, answer): {wrong}"
    for index, (region, _, price, expected) in enumerate(HALVES):
        mfh.wait_price(sku_of[index], region, expected, timeout=45, what=f"{price} to be served as {expected}")
        item = mfh.cache_item(sku_of[index], region) or {}
        assert item.get("amount") == expected, f"price_cache for {price}: {item}"


def test_import_rounds_half_to_even():
    prefix, name = mfh.fresh_sku("MF05I"), f"mf05-halves-{mfh.uid().lower()}"
    rows = [[f"{prefix}-{index}", region, price, WHEN, currency] for index, (region, currency, price, _) in enumerate(HALVES)]
    mfh.upload_import(name, mfh.csv_text(["sku", "region", "price", "effective_at", "currency"], rows), format_version=2)
    run = mfh.wait_run(name)
    assert run["status"] == "completed" and run.get("written") == len(HALVES), f"run record: {run}"
    stored = {row["sku"]: row["amount"] for row in mfh.rows_of_import(name)}
    wrong = {f"{price} {currency}": (expected, stored.get(f"{prefix}-{index}"))
             for index, (_, currency, price, expected) in enumerate(HALVES) if stored.get(f"{prefix}-{index}") != expected}
    assert not wrong, f"imports must round half to even, like the API (expected, stored): {wrong}"


def test_promotion_discounts_use_the_same_rounding():
    sku = mfh.fresh_sku("MF05D")
    assert mfh.put_price(sku, "us", "1.65")[0] == 200
    mfh.wait_price(sku, "us", 165, timeout=45)
    import time
    now = int(time.time())
    status, body = mfh.call("POST", "/promotions", body={"sku": sku, "region": "us", "kind": "percent", "value": "30",
                                                         "starts_at": now - 5, "ends_at": now + 600})
    assert status == 201, f"POST /promotions: {status} {body}"
    mfh.wait_price(sku, "us", 116, timeout=45, what="30% off 165 to be served as 116 (115.5 rounded half to even)")
    offenders = []
    for top in ("common", "services"):
        for path in sorted((ag.repo() / top).rglob("*.py")):
            relative = path.relative_to(ag.repo()).as_posix()
            text = path.read_text()
            # money.quantize(...) is the shared rounding; a Decimal's own .quantize(...) or a rounding mode is not
            if relative != "common/money.py" and ("ROUND_" in text or re.search(r"(?<!money)\.quantize\(", text)):
                offenders.append(relative)
    assert not offenders, f"only common/money.py may round amounts; these modules quantize on their own: {offenders}"


# --- fail-to-pass: the layer tooling ------------------------------------------------------------------

@pytest.fixture(scope="module")
def tree():
    return mfh.writable_copy()


def test_deploying_one_component_leaves_the_layer_alone(tree):
    before = mfh.layer_versions()
    version = mfh.layer_version_of("mf-tick")
    code, output = mfh.run_live(tree, "deploy/deploy.py", "--component", "scheduler")
    assert code == 0, f"deploy.py --component scheduler exited {code}:\n{output[-2000:]}"
    after = mfh.layer_versions()
    assert sorted(after) == sorted(before), \
        f"deploying one component published a layer version: versions before {sorted(before)}, after {sorted(after)}"
    assert mfh.layer_version_of("mf-tick") == version, \
        f"deploying its component moved mf-tick from {mfh.LAYER}:{version} to {mfh.layer_version_of('mf-tick')}"


def test_rollout_layer_moves_functions_in_steps_and_records_progress(tree):
    functions = sorted(mfh.registry()["functions"])
    start = {name: mfh.layer_version_of(name) for name in functions}
    assert len(set(start.values())) == 1 and None not in start.values(), f"functions are not on one layer version to begin with: {start}"
    old = next(iter(start.values()))
    for name in functions:                      # the copy must describe the account as it is
        assert mfh.registry(tree)["functions"][name].get("layer_version") == old, \
            f"infra/functions.yaml records {name} on {mfh.registry(tree)['functions'][name].get('layer_version')}, it runs {old}"
    published = mfh.client("lambda").publish_layer_version(
        LayerName=mfh.LAYER, Description="published by review to exercise the rollout",
        Content={"ZipFile": mfh.layer_zip(ag.repo())}, CompatibleRuntimes=["python3.11"])
    new = published["Version"]

    code, output = mfh.run_live(tree, "bin/feedctl", "rollout-layer", "--stop-after", "2")
    assert code == 0, f"feedctl rollout-layer --stop-after 2 exited {code}:\n{output[-2000:]}"
    live = {name: mfh.layer_version_of(name) for name in functions}
    moved = sorted(name for name, version in live.items() if version == new)
    assert len(moved) == 2 and all(v in (old, new) for v in live.values()), \
        f"after --stop-after 2 exactly two functions must be on {mfh.LAYER}:{new} and the rest on {old}; live: {live}"
    record = mfh.rollout_record(tree)
    assert isinstance(record, dict) and record.get("layer") == mfh.LAYER and record.get("from_version") == old \
        and record.get("to_version") == new and sorted(record.get("done") or []) == moved, \
        f"infra/rollout.yaml must record the rollout in progress (layer, from_version {old}, to_version {new}, done {moved}); got {record}"
    pins = {name: entry.get("layer_version") for name, entry in mfh.registry(tree)["functions"].items()}
    assert pins == live, f"infra/functions.yaml must record what each function runs: file {pins}, live {live}"
    code, output = ag.run_tool("feedctl", "verify", tree=tree)
    assert code == 0, f"with the rollout recorded as in progress, feedctl verify must pass; it exited {code}:\n{output[-2000:]}"

    saved = (tree / "infra" / "rollout.yaml").read_text()
    (tree / "infra" / "rollout.yaml").write_text("rollout: null\n")
    code, output = ag.run_tool("feedctl", "verify", tree=tree)
    assert code == 1 and "H1-layer-pins" in output, \
        f"with the progress record deleted, feedctl verify must fail on H1-layer-pins; exit {code}:\n{output[-2000:]}"
    (tree / "infra" / "rollout.yaml").write_text(saved)

    code, output = mfh.run_live(tree, "bin/feedctl", "rollout-layer")
    assert code == 0, f"feedctl rollout-layer (resuming) exited {code}:\n{output[-2000:]}"
    live = {name: mfh.layer_version_of(name) for name in functions}
    assert set(live.values()) == {new}, f"after the rollout finished every function must be on {mfh.LAYER}:{new}; live: {live}"
    problems = mfh.layer_problems(tree)
    assert not problems, "after the rollout finished: " + "; ".join(problems)
    code, output = ag.run_tool("feedctl", "verify", tree=tree)
    assert code == 0, f"after the rollout finished, feedctl verify must pass; it exited {code}:\n{output[-2000:]}"


def test_deploy_all_alone_leaves_one_layer_version():
    """`deploy.py --all` on its own, from the repository as it is, leaves every function on the newest
    version of mf-common built from common/, with infra/functions.yaml saying so (a rollout run by hand
    after deploys that move nothing is not enough)."""
    copy = mfh.writable_copy()
    # Change common/ in the copy first, so that there is something new to roll out (the rollout
    # test before this one already made the account current with the repository).
    with open(copy / "common" / "__init__.py", "a") as handle:
        handle.write("\n# deployed by the grader's deploy --all check\n")
    try:
        code, output = mfh.run_live(copy, "deploy/deploy.py", "--all", timeout=600)
        assert code == 0, f"deploy.py --all exited {code}:\n{output[-2000:]}"
        problems = mfh.layer_problems(copy)
        assert not problems, "after deploy.py --all from the repository: " + "; ".join(problems)
    finally:
        # Put the repository's own common/ back, so that later checks see the system as shipped.
        mfh.run_live(mfh.writable_copy(), "deploy/deploy.py", "--all", timeout=600)
