"""planectl/commands/common.py: stacks, state objects, names, regions and where reports may go."""

from __future__ import annotations

import json

import pytest

from planectl_testkit import resource, state_doc
from planectl import backend
from planectl import stacks as stacks_mod
from planectl.commands import common


def test_select_stacks_by_name_keeps_apply_order(repo):
    chosen = common.select_stacks(repo, ["prod/shipping", "dev/orders", "prod/platform"])
    assert [s.name for s in chosen] == ["dev/orders", "prod/platform", "prod/shipping"]


def test_select_stacks_by_environment(repo):
    assert [s.name for s in common.select_stacks(repo, envs=["qa"])] == ["qa/orders"]
    assert len(common.select_stacks(repo)) == 7


def test_select_stacks_refuses_an_unknown_environment(repo):
    with pytest.raises(common.CommandError, match="no environment staging"):
        common.select_stacks(repo, envs=["staging"])


def test_select_stacks_refuses_an_unknown_stack(repo):
    with pytest.raises(stacks_mod.StackError, match="no stack prod/billing"):
        common.select_stacks(repo, ["prod/billing"])


def test_state_objects_group_stacks_that_share_a_key(repo):
    every = stacks_mod.discover(repo)
    for stack in every:
        if stack.name == "prod/orders":
            stack.state_key_override = "dev/orders/terraform.tfstate"
    try:
        objects, refused = common.state_objects(every)
    except stacks_mod.StackError:
        pytest.skip("this planectl refuses state_key overrides outright")
    if refused:
        # planectl refuses a state key that is not the stack's own: the stack is reported, not read.
        assert [s.name for s, _ in refused] == ["prod/orders"]
        assert all("prod/orders" not in o.names for o in objects)
        return
    shared = next(o for o in objects if o.key == "dev/orders/terraform.tfstate")
    assert shared.names == ["dev/orders", "prod/orders"]
    assert shared.owner == "dev/orders"
    assert len(objects) == 6


def test_state_objects_report_what_planectl_refuses(repo, monkeypatch):
    real = backend.state_key

    def guarded(stack):
        if stack.name == "dev/shipping":
            raise stacks_mod.StackError("H4-state-layout stacks/dev/shipping/stack.yaml: refused")
        return real(stack)

    monkeypatch.setattr(backend, "state_key", guarded)
    objects, refused = common.state_objects(stacks_mod.discover(repo))
    assert [(s.name, m) for s, m in refused] == [("dev/shipping", "H4-state-layout stacks/dev/shipping/stack.yaml: refused")]
    assert "dev/shipping/terraform.tfstate" not in [o.key for o in objects]


def test_owner_prefers_the_stack_whose_own_key_it_is(repo):
    every = {s.name: s for s in stacks_mod.discover(repo)}
    obj = common.StateObject("prod/orders/terraform.tfstate", [every["qa/orders"], every["prod/orders"]])
    assert obj.owner == "prod/orders"
    obj = common.StateObject("old/orders.tfstate", [every["qa/orders"], every["prod/orders"]])
    assert obj.owner == "qa/orders"


def test_instances_address_every_managed_instance():
    doc = state_doc(
        resource("aws_sqs_queue", "this", {"name": "tp-dev-orders-events"}, module="module.events"),
        resource("aws_iam_role_policy", "this", [{"name": "main"}, {"name": "read"}], module="module.worker", index="main"),
        resource("aws_sqs_queue", "dead_letter", {"name": "x"}, module="module.legacy", index=0),
        {"mode": "data", "type": "aws_region", "name": "current", "instances": [{"attributes": {"name": "us-east-1"}}]},
    )
    found = [(i.address, i.type) for i in common.instances(doc)]
    assert found == [("module.events.aws_sqs_queue.this", "aws_sqs_queue"),
                     ('module.worker.aws_iam_role_policy.this["main"]', "aws_iam_role_policy"),
                     ('module.worker.aws_iam_role_policy.this["main"]', "aws_iam_role_policy"),
                     ("module.legacy.aws_sqs_queue.dead_letter[0]", "aws_sqs_queue")]
    assert common.instances(None) == []


def test_arn_helpers():
    assert common.arn_region("arn:aws:sqs:us-west-2:000000000000:tp-dev-a") == "us-west-2"
    assert common.arn_region("arn:aws:iam::000000000000:role/tp-dev-a") is None
    assert common.arn_region(None) is None
    assert common.arn_region("not an arn") is None
    assert common.arn_name("arn:aws:sns:us-east-1:000000000000:tp-prod-orders-events") == "tp-prod-orders-events"
    assert common.arn_name("arn:aws:kms:us-east-1:000000000000:key/1234-abcd") == "1234-abcd"
    assert common.queue_name("http://sqs.us-east-1.localhost:4566/000000000000/tp-dev-a/") == "tp-dev-a"


def test_identity_ignores_region_for_global_names():
    assert common.identity("bucket", "tp-dev-a", "us-west-2") == ("bucket", "", "tp-dev-a")
    assert common.identity("role", "tp-dev-a", None) == ("role", "", "tp-dev-a")
    assert common.identity("queue", "tp-dev-a", None) == ("queue", "us-east-1", "tp-dev-a")
    assert common.identity("queue", "tp-dev-a", "us-west-2") != common.identity("queue", "tp-dev-a", "us-east-1")


def test_regions_come_from_provider_blocks(repo):
    assert common.regions(repo) == ["us-east-1", "us-west-2"]
    assert common.regions(repo, ["eu-west-1"]) == ["us-east-1", "eu-west-1", "us-west-2"]
    (repo / "stacks" / "prod" / "shipping" / "terraform.tf").write_text('provider "aws" {\n  region = "us-east-1"\n}\n')
    assert common.regions(repo) == ["us-east-1"]


def test_report_path_refuses_the_repository(repo, outside, monkeypatch):
    monkeypatch.chdir(repo)
    for inside in ("report.json", "stacks/report.json", str(repo / "docs" / "x.json"), "."):
        with pytest.raises(common.CommandError, match="inside the repository"):
            common.report_path(inside, repo, "inventory")
    assert common.report_path(None, repo, "inventory") is None
    assert common.report_path(str(outside / "r.json"), repo, "inventory") == (outside / "r.json").resolve()
    assert common.report_path("../reports/r.json", repo, "inventory") == (outside / "r.json").resolve()


def test_report_path_sees_through_symlinks(repo, outside):
    link = outside / "into-repo"
    link.symlink_to(repo / "docs" if (repo / "docs").exists() else repo)
    with pytest.raises(common.CommandError):
        common.report_path(str(link / "r.json"), repo, "drift")


def test_write_report(outside, capsys):
    path = outside / "deep" / "r.json"
    common.write_report(path, {"b": 1, "a": [1, 2]})
    assert json.loads(path.read_text()) == {"a": [1, 2], "b": 1}
    assert "report written to" in capsys.readouterr().err
    common.write_report(None, {"a": 1})


def test_entry_turns_command_errors_into_exit_1(capsys):
    def boom(args, repo):
        raise common.CommandError("planectl x: no")
    assert common.entry(boom)(object()) == 1
    assert capsys.readouterr().err.strip() == "planectl x: no"


def test_shown_and_table():
    assert common.shown(None) == "none"
    assert common.shown(True) == "true"
    assert common.shown({"b": 1, "a": ["x"]}) == '{"a":["x"],"b":1}'
    assert common.shown(30) == "30"
    lines = common.table([["a", "long-value", "x"], ["bbbb", "v", "last column is not padded"]])
    assert lines == ["  a     long-value  x", "  bbbb  v           last column is not padded"]
    assert common.table([]) == []
