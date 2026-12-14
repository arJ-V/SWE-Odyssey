"""planectl drift (planectl/commands/drift.py): reading a plan, and one stack end to end with OpenTofu
replaced by a fake that returns tests/planectl/fixtures/plans/drift.json."""

from __future__ import annotations

import json
import subprocess

import pytest

from planectl_testkit import Args, load_fixture, resource, state_doc
from planectl import backend
from planectl import stacks as stacks_mod
from planectl.commands import common, drift


def args(*stack, **extra):
    base = {"stack": list(stack), "env": None, "json": False, "json_out": None}
    return Args(**(base | extra))


# --- reading a plan -------------------------------------------------------------------------------------

def rows():
    return {(r["address"], r["attribute"]): r for r in drift.compare(load_fixture("plans/drift.json"))}


def test_has_unknown():
    assert drift.has_unknown(True)
    assert drift.has_unknown({"a": [False, {"b": True}]})
    assert not drift.has_unknown({"a": [False, {}]})
    assert not drift.has_unknown(None)


def test_comparable_reads_json_documents():
    assert drift.comparable('{"b":1,"a":[2]}') == drift.comparable('{"a": [2], "b": 1}')
    assert drift.comparable("{not json") == "{not json"
    assert drift.comparable(30) == 30


def test_in_place_updates_are_compared_attribute_by_attribute():
    found = rows()
    visibility = found[("module.events.aws_sqs_queue.this", "visibility_timeout_seconds")]
    assert (visibility["live"], visibility["repository"]) == (30, 60)
    assert found[("module.events.aws_sqs_queue.this", "tags")]["repository"] == {"owner": "team-orders"}
    assert found[("module.orders.aws_dynamodb_table.this", "billing_mode")]["live"] == "PROVISIONED"


def test_what_the_plan_keeps_is_not_drift():
    found = rows()
    # an attribute the plan leaves as it runs (a module ignores it, or the code agrees) is not a row
    assert ("module.events.aws_sqs_queue.this", "message_retention_seconds") not in found
    # the same policy document with its keys in another order
    assert ("module.events.aws_sqs_queue.this", "policy") not in found
    # derived attributes and values known only after the apply
    assert ("module.events.aws_sqs_queue.this", "tags_all") not in found
    assert ("module.orders.aws_dynamodb_table.this", "stream_arn") not in found
    assert not any(address == "module.events.aws_sqs_queue.dlq" for address, _ in found)


def test_only_in_place_updates():
    found = rows()
    for address in ("module.rebuilt.aws_sqs_queue.this", "module.fresh.aws_sqs_queue.this",
                    "module.gone.aws_sqs_queue.this", "module.events.data.aws_region.current"):
        assert not any(a == address for a, _ in found), address
    assert len(found) == 5


def test_sensitive_values_are_not_shown():
    found = rows()
    value = found[("module.release.aws_ssm_parameter.this", "value")]
    assert value["live"] == value["repository"] == "(sensitive)"
    assert found[("module.release.aws_ssm_parameter.this", "description")]["live"] == "old"


def test_other_changes_are_counted():
    assert drift.other_changes(load_fixture("plans/drift.json")) == {"add": 1, "destroy": 1, "replace": 1}


# --- one stack, with OpenTofu faked ---------------------------------------------------------------------

class FakeRun:
    """Stands in for tofu.StackRun: records what it was given, returns the fixture plan."""
    made: list = []
    plan_code = 2

    def __init__(self, stack, work):
        self.stack, self.work = stack, work
        self.key = backend.state_key(stack)
        FakeRun.made.append(self)

    def init(self):
        return subprocess.CompletedProcess([], 0, "", "")

    def plan(self):
        return subprocess.CompletedProcess([], FakeRun.plan_code, "", "Error: Unsupported attribute\n  bad\n")

    def show_json(self):
        return load_fixture("plans/drift.json")


@pytest.fixture
def fake_tofu(monkeypatch):
    FakeRun.made, FakeRun.plan_code = [], 2
    monkeypatch.setattr(drift.tofu, "StackRun", FakeRun)
    monkeypatch.setattr(drift.tofu, "check_version", lambda: None)
    return FakeRun


ORDERS_STATE = state_doc(resource("aws_sqs_queue", "this", {"name": "tp-dev-orders-events"}, module="module.events"))


def test_check_stack_plans_the_stack_against_its_own_state(repo, tmp_path, states, fake_tofu):
    states.docs["dev/orders/terraform.tfstate"] = ORDERS_STATE
    stack = stacks_mod.find(repo, "dev/orders")
    result = drift.check_stack(repo, stack, tmp_path / "work")
    assert result.error == "" and result.skipped == ""
    assert result.state_key == "dev/orders/terraform.tfstate"
    assert len(result.rows) == 5 and result.other == {"add": 1, "destroy": 1, "replace": 1}
    run = fake_tofu.made[0]
    assert run.key == "dev/orders/terraform.tfstate" and run.stack.path == stack.path
    assert run.work != tmp_path / "work", "the plan goes to a scratch directory, not planectl plan's"
    assert not (tmp_path / "work" / "scratch" / "drift" / "dev-orders").exists(), "and it is removed afterwards"


def test_check_stack_skips_a_stack_with_no_state(repo, tmp_path, states, fake_tofu):
    result = drift.check_stack(repo, stacks_mod.find(repo, "dev/orders"), tmp_path)
    assert result.skipped.startswith("no state object at dev/orders/terraform.tfstate")
    assert fake_tofu.made == []


def test_check_stack_honours_a_refused_state_key(repo, tmp_path, states, fake_tofu, monkeypatch):
    def guard(stack):
        raise stacks_mod.StackError("H4-state-layout stacks/dev/orders/stack.yaml: refused")
    monkeypatch.setattr(backend, "state_key", guard)
    result = drift.check_stack(repo, stacks_mod.find(repo, "dev/orders"), tmp_path)
    assert result.error.startswith("refused: H4-state-layout")
    assert states.read == [] and fake_tofu.made == []


def test_check_stack_reports_a_failed_plan(repo, tmp_path, states, fake_tofu):
    states.docs["dev/orders/terraform.tfstate"] = ORDERS_STATE
    fake_tofu.plan_code = 1
    result = drift.check_stack(repo, stacks_mod.find(repo, "dev/orders"), tmp_path)
    assert result.error == "tofu plan failed: Unsupported attribute: bad"


def test_run(repo, states, fake_tofu, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(backend, "work_dir", lambda _repo: tmp_path / "work")
    states.docs["dev/orders/terraform.tfstate"] = ORDERS_STATE
    assert drift.run(args("dev/orders", "dev/platform"), repo) == 2
    out = capsys.readouterr()
    lines = out.out.splitlines()
    assert lines[0].startswith("dev/platform: nothing to check: no state object")          # apply order
    assert lines[1] == ("dev/orders: 5 attribute(s) differ; the plan also has 1 to add, 1 to destroy, 1 to replace "
                        "(planectl plan dev/orders)")
    assert ("  DRIFT dev/orders module.events.aws_sqs_queue.this visibility_timeout_seconds: live 30; repository 60"
            in lines)
    assert '  DRIFT dev/orders module.events.aws_sqs_queue.this tags: live {"owner":"team-orders-old"}; ' \
           'repository {"owner":"team-orders"}' in lines
    assert "drift: 2 stack(s): 1 with drift (5 attribute(s)), 0 without, 1 not applied yet, 0 not checked" in out.err


def test_run_json(repo, states, fake_tofu, monkeypatch, tmp_path, outside, capsys):
    monkeypatch.setattr(backend, "work_dir", lambda _repo: tmp_path / "work")
    states.docs["dev/orders/terraform.tfstate"] = ORDERS_STATE
    target = outside / "drift.json"
    drift.run(args("dev/orders", json=True, json_out=str(target)), repo)
    printed = json.loads(capsys.readouterr().out)
    assert printed == json.loads(target.read_text())
    assert printed["stacks"][0]["state_key"] == "dev/orders/terraform.tfstate"


def test_run_exit_codes(repo, states, fake_tofu, monkeypatch, tmp_path, capsys):
    monkeypatch.setattr(backend, "work_dir", lambda _repo: tmp_path / "work")
    assert drift.run(args("dev/platform"), repo) == 0
    states.docs["dev/orders/terraform.tfstate"] = ORDERS_STATE
    fake_tofu.plan_code = 1
    assert drift.run(args("dev/orders"), repo) == 1
    assert "dev/orders: not checked: tofu plan failed" in capsys.readouterr().out


def test_run_refuses_a_report_in_the_repository(repo):
    with pytest.raises(common.CommandError, match="inside the repository"):
        drift.run(args("dev/orders", json_out=str(repo / "drift.json")), repo)
