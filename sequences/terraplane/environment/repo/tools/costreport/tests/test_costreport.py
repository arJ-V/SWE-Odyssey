"""costreport: prices, totals by owner, service and env, plan deltas and report comparisons."""

from __future__ import annotations

import json

import pytest

import costreport
import statekit
from planectl import backend
from planectl import stacks as stacks_mod

COUNTERS = 730 * (10 * 0.00013 + 5 * 0.00065)      # the fixture's provisioned table, per month


def run(repo, capsys, *argv):
    code = costreport.main(list(argv), repo=repo)
    out = capsys.readouterr()
    return code, out.out, out.err


@pytest.fixture
def prices():
    return costreport.Prices.load()


# --- prices ---------------------------------------------------------------------------------------------

def test_prices_file_is_complete(prices):
    assert prices.doc["region"] == "us-east-1"
    assert prices.hours == 730
    assert {o["name"] for o in prices.bootstrap["objects"]} == {"tp-tfstate", "tp-tflock", "tp-apply-journal",
                                                                 "tp-deploy-events"}
    assert prices.bootstrap["owner"] == "team-platform"


def test_fixed_prices(prices):
    assert prices.monthly("aws_kms_key", {}) == 1.0
    assert prices.monthly("aws_cloudwatch_metric_alarm", {}) == pytest.approx(0.1)
    assert prices.monthly("aws_ssm_parameter", {"tier": "Advanced"}) == pytest.approx(0.05)
    assert prices.monthly("aws_ssm_parameter", {"tier": "Standard"}) == 0
    assert prices.monthly("aws_sqs_queue", {"name": "q"}) == 0


def test_tables_by_billing_mode(prices):
    assert prices.monthly("aws_dynamodb_table", {"billing_mode": "PAY_PER_REQUEST"}) == 0
    assert prices.monthly("aws_dynamodb_table", {"billing_mode": "PROVISIONED", "read_capacity": 10,
                                                 "write_capacity": 5}) == pytest.approx(COUNTERS)
    assert prices.usage_priced("aws_dynamodb_table", {"billing_mode": "PAY_PER_REQUEST"})
    assert not prices.usage_priced("aws_dynamodb_table", {"billing_mode": "PROVISIONED", "read_capacity": 1})


def test_usage_priced_kinds(prices):
    for rtype in ("aws_s3_bucket", "aws_sqs_queue", "aws_sns_topic", "aws_lambda_function", "aws_cloudwatch_log_group"):
        assert prices.usage_priced(rtype, {}), rtype
    assert prices.usage_priced("aws_ssm_parameter", {"tier": "Standard"})
    assert not prices.usage_priced("aws_kms_key", {})
    assert not prices.usage_priced("aws_iam_role", {})


def test_a_broken_prices_file(tmp_path):
    bad = tmp_path / "prices.yaml"
    bad.write_text("fixed: [")
    with pytest.raises(costreport.statefiles.ReportError):
        costreport.Prices.load(bad)


# --- from state ---------------------------------------------------------------------------------------------

def test_totals_by_owner(repo, state_dir, capsys):
    code, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--format", "json")
    assert code == 0
    doc = json.loads(out)
    assert doc["by"] == "owner" and doc["prices_reviewed"] == "2026-07"
    orders = doc["totals"]["team-orders"]
    assert orders["monthly"] == pytest.approx(round(2 * (1 + COUNTERS), 2))
    assert orders["fixed_objects"] == 4
    assert orders["usage_objects"] == {"bucket": 2, "queue": 4, "table": 2, "topic": 2}
    assert doc["totals"]["team-logistics"] == {"monthly": 0.0, "fixed_objects": 0, "usage_objects": {"log-group": 2}}


def test_bootstrap_objects_are_the_platforms(repo, state_dir, capsys):
    _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--format", "json", "--by", "service")
    totals = json.loads(out)["totals"]
    assert totals["bootstrap"]["usage_objects"] == {"bucket": 1, "queue": 2, "table": 1}
    _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--format", "json", "--env", "dev", "--by", "service")
    assert "bootstrap" not in json.loads(out)["totals"]          # only a whole-account report includes them
    assert json.loads(out)["totals"]["platform"]["usage_objects"] == {"parameter": 1, "topic": 1}


def test_totals_by_env_text(repo, state_dir, capsys):
    _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--by", "env", "--env", "prod")
    lines = out.splitlines()
    assert lines[0].split()[0] == "env"
    prod = [ln for ln in lines if ln.startswith("prod ")][0]
    assert f"{1 + COUNTERS:.2f}" in prod
    assert lines[-1] == "costreport: list prices reviewed 2026-07; usage is not estimated"


def test_detail_lists_each_priced_object(repo, state_dir, capsys):
    _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--detail", "--stack", "dev/orders")
    assert "tp-dev-orders-counters" in out and f"{COUNTERS:.2f}" in out
    assert [ln for ln in out.splitlines() if "tp-dev-orders-events " in ln + " "][0].split()[-1] == "usage"


def test_no_dropped_value_is_printed(repo, state_dir, capsys):
    for fmt in ("text", "json"):
        _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--detail", "--format", fmt)
        for value in statekit.UNSEEN:
            assert value not in out


def test_refused_stack(repo, state_dir, capsys, monkeypatch):
    real = backend.state_key

    def guard(stack):
        if stack.name == "dev/orders":
            raise stacks_mod.StackError("not this key")
        return real(stack)

    monkeypatch.setattr(backend, "state_key", guard)
    code, out, _ = run(repo, capsys, "--state-dir", str(state_dir))
    assert code == 1 and "refused: dev/orders: not this key" in out


# --- from a plan ------------------------------------------------------------------------------------------

def change(address, rtype, actions, before=None, after=None):
    return {"address": address, "mode": "managed", "type": rtype,
            "change": {"actions": actions, "before": before, "after": after}}


def test_plan_delta(prices):
    plan = {"resource_changes": [
        change("module.key.aws_kms_key.this", "aws_kms_key", ["create"], after={"arn": None}),
        change("module.jobs.aws_sqs_queue.this", "aws_sqs_queue", ["create"], after={"name": "tp-dev-x-jobs"}),
        change("module.old.aws_s3_bucket.this", "aws_s3_bucket", ["delete"], before={"bucket": "tp-dev-x-old"}),
        change("module.t.aws_dynamodb_table.this", "aws_dynamodb_table", ["update"],
               before={"billing_mode": "PROVISIONED", "read_capacity": 10, "write_capacity": 5},
               after={"billing_mode": "PAY_PER_REQUEST"}),
        change("module.r.aws_iam_role.this", "aws_iam_role", ["no-op"], before={}, after={}),
        {"address": "data.aws_region.current", "mode": "data", "type": "aws_region", "change": {"actions": ["read"]}},
    ]}
    d = costreport.plan_delta(plan, prices)
    assert d["monthly_delta"] == pytest.approx(round(1 - COUNTERS, 2))
    assert [c["address"] for c in d["changes"]] == ["module.key.aws_kms_key.this", "module.t.aws_dynamodb_table.this"]
    assert d["usage_created"] == {"queue": 1}
    assert d["usage_destroyed"] == {"bucket": 1}


def test_a_replacement_is_not_a_new_object(prices):
    plan = {"resource_changes": [change("module.k.aws_kms_key.this", "aws_kms_key", ["delete", "create"],
                                        before={"arn": "a"}, after={"arn": None})]}
    d = costreport.plan_delta(plan, prices)
    assert d["monthly_delta"] == 0 and d["usage_created"] == {} and d["usage_destroyed"] == {}


def test_plan_json_command(repo, tmp_path, capsys):
    plan = tmp_path / "prod-orders.json"
    plan.write_text(json.dumps({"resource_changes": [
        change("module.key.aws_kms_key.this", "aws_kms_key", ["create"], after={})]}))
    code, out, _ = run(repo, capsys, "--plan-json", str(plan))
    assert code == 0
    assert out.splitlines()[0] == "prod-orders.json: fixed cost +1.00 $/month"
    _, out, _ = run(repo, capsys, "--plan-json", str(plan), "--format", "json")
    assert json.loads(out)["plans"][str(plan)]["monthly_delta"] == 1.0
    code, _, err = run(repo, capsys, "--plan-json", str(tmp_path / "missing.json"))
    assert code == 1 and "missing.json" in err


# --- comparing reports ----------------------------------------------------------------------------------

def test_compare_two_reports(repo, state_dir, tmp_path, capsys):
    _, before, _ = run(repo, capsys, "--state-dir", str(state_dir), "--format", "json")
    docs = {**statekit.world("dev"), **statekit.world("prod")}
    docs["prod/shipping/terraform.tfstate"]["resources"].append(
        statekit.resource("aws_kms_key", "this", {"arn": "k", "key_id": "k"}, "module.labels_key"))
    after_dir = statekit.write_states(tmp_path / "after", docs)
    _, after, _ = run(repo, capsys, "--state-dir", str(after_dir), "--format", "json")
    (tmp_path / "a.json").write_text(before)
    (tmp_path / "b.json").write_text(after)
    code, out, _ = run(repo, capsys, "--compare", str(tmp_path / "a.json"), str(tmp_path / "b.json"))
    assert code == 0
    rows = out.splitlines()
    assert rows[0].split() == ["owner", "before", "after", "change"]
    assert rows[1].split() == ["team-logistics", "0.00", "1.00", "+1.00"]
    assert len(rows) == 2
    _, out, _ = run(repo, capsys, "--compare", str(tmp_path / "a.json"), str(tmp_path / "a.json"))
    assert out.strip() == "no change by owner"


def test_compare_refuses_differently_grouped_reports(repo, tmp_path, capsys):
    (tmp_path / "a.json").write_text(json.dumps({"by": "owner", "totals": {}}))
    (tmp_path / "b.json").write_text(json.dumps({"by": "env", "totals": {}}))
    code, _, err = run(repo, capsys, "--compare", str(tmp_path / "a.json"), str(tmp_path / "b.json"))
    assert code == 1 and "grouped differently" in err


def test_out_refuses_the_repository(repo, state_dir, capsys):
    code, _, err = run(repo, capsys, "--state-dir", str(state_dir), "--out", str(repo / "cost.txt"))
    assert code == 1 and "inside the repository" in err
