"""statefiles: which state objects a report reads, where from, and which attributes it keeps."""

from __future__ import annotations

import json

import pytest

import statefiles
import statekit
from planectl import backend
from planectl import stacks as stacks_mod


def test_select_every_stack_in_apply_order(repo):
    names = [s.name for s in statefiles.select(repo)]
    assert names[:3] == ["dev/platform", "dev/orders", "dev/shipping"]
    assert names[3:] == ["prod/platform", "prod/orders", "prod/shipping"]


def test_select_by_environment_and_by_name(repo):
    assert [s.name for s in statefiles.select(repo, envs=["prod"])] == ["prod/platform", "prod/orders", "prod/shipping"]
    assert [s.name for s in statefiles.select(repo, names=["prod/shipping", "dev/orders"])] == ["dev/orders", "prod/shipping"]


def test_select_refuses_unknown_environment_and_stack(repo):
    with pytest.raises(statefiles.ReportError, match="no environment qa"):
        statefiles.select(repo, envs=["qa"])
    with pytest.raises(statefiles.ReportError, match="no stack dev/billing"):
        statefiles.select(repo, names=["dev/billing"])


def test_group_uses_planectl_state_keys(repo):
    objects, refused = statefiles.group(statefiles.select(repo, envs=["dev"]))
    assert [o.key for o in objects] == ["dev/platform/terraform.tfstate", "dev/orders/terraform.tfstate",
                                        "dev/shipping/terraform.tfstate"]
    assert refused == []


def test_group_follows_whatever_planectl_resolves(repo, monkeypatch):
    real = backend.state_key

    def shared(stack):
        return "dev/orders/terraform.tfstate" if stack.service == "orders" else real(stack)

    monkeypatch.setattr(backend, "state_key", shared)
    objects, _ = statefiles.group(statefiles.select(repo))
    orders = [o for o in objects if o.key == "dev/orders/terraform.tfstate"][0]
    assert [s.name for s in orders.stacks] == ["dev/orders", "prod/orders"]
    assert orders.owner.name == "dev/orders"
    assert orders.shared_with == ["prod/orders"]


def test_group_reports_refused_stacks_and_reads_nothing_for_them(repo, monkeypatch):
    real = backend.state_key

    def guard(stack):
        if stack.name == "prod/shipping":
            raise stacks_mod.StackError("H4-state-layout stacks/prod/shipping/stack.yaml: refused")
        return real(stack)

    monkeypatch.setattr(backend, "state_key", guard)
    objects, refused = statefiles.group(statefiles.select(repo))
    assert [s.name for s, _ in refused] == ["prod/shipping"]
    assert "refused" in refused[0][1]
    assert "prod/shipping/terraform.tfstate" not in [o.key for o in objects]


def test_source_reads_a_directory_by_key(state_dir):
    source = statefiles.Source(state_dir)
    assert source.read("dev/orders/terraform.tfstate")["version"] == 4
    assert source.read("dev/nothing/terraform.tfstate") is None


def test_source_refuses_a_file_that_is_not_json(tmp_path):
    (tmp_path / "dev" / "x").mkdir(parents=True)
    (tmp_path / "dev" / "x" / "terraform.tfstate").write_text("not json")
    with pytest.raises(statefiles.ReportError, match="not a state document"):
        statefiles.Source(tmp_path).read("dev/x/terraform.tfstate")


def test_source_reads_tp_tfstate_through_planectl(monkeypatch):
    from planectl import journal
    asked = []
    monkeypatch.setattr(journal, "read_json", lambda key: asked.append(key) or {"resources": []})
    assert statefiles.Source().read("prod/orders/terraform.tfstate") == {"resources": []}
    assert asked == ["prod/orders/terraform.tfstate"]
    assert statefiles.Source().label == "s3://tp-tfstate"


def test_resources_skip_data_sources_and_name_instances():
    docs = statekit.world("dev")
    found = statefiles.resources(docs["dev/platform/terraform.tfstate"])
    assert [r.address for r in found] == ["module.alerts.aws_sns_topic.this", "module.release.aws_ssm_parameter.this"]
    labeler = statefiles.resources(docs["dev/shipping/terraform.tfstate"])
    assert 'module.labeler.aws_iam_role_policy.this["labels"]' in [r.address for r in labeler]


def test_resources_with_counted_instances():
    doc = statekit.state(statekit.resource("aws_sqs_queue", "dead_letter", [{"name": "a"}, {"name": "b"}], "module.q"))
    assert [r.address for r in statefiles.resources(doc)] == ["module.q.aws_sqs_queue.dead_letter[0]",
                                                               "module.q.aws_sqs_queue.dead_letter[1]"]


def test_only_listed_attributes_are_kept():
    docs = statekit.world("prod")
    everything = [r for doc in docs.values() for r in statefiles.resources(doc)]
    kept = json.dumps([r.fields for r in everything])
    for value in statekit.UNSEEN:
        assert value not in kept
    queue = [r for r in everything if r.address == "module.events.aws_sqs_queue.this"][0]
    assert set(queue.fields) == {"name", "arn", "fifo_queue"}
    role = [r for r in everything if r.type == "aws_iam_role"][0]
    assert set(role.fields) == {"name", "arn", "assume_role_policy"}


def test_unknown_types_keep_only_id_and_arn():
    doc = statekit.state(statekit.resource("aws_glue_job", "this", {"id": "j", "arn": "a", "command": "secret"}))
    assert statefiles.resources(doc)[0].fields == {"id": "j", "arn": "a"}


def test_names_of_subscriptions_and_role_policies():
    found = {r.address: r for doc in statekit.world("dev").values() for r in statefiles.resources(doc)}
    assert found["module.events.aws_sns_topic_subscription.this"].name == "tp-dev-orders-placed -> tp-dev-orders-events"
    assert found['module.api.aws_iam_role_policy.this["main"]'].name == "tp-dev-orders-api:main"
    assert found["module.archive.aws_s3_bucket.this"].name == "tp-dev-orders-archive-000000000000"
    assert found["module.archive.aws_s3_bucket_versioning.this"].kind is None


def test_owner_of_reads_the_catalog(repo):
    assert statefiles.owner_of(repo, "orders") == ("team-orders", 1)
    assert statefiles.owner_of(repo, "nothing") == ("unknown", None)


def test_report_path_refuses_the_repository(repo, outside):
    with pytest.raises(statefiles.ReportError, match="inside the repository"):
        statefiles.report_path(str(repo / "docs" / "assets.csv"), repo)
    assert statefiles.report_path(str(outside / "a.csv"), repo) == (outside / "a.csv").resolve()
    assert statefiles.report_path(None, repo) is None


def test_columns_align_all_but_the_last():
    lines = statefiles.columns([["a", "long", "x"], ["bbb", "c", "yy"]], indent=0)
    assert lines == ["a    long  x", "bbb  c     yy"]


def test_last_part_of_arns_and_urls():
    assert statefiles.last_part("arn:aws:sqs:us-east-1:1:tp-q") == "tp-q"
    assert statefiles.last_part("arn:aws:dynamodb:us-east-1:1:table/tp-t") == "tp-t"
    assert statefiles.last_part("https://sqs.example/1/tp-q/") == "tp-q"
