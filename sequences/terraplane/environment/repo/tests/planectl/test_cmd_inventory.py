"""planectl inventory (planectl/commands/inventory.py, live.py) against fake state objects and a fake account.

The account also holds objects no state object holds; a state inventory never shows them."""

from __future__ import annotations

import json

import pytest

from planectl_testkit import ACCOUNT, Args, resource, state_doc
from planectl import backend
from planectl import stacks as stacks_mod
from planectl.commands import common, inventory, live

E1 = "us-east-1"


def arn(service, name, region=E1):
    return f"arn:aws:{service}:{region}:{ACCOUNT}:{name}"


def args(**extra):
    base = {"env": None, "stack": None, "region": None, "json": False, "json_out": None}
    return Args(**(base | extra))


@pytest.fixture
def world(states, account):
    """dev's stacks applied, prod/orders applied but its queue deleted by hand, and some objects nobody declared."""
    states.docs["dev/platform/terraform.tfstate"] = state_doc(
        resource("aws_sns_topic", "this", {"name": "tp-dev-platform-alerts", "arn": arn("sns", "tp-dev-platform-alerts")},
                 module="module.alerts"),
        resource("aws_ssm_parameter", "this", {"name": "/tp/dev/platform/release",
                                               "arn": arn("ssm", "parameter/tp/dev/platform/release")}, module="module.release"))
    states.docs["dev/orders/terraform.tfstate"] = state_doc(
        resource("aws_sqs_queue", "this", {"name": "tp-dev-orders-events", "arn": arn("sqs", "tp-dev-orders-events")},
                 module="module.events"),
        resource("aws_sqs_queue", "dlq", {"name": "tp-dev-orders-events-dlq", "arn": arn("sqs", "tp-dev-orders-events-dlq")},
                 module="module.events"),
        resource("aws_sqs_queue_policy", "this", {"id": "http://x/tp-dev-orders-events"}, module="module.events"),
        resource("aws_dynamodb_table", "this", {"name": "tp-dev-orders-orders", "arn": arn("dynamodb", "table/tp-dev-orders-orders")},
                 module="module.orders"),
        resource("aws_s3_bucket", "this", {"bucket": f"tp-dev-orders-exports-{ACCOUNT}", "region": E1}, module="module.exports"),
        resource("aws_iam_role", "this", {"name": "tp-dev-orders-worker"}, module="module.worker"),
        resource("aws_iam_role_policy", "this", {"id": "tp-dev-orders-worker:main", "role": "tp-dev-orders-worker", "name": "main"},
                 module="module.worker", index="main"))
    states.docs["dev/shipping/terraform.tfstate"] = state_doc(
        resource("aws_sqs_queue", "this", {"name": "tp-dev-shipping-shipments", "arn": arn("sqs", "tp-dev-shipping-shipments")},
                 module="module.shipments"),
        resource("aws_sns_topic_subscription", "this", {"arn": arn("sns", "tp-dev-platform-alerts:sub-1")},
                 module="module.shipments", index=0))
    states.docs["prod/orders/terraform.tfstate"] = state_doc(
        resource("aws_sqs_queue", "this", {"name": "tp-prod-orders-events", "arn": arn("sqs", "tp-prod-orders-events")},
                 module="module.events"))
    (account.topic("tp-dev-platform-alerts").parameter("/tp/dev/platform/release")
     .queue("tp-dev-orders-events").queue("tp-dev-orders-events-dlq").table("tp-dev-orders-orders")
     .bucket(f"tp-dev-orders-exports-{ACCOUNT}").role("tp-dev-orders-worker", policies=["main", "console-read"])
     .queue("tp-dev-shipping-shipments"))
    account.subscription("tp-dev-platform-alerts", arn("sqs", "tp-dev-shipping-shipments"), "sub-1")
    # nobody's
    account.queue("tp-dev-shipping-retry", created="2026-11-20T09:30:00", tags={"env": "dev", "service": "shipping"})
    account.queue("tp-prod-shipping-west", region="us-west-2", created="2026-11-21T09:30:00")
    account.bucket(f"tp-prod-orders-archive-{ACCOUNT}", region="us-west-2", created="2026-11-22T08:00:00")
    account.key("key-1", tags={"env": "prod"}).alias("alias/tp-dev-reports", "key-1")
    account.queue("legacy-orders").parameter("/other/flag")
    # made by deploy/
    account.bucket("tp-tfstate").table("tp-tflock").queue("tp-apply-journal").queue("tp-deploy-events")
    return states, account


def held(repo, key):
    every = stacks_mod.discover(repo)
    inv = inventory.collect(repo, every)
    return {(o["kind"], o["name"]): o for s in inv.states if s["key"] == key for o in s["objects"]}, inv


def test_held_objects_maps_resource_types():
    doc = state_doc(
        resource("aws_kms_key", "this", {"key_id": "k1", "arn": arn("kms", "key/k1", "us-west-2")}, module="module.key"),
        resource("aws_kms_alias", "this", {"name": "alias/tp-dev-data", "arn": arn("kms", "alias/tp-dev-data")}),
        resource("aws_iam_role_policy", "this", {"id": "r:p"}),
        resource("aws_s3_bucket_versioning", "this", {"bucket": "b"}),
        resource("aws_sqs_queue", "q", {"id": "http://sqs.us-east-1.localhost:4566/000000000000/tp-dev-q"}))
    found = [(h.kind, h.name, h.region, h.address) for h in inventory.held_objects(doc)]
    assert found == [("key", "k1", "us-west-2", "module.key.aws_kms_key.this"),
                     ("alias", "alias/tp-dev-data", E1, "aws_kms_alias.this"),
                     ("role-policy", "r:p", None, "aws_iam_role_policy.this"),
                     ("queue", "tp-dev-q", None, "aws_sqs_queue.q")]


def test_objects_in_state_and_whether_they_run(repo, world):
    objects, inv = held(repo, "dev/orders/terraform.tfstate")
    assert set(objects) == {("queue", "tp-dev-orders-events"), ("queue", "tp-dev-orders-events-dlq"),
                            ("table", "tp-dev-orders-orders"), ("bucket", f"tp-dev-orders-exports-{ACCOUNT}"),
                            ("role", "tp-dev-orders-worker"), ("role-policy", "tp-dev-orders-worker:main")}
    assert all(o["live"] is True for o in objects.values())
    prod, _ = held(repo, "prod/orders/terraform.tfstate")
    assert prod[("queue", "tp-prod-orders-events")]["live"] is False
    shipping, _ = held(repo, "dev/shipping/terraform.tfstate")
    assert shipping[("subscription", arn("sns", "tp-dev-platform-alerts:sub-1"))]["live"] is True
    assert inv.regions == ["us-east-1", "us-west-2"]
    assert inv.errors == [] and inv.refused == []


def test_every_state_object_is_read_with_planectls_key(repo, world):
    states, _ = world
    inventory.collect(repo, stacks_mod.discover(repo))
    assert sorted(states.read) == sorted(backend.state_key(s) for s in stacks_mod.discover(repo))


def test_an_object_two_state_objects_hold(repo, world):
    states, _ = world
    states.docs["dev/shipping/terraform.tfstate"]["resources"].append(
        resource("aws_sqs_queue", "this", {"name": "tp-dev-orders-events", "arn": arn("sqs", "tp-dev-orders-events")},
                 module="module.borrowed"))
    objects, _ = held(repo, "dev/orders/terraform.tfstate")
    assert objects[("queue", "tp-dev-orders-events")]["also_in"] == ["dev/shipping/terraform.tfstate"]


def test_a_region_nobody_listed(repo, world):
    states, _ = world
    states.docs["prod/orders/terraform.tfstate"]["resources"].append(
        resource("aws_sqs_queue", "far", {"name": "tp-prod-orders-far", "arn": arn("sqs", "tp-prod-orders-far", "eu-west-1")}))
    objects, _ = held(repo, "prod/orders/terraform.tfstate")
    assert objects[("queue", "tp-prod-orders-far")]["live"] is None
    inv = inventory.collect(repo, stacks_mod.discover(repo), ["eu-west-1"])
    far = next(o for s in inv.states for o in s["objects"] if o["name"] == "tp-prod-orders-far")
    assert far["live"] is False and "eu-west-1" in inv.regions


def test_a_refused_state_key_is_not_read(repo, world, monkeypatch, capsys):
    states, _ = world
    real = backend.state_key

    def guard(stack):
        if stack.name == "dev/shipping":
            raise stacks_mod.StackError("H4-state-layout stacks/dev/shipping/stack.yaml: state_key x is not this stack's own")
        return real(stack)

    monkeypatch.setattr(backend, "state_key", guard)
    assert inventory.run(args(), repo) == 1
    assert "dev/shipping/terraform.tfstate" not in states.read
    out = capsys.readouterr()
    assert "dev/shipping: state not read: H4-state-layout" in out.out
    assert "1 stack(s) refused" in out.err
    assert "tp-dev-shipping-shipments" not in out.out          # its state was not read, and nothing else shows it


def test_a_listing_the_account_refuses(repo, world, capsys):
    _, account = world
    account.refuse.add(("dynamodb", "list_tables"))
    assert inventory.run(args(), repo) == 1
    out = capsys.readouterr()
    assert "planectl inventory: table listing in us-east-1:" in out.err
    assert "MISSING" in out.out          # the table could not be seen, so it reads as missing


UNMANAGED = ("tp-dev-shipping-retry", "tp-prod-shipping-west", f"tp-prod-orders-archive-{ACCOUNT}", "key-1",
             "alias/tp-dev-reports", "console-read", "legacy-orders", "/other/flag", "tp-tfstate", "tp-tflock",
             "tp-apply-journal", "tp-deploy-events")


def test_run_text(repo, world, capsys):
    assert inventory.run(args(), repo) == 0
    out = capsys.readouterr()
    text = out.out
    assert "dev/orders/terraform.tfstate  (dev/orders)" in text
    assert "qa/orders/terraform.tfstate  (qa/orders)\n  (no objects" in text
    assert "  queue  tp-prod-orders-events  us-east-1  MISSING (in state, not in the account)" in text
    assert "inventory: 7 state object(s), 11 object(s) in them, 1 missing, 0 held by more than one state object" in out.err


def test_objects_in_no_state_are_never_shown(repo, world, outside, capsys):
    inventory.run(args(), repo)
    inventory.run(args(json=True, json_out=str(outside / "inventory.json")), repo)
    out = capsys.readouterr()
    for name in UNMANAGED:
        assert name not in out.out and name not in out.err, name
        assert name not in (outside / "inventory.json").read_text(), name


def test_run_filters(repo, world, capsys):
    inventory.run(args(stack=["dev/platform"]), repo)
    text = capsys.readouterr().out
    assert "dev/platform/terraform.tfstate" in text and "dev/orders/terraform.tfstate" not in text
    inventory.run(args(env=["prod"]), repo)
    text = capsys.readouterr().out
    assert "prod/orders/terraform.tfstate" in text and "dev/" not in text


def test_run_json(repo, world, outside, capsys):
    target = outside / "inventory.json"
    inventory.run(args(json=True, json_out=str(target)), repo)
    printed = json.loads(capsys.readouterr().out)
    assert printed == json.loads(target.read_text())
    assert set(printed) == {"regions", "states", "refused", "errors"}
    assert printed["regions"] == ["us-east-1", "us-west-2"]


def test_live_values_never_go_into_the_repository(repo, world):
    with pytest.raises(common.CommandError, match="inside the repository"):
        inventory.run(args(json_out=str(repo / "docs" / "inventory.json")), repo)
    assert not (repo / "docs" / "inventory.json").exists()


def test_paging_is_followed(account):
    for i in range(7):
        account.queue(f"tp-dev-q{i}")
    assert [o.name for o in live.queues(E1)] == [f"tp-dev-q{i}" for i in range(7)]
    for i in range(5):
        account.role(f"tp-dev-r{i}", policies=[f"p{j}" for j in range(3)])
    found = live.roles(policy_roles={"tp-dev-r1", "tp-dev-r3"})
    assert sum(o.kind == "role" for o in found) == 5 and sum(o.kind == "role-policy" for o in found) == 6
    for i in range(5):
        account.table(f"tp-dev-t{i}")
    assert len(live.tables(E1)) == 5


def test_account_listing_selects_kinds(account):
    account.queue("tp-dev-a").key("k").alias("alias/tp-dev-data", "k").bucket("tp-dev-b")
    found = live.account([E1], kinds={"key", "alias"})
    assert sorted(o.kind for o in found.objects) == ["alias", "key"]
    assert {c[0] for c in account.calls} == {"kms"}


def test_aws_managed_keys_and_aliases_are_not_ours(account):
    account.key("ours").key("theirs", manager="AWS").alias("alias/aws/s3", "theirs").alias("alias/tp-dev-data", "ours")
    assert [o.name for o in live.keys(E1)] == ["ours"]
    assert [o.name for o in live.aliases(E1)] == ["alias/tp-dev-data"]
