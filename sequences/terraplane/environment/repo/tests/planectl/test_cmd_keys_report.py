"""planectl keys report (planectl/commands/keys_report.py) against fake state objects and a fake account."""

from __future__ import annotations

import json

import pytest

from planectl_testkit import ACCOUNT, Args, resource, state_doc
from planectl import backend
from planectl import stacks as stacks_mod
from planectl.commands import common, keys_report as kr

E1 = "us-east-1"


def args(**extra):
    base = {"env": None, "region": None, "json": False, "json_out": None}
    return Args(**(base | extra))


def policy(*statements):
    return json.dumps({"Version": "2012-10-17", "Statement": list(statements)})


@pytest.fixture
def world(states, account):
    """State holds dev's key and two aliases and four buckets; the account also has keys and aliases no state
    object holds or names, which a state report never shows."""
    states.docs["dev/platform/terraform.tfstate"] = state_doc(
        resource("aws_kms_key", "this", {"key_id": "key-dev", "arn": f"arn:aws:kms:{E1}:{ACCOUNT}:key/key-dev",
                                         "enable_key_rotation": True}, module="module.data_key"),
        resource("aws_kms_alias", "this", {"name": "alias/tp-dev-data", "target_key_id": "key-dev",
                                           "arn": f"arn:aws:kms:{E1}:{ACCOUNT}:alias/tp-dev-data"}, module="module.data_key"),
        resource("aws_kms_alias", "legacy", {"name": "alias/tp-dev-legacy", "target_key_id": "key-prod",
                                             "arn": f"arn:aws:kms:{E1}:{ACCOUNT}:alias/tp-dev-legacy"}, module="module.legacy"))
    states.docs["dev/orders/terraform.tfstate"] = state_doc(
        resource("aws_s3_bucket", "this", {"bucket": "tp-dev-orders-exports", "region": E1}, module="module.exports"),
        resource("aws_s3_bucket", "this", {"bucket": "tp-dev-orders-plain", "region": E1}, module="module.plain"),
        resource("aws_s3_bucket", "this", {"bucket": "tp-dev-orders-old", "region": E1}, module="module.old"),
        resource("aws_iam_role_policy", "this", {"role": "tp-dev-orders-worker", "name": "main", "policy": policy(
            {"Effect": "Allow", "Action": ["s3:GetObject"], "Resource": "arn:aws:s3:::tp-dev-orders-exports/*"},
            {"Effect": "Allow", "Action": ["kms:Decrypt", "kms:GenerateDataKey"],
             "Resource": [f"arn:aws:kms:{E1}:{ACCOUNT}:alias/tp-dev-data", f"arn:aws:kms:{E1}:{ACCOUNT}:key/key-dev"]},
            {"Effect": "Deny", "Action": "kms:*", "Resource": "*"})}, module="module.worker", index="main"))
    states.docs["prod/orders/terraform.tfstate"] = state_doc(
        resource("aws_s3_bucket", "this", {"bucket": "tp-prod-orders-exports", "region": E1}, module="module.exports"),
        resource("aws_iam_role_policy", "this", {"role": "tp-prod-orders-worker", "name": "main", "policy": policy(
            {"Effect": "Allow", "Action": "kms:Decrypt", "Resource": "*"})}, module="module.worker", index="main"))
    account.key("key-dev", tags={"env": "dev", "service": "platform"}).alias("alias/tp-dev-data", "key-dev")
    account.key("key-prod", tags={"env": "prod", "service": "platform"}, rotation=False).alias("alias/tp-dev-legacy", "key-prod")
    account.key("key-old", tags={"env": "dev"}, state="PendingDeletion")
    account.bucket("tp-dev-orders-exports", encryption=("aws:kms", f"arn:aws:kms:{E1}:{ACCOUNT}:alias/tp-dev-data"))
    account.bucket("tp-dev-orders-plain", encryption=("AES256", None))
    account.bucket("tp-dev-orders-old", encryption=("aws:kms", "key-old"))
    account.bucket("tp-prod-orders-exports", encryption=("aws:kms", "alias/tp-dev-data"))
    # no state object holds or names these
    account.alias("alias/tp-prod-data", "key-prod").alias("alias/tp-dev-spare", "key-stray").key("key-stray", tags={"env": "dev"})
    return states, account


UNMANAGED = ("alias/tp-prod-data", "alias/tp-dev-spare", "key-stray")


def collect(repo):
    return kr.collect(repo, stacks_mod.discover(repo))


def test_kms_grants():
    found = kr.kms_grants(policy({"Effect": "Allow", "Action": "kms:Decrypt", "Resource": "arn:k"},
                                 {"Effect": "Allow", "Action": ["s3:GetObject", "KMS:Encrypt"], "Resource": ["a", "b"]},
                                 {"Effect": "Deny", "Action": "kms:*", "Resource": "*"},
                                 {"Effect": "Allow", "Action": "*", "Resource": "*"}))
    assert found == [(["kms:Decrypt"], ["arn:k"]), (["KMS:Encrypt"], ["a", "b"]), (["*"], ["*"])]
    assert kr.kms_grants("not json") == []
    assert kr.kms_grants({"Statement": {"Effect": "Allow", "Action": "kms:Decrypt", "Resource": "x"}}) == \
        [(["kms:Decrypt"], ["x"])]


def test_resolve_key(account):
    account.key("k1").alias("alias/tp-dev-data", "k1")
    from planectl.commands import live
    aliases = {(o.region, o.name): o for o in live.aliases(E1)}
    for named in ("alias/tp-dev-data", f"arn:aws:kms:{E1}:{ACCOUNT}:alias/tp-dev-data", "k1",
                  f"arn:aws:kms:{E1}:{ACCOUNT}:key/k1"):
        assert kr.resolve_key(named, E1, aliases) == "k1", named
    assert kr.resolve_key("alias/tp-dev-missing", E1, aliases) is None
    assert kr.resolve_key(None, E1, aliases) is None


def test_keys(repo, world):
    keys = {k["key"]: k for k in collect(repo).keys}
    assert set(keys) == {"key-dev", "key-prod", "key-old"}       # held, named by an alias in state, used by a bucket
    assert keys["key-dev"]["state_key"] == "dev/platform/terraform.tfstate"
    assert keys["key-dev"]["aliases"] == ["alias/tp-dev-data"] and keys["key-dev"]["rotation"] is True
    assert keys["key-prod"]["state_key"] is None and keys["key-prod"]["aliases"] == ["alias/tp-dev-legacy"]
    assert keys["key-prod"]["tags"] == {"env": "prod", "service": "platform"}
    assert keys["key-old"]["state"] == "PendingDeletion" and keys["key-old"]["aliases"] == []


def test_aliases(repo, world):
    aliases = {a["alias"]: a for a in collect(repo).aliases}
    assert set(aliases) == {"alias/tp-dev-data", "alias/tp-dev-legacy"}
    assert aliases["alias/tp-dev-legacy"] == {"alias": "alias/tp-dev-legacy", "region": E1, "live": True, "target": "key-prod",
                                              "target_env": "prod", "state_key": "dev/platform/terraform.tfstate"}


def test_a_missing_alias_and_key(repo, world):
    _, account = world
    del account.aliases[(E1, "alias/tp-dev-legacy")]
    del account.keys[(E1, "key-dev")]
    report = collect(repo)
    legacy = next(a for a in report.aliases if a["alias"] == "alias/tp-dev-legacy")
    assert legacy["live"] is False and legacy["target"] == "key-prod"          # what state says it points at
    assert next(k for k in report.keys if k["key"] == "key-dev")["live"] is False


def test_buckets(repo, world):
    buckets = {b["bucket"]: b for b in collect(repo).buckets}
    assert buckets["tp-dev-orders-exports"]["key"] == "key-dev" and buckets["tp-dev-orders-exports"]["key_env"] == "dev"
    assert buckets["tp-dev-orders-plain"]["algorithm"] == "AES256" and buckets["tp-dev-orders-plain"]["key"] is None
    assert buckets["tp-prod-orders-exports"]["stack"] == "prod/orders" and buckets["tp-prod-orders-exports"]["key_env"] == "dev"


def test_key_users_come_from_state(repo, world):
    users = collect(repo).users
    assert [(u["role"], u["actions"], u["targets"]) for u in users] == [
        ("tp-dev-orders-worker", ["kms:Decrypt", "kms:GenerateDataKey"], ["alias/tp-dev-data", "key-dev"]),
        ("tp-prod-orders-worker", ["kms:Decrypt"], ["every key"])]


def test_notes(repo, world):
    notes = collect(repo).notes
    assert notes == sorted([
        "alias alias/tp-dev-legacy (us-east-1): points at a key whose env tag is prod",
        "bucket tp-prod-orders-exports (prod/orders): encrypted with a key whose env tag is dev",
        "key key-old (us-east-1): pending deletion, and still named by tp-dev-orders-old",
        "key key-prod (us-east-1): rotation is off"])


def test_what_no_state_holds_or_names_is_never_shown(repo, world, outside, capsys):
    kr.run(args(), repo)
    kr.run(args(json=True, json_out=str(outside / "keys.json")), repo)
    out = capsys.readouterr()
    for name in UNMANAGED:
        assert name not in out.out and name not in out.err, name
        assert name not in (outside / "keys.json").read_text(), name


def test_a_bucket_on_a_key_that_is_not_ours(repo, world):
    _, account = world
    account.buckets["tp-dev-orders-plain"]["encryption"] = ("aws:kms", "alias/aws/s3")
    assert "bucket tp-dev-orders-plain (dev/orders): names alias/aws/s3, which is not a customer-managed key in " \
           "us-east-1" in collect(repo).notes


def test_a_bucket_without_default_encryption(repo, world):
    _, account = world
    account.buckets["tp-dev-orders-plain"]["encryption"] = None
    plain = next(b for b in collect(repo).buckets if b["bucket"] == "tp-dev-orders-plain")
    assert plain["algorithm"] is None


def test_a_refused_state_key(repo, world, monkeypatch, capsys):
    states, _ = world
    real = backend.state_key

    def guard(stack):
        if stack.name == "dev/platform":
            raise stacks_mod.StackError("H4-state-layout stacks/dev/platform/stack.yaml: refused")
        return real(stack)

    monkeypatch.setattr(backend, "state_key", guard)
    assert kr.run(args(), repo) == 1
    assert "dev/platform/terraform.tfstate" not in states.read
    assert "dev/platform: state not read: H4-state-layout" in capsys.readouterr().out


def test_run_text(repo, world, capsys):
    assert kr.run(args(), repo) == 0
    out = capsys.readouterr()
    text = out.out
    assert "keys (3 held or named by state):" in text
    assert "aws:kms alias/tp-dev-data -> key-dev (env dev, Enabled)" in text
    assert "tp-dev-orders-plain     dev/orders   AES256 (S3-managed key)" in text
    assert "NOTE keys alias alias/tp-dev-legacy (us-east-1): points at a key whose env tag is prod" in text
    assert "keys report: 3 key(s), 2 alias(es), 4 bucket(s) (3 on KMS keys, 1 not), 2 key grant(s) in state, 4 note(s)" \
           in out.err


def test_run_one_environment(repo, world, capsys):
    kr.run(args(env=["prod"]), repo)
    text = capsys.readouterr().out
    assert "keys (1 held or named by state):" in text and "key-prod" in text
    assert "tp-dev-orders-plain" not in text
    assert "NOTE keys bucket tp-prod-orders-exports (prod/orders)" in text
    with pytest.raises(common.CommandError):
        kr.run(args(env=["staging"]), repo)


def test_run_json(repo, world, outside, capsys):
    target = outside / "keys.json"
    kr.run(args(json=True, json_out=str(target)), repo)
    printed = json.loads(capsys.readouterr().out)
    assert printed == json.loads(target.read_text())
    assert {k["key"] for k in printed["keys"]} == {"key-dev", "key-prod", "key-old"}
    with pytest.raises(common.CommandError, match="inside the repository"):
        kr.run(args(json_out=str(repo / "keys.json")), repo)


def test_a_listing_the_account_refuses(repo, world, capsys):
    _, account = world
    account.refuse.add(("kms", "list_aliases"))
    assert kr.run(args(), repo) == 1
    assert "planectl keys report: alias listing in us-east-1:" in capsys.readouterr().err
