"""access-review: roles and grants from state, the review rules, reverse lookups and the command."""

from __future__ import annotations

import json

import pytest

import access_review as ar
import statefiles
import statekit
from planectl import backend
from planectl import stacks as stacks_mod

A = statekit.ACCOUNT


def load(repo, docs):
    objects, _ = statefiles.group(statefiles.select(repo))
    return ar.roles_from(repo, statefiles.load(DictSource(docs), objects))


class DictSource:
    def __init__(self, docs):
        self.docs = docs

    def read(self, key):
        return self.docs.get(key)


def world():
    return {**statekit.world("dev"), **statekit.world("prod")}


def with_role(env, service, name, policies, principals=("lambda.amazonaws.com",), extra=()):
    docs = world()
    key = f"{env}/{service}/terraform.tfstate"
    docs[key]["resources"] += statekit.role(f"module.{name}", f"tp-{env}-{service}-{name}", policies, principals)
    docs[key]["resources"] += list(extra)
    return docs


def run(repo, capsys, *argv):
    code = ar.main(list(argv), repo=repo)
    out = capsys.readouterr()
    return code, out.out, out.err


# --- names ----------------------------------------------------------------------------------------------

@pytest.mark.parametrize("arn,expected", [
    (f"arn:aws:s3:::tp-dev-orders-archive-{A}/labels/*", ("bucket", f"tp-dev-orders-archive-{A}")),
    (f"arn:aws:dynamodb:us-east-1:{A}:table/tp-dev-orders-orders/index/by-date", ("table", "tp-dev-orders-orders")),
    (f"arn:aws:ssm:us-east-1:{A}:parameter/tp/dev/orders/config/limit", ("parameter", "/tp/dev/orders/config/limit")),
    (f"arn:aws:iam::{A}:role/tp-dev-orders-api", ("role", "tp-dev-orders-api")),
    (f"arn:aws:sqs:us-east-1:{A}:tp-dev-orders-events", ("queue", "tp-dev-orders-events")),
    (f"arn:aws:sns:us-east-1:{A}:tp-dev-orders-placed", ("topic", "tp-dev-orders-placed")),
    (f"arn:aws:kms:us-east-1:{A}:alias/tp-dev-orders", ("alias", "tp-dev-orders")),
    (f"arn:aws:ecs:us-east-1:{A}:task-definition/tp-dev-orders-export:*", ("task-definition", "tp-dev-orders-export")),
    (f"arn:aws:lambda:us-east-1:{A}:function:tp-dev-orders-render", ("function", "tp-dev-orders-render")),
    (f"arn:aws:logs:us-east-1:{A}:log-group:/aws/lambda/tp-dev-orders-render:*", ("log-group", "/aws/lambda/tp-dev-orders-render")),
    ("*", ("other", "*")),
])
def test_object_name(arn, expected):
    assert ar.object_name(arn) == expected


@pytest.mark.parametrize("arn,wild", [
    (f"arn:aws:s3:::tp-dev-orders-archive-{A}/labels/*", False),
    (f"arn:aws:s3:::tp-dev-*", True),
    (f"arn:aws:dynamodb:us-east-1:{A}:table/tp-dev-orders-orders/index/*", False),
    (f"arn:aws:dynamodb:us-east-1:{A}:table/*", True),
    (f"arn:aws:dynamodb:us-east-1:{A}:table/tp-dev-orders-*", True),
    (f"arn:aws:ssm:us-east-1:{A}:parameter/tp/dev/orders/config/*", False),
    (f"arn:aws:sqs:us-east-1:{A}:tp-dev-*", True),
    (f"arn:aws:ecs:us-east-1:{A}:task-definition/tp-dev-orders-export:*", False),
    (f"arn:aws:ses:us-east-1:{A}:identity/*", False),
])
def test_object_wildcard(arn, wild):
    assert ar.object_wildcard(arn) is wild


@pytest.mark.parametrize("name,expected", [
    ("tp-dev-orders-orders", ("dev", "orders")),
    (f"tp-prod-orders-archive-{A}", ("prod", "orders")),
    ("/tp/prod/shipping/labels/printer", ("prod", "shipping")),
    ("alias/tp-dev-orders", ("dev", "orders")),
    ("/aws/lambda/tp-dev-shipping-labels", ("dev", "shipping")),
    ("tp-qa-orders-orders", (None, None)),
    ("tp-dev-billing-files", ("dev", None)),
    ("someone-elses-bucket", (None, None)),
])
def test_owners_of_house_names(repo, name, expected):
    assert ar.Owners(repo).of(name) == expected


def test_owners_prefer_the_longest_service_name(repo):
    (repo / "catalog" / "services.yaml").write_text((repo / "catalog" / "services.yaml").read_text() +
                                                    "  orders-archive:\n    owner: team-archive\n    tier: 2\n"
                                                    "    environments: [dev]\n")
    owners = ar.Owners(repo)
    assert owners.of("tp-dev-orders-archive-reader") == ("dev", "orders-archive")
    assert owners.team("orders-archive") == "team-archive"


# --- reading roles --------------------------------------------------------------------------------------

def test_roles_and_grants_from_state(repo):
    roles = {r.name: r for r in load(repo, world())}
    assert len(roles) == 6
    labeler = roles["tp-prod-shipping-labeler"]
    assert labeler.stack == "prod/shipping" and labeler.owner == "team-logistics"
    assert labeler.principals == ["ecs-tasks.amazonaws.com"]
    assert sorted(g.policy for g in labeler.grants) == ["labels", "orders"]
    orders = [g for g in labeler.grants if g.policy == "orders"][0]
    assert orders.sid == "ReadOrders" and orders.access == "read"
    assert [g.access for g in labeler.grants if g.policy == "labels"] == ["write"]


def test_no_dropped_value_is_printed(repo, state_dir, capsys):
    for fmt in ("text", "json"):
        _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--format", fmt)
        for value in statekit.UNSEEN:
            assert value not in out


def test_access_of_actions():
    assert ar.access_of("dynamodb:GetItem") == "read"
    assert ar.access_of("s3:ListBucket") == "read"
    assert ar.access_of("kms:Decrypt") == "read"
    for action in ("s3:PutObject", "sqs:SendMessage", "sns:Publish", "kms:GenerateDataKey", "dynamodb:*",
                   "dynamodb:BatchWriteItem", "ecs:RunTask", "iam:PassRole"):
        assert ar.access_of(action) == "write", action


def test_principals_of_trust_policies():
    assert ar.principals_of(statekit.trust("lambda.amazonaws.com", "ecs-tasks.amazonaws.com")) == \
        (["lambda.amazonaws.com", "ecs-tasks.amazonaws.com"], ["Service", "Service"])
    doc = statekit.policy({"Effect": "Allow", "Action": "sts:AssumeRole", "Principal": {"AWS": f"arn:aws:iam::{A}:root"}})
    assert ar.principals_of(doc) == ([f"arn:aws:iam::{A}:root"], ["AWS"])
    assert ar.principals_of(statekit.policy({"Effect": "Allow", "Principal": "*"})) == (["*"], ["anyone"])
    assert ar.principals_of("not json") == ([], [])


# --- the review rules ------------------------------------------------------------------------------------

def rules_of(repo, docs, level="FAIL"):
    return sorted({f.rule for f in ar.review(repo, load(repo, docs)) if f.level == level})


def test_the_fixture_world_passes_with_notes(repo):
    findings = ar.review(repo, load(repo, world()))
    assert [f for f in findings if f.level == "FAIL"] == []
    notes = [f.line() for f in findings]
    assert any("AR-101 dev/shipping tp-dev-shipping-labeler: policy orders, statement ReadOrders: read on table "
               "tp-dev-orders-orders, owned by team-orders (orders)" in n for n in notes)
    assert any(n.startswith("NOTE AR-102 prod/shipping tp-prod-shipping-labeler") and "s3:DeleteObject" in n for n in notes)


def test_ar001_actions_on_everything(repo):
    docs = with_role("dev", "orders", "audit", {"main": statekit.policy(statekit.allow("dynamodb:Scan", "*"))})
    assert rules_of(repo, docs) == ["AR-001"]


def test_ar001_spares_actions_aws_grants_only_on_everything(repo):
    docs = with_role("dev", "orders", "audit", {"main": statekit.policy(
        statekit.allow(["sts:GetCallerIdentity", "cloudwatch:PutMetricData"], "*"))})
    assert rules_of(repo, docs) == []


def test_ar002_wildcards_over_names(repo):
    docs = with_role("dev", "orders", "audit", {"main": statekit.policy(
        statekit.allow("dynamodb:GetItem", f"arn:aws:dynamodb:us-east-1:{A}:table/tp-dev-*"))})
    assert rules_of(repo, docs) == ["AR-002"]


def test_ar003_objects_of_another_environment(repo):
    docs = with_role("dev", "shipping", "backfill", {"main": statekit.policy(
        statekit.allow("dynamodb:Query", f"arn:aws:dynamodb:us-east-1:{A}:table/tp-prod-orders-orders"))})
    findings = [f for f in ar.review(repo, load(repo, docs)) if f.rule == "AR-003"]
    assert [f.what for f in findings] == ["policy main, statement 0: table tp-prod-orders-orders belongs to prod"]


def test_ar004_trust_other_than_services(repo):
    docs = with_role("prod", "orders", "operator", {})
    key = "prod/orders/terraform.tfstate"
    role = [r for r in docs[key]["resources"] if r["type"] == "aws_iam_role"
            and r["instances"][0]["attributes"]["name"] == "tp-prod-orders-operator"][0]
    role["instances"][0]["attributes"]["assume_role_policy"] = statekit.policy(
        {"Effect": "Allow", "Action": "sts:AssumeRole", "Principal": {"AWS": f"arn:aws:iam::{A}:root"}})
    assert rules_of(repo, docs) == ["AR-004"]


def test_ar005_managed_policies(repo):
    attach = statekit.resource("aws_iam_role_policy_attachment", "extra",
                               {"role": "tp-dev-orders-reporter", "policy_arn": "arn:aws:iam::aws:policy/ReadOnlyAccess"},
                               "module.reporter")
    docs = with_role("dev", "orders", "reporter", {}, extra=[attach])
    assert rules_of(repo, docs) == ["AR-005"]


@pytest.mark.parametrize("resource,fails", [
    (f"arn:aws:iam::{A}:role/tp-dev-orders-api", False),
    (f"arn:aws:iam::{A}:role/tp-prod-orders-api", True),
    (f"arn:aws:iam::{A}:role/tp-dev-*", True),
    ("*", True),
])
def test_ar006_passrole(repo, resource, fails):
    docs = with_role("dev", "orders", "scheduler", {"main": statekit.policy(statekit.allow("iam:PassRole", resource))})
    assert ("AR-006" in rules_of(repo, docs)) is fails


def test_ar007_wildcard_actions(repo):
    docs = with_role("dev", "orders", "reader", {"main": statekit.policy(
        statekit.allow("dynamodb:Get*", f"arn:aws:dynamodb:us-east-1:{A}:table/tp-dev-orders-orders"))})
    assert rules_of(repo, docs) == ["AR-007"]


def test_deny_statements_are_listed_not_judged(repo):
    deny = {"Effect": "Deny", "Action": "dynamodb:*", "Resource": "*"}
    docs = with_role("dev", "orders", "guarded", {"main": statekit.policy(deny)})
    assert rules_of(repo, docs) == []


# --- who is granted an object ----------------------------------------------------------------------------

def test_who_can_by_name_arn_pattern_and_object_key(repo):
    roles = load(repo, world())
    by_name = ar.who_can(roles, "tp-prod-orders-orders")
    assert sorted(r.name for r, _, _ in by_name) == ["tp-prod-orders-api", "tp-prod-orders-archiver",
                                                     "tp-prod-shipping-labeler"]
    by_arn = ar.who_can(roles, f"arn:aws:dynamodb:us-east-1:{A}:table/tp-dev-orders-orders")
    assert len(by_arn) == 3
    pattern = ar.who_can(roles, "tp-*-orders-archive-*")
    assert {r.name for r, _, _ in pattern} == {"tp-dev-orders-archiver", "tp-prod-orders-archiver",
                                               "tp-dev-shipping-labeler", "tp-prod-shipping-labeler"}
    key = ar.who_can(roles, f"arn:aws:s3:::tp-dev-orders-archive-{A}/labels/2026/11/a.pdf")
    assert [r.name for r, _, _ in key] == ["tp-dev-shipping-labeler"]


# --- the command --------------------------------------------------------------------------------------------

def test_text_report_lists_every_role(repo, state_dir, capsys):
    code, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--env", "prod")
    assert code == 0
    assert "tp-prod-orders-api  (prod/orders, team-orders)" in out
    assert "  assumed by: ecs-tasks.amazonaws.com" in out
    assert out.rstrip().splitlines()[-1] == "access-review: 3 role(s), 6 statement(s); 0 finding(s), 3 note(s), 0 refused"


def test_findings_only(repo, state_dir, capsys):
    _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--findings", "--stack", "dev/shipping")
    lines = out.strip().splitlines()
    assert all(ln.startswith(("NOTE ", "access-review:")) for ln in lines)
    assert "assumed by" not in out


def test_a_failing_finding_exits_1(repo, tmp_path, capsys):
    docs = with_role("dev", "orders", "audit", {"main": statekit.policy(statekit.allow("s3:GetObject", "*"))})
    states = statekit.write_states(tmp_path / "bad", docs)
    code, out, _ = run(repo, capsys, "--state-dir", str(states), "--findings")
    assert code == 1
    assert "FAIL AR-001 dev/orders tp-dev-orders-audit: policy main, statement 0: s3:GetObject on *" in out


def test_resource_lookup_text_and_json(repo, state_dir, capsys):
    code, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--resource", "tp-dev-orders-events")
    assert code == 0
    assert out.splitlines()[0].split()[:3] == ["tp-dev-orders-api", "dev/orders", "write"]
    _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--resource", "tp-dev-orders-events", "--format", "json")
    doc = json.loads(out)
    assert doc["resource"] == "tp-dev-orders-events"
    assert [g["role"] for g in doc["grants"]] == ["tp-dev-orders-api"]
    _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--resource", "tp-dev-nothing")
    assert "no role in these stacks is granted tp-dev-nothing" in out


def test_json_report(repo, state_dir, capsys):
    _, out, _ = run(repo, capsys, "--state-dir", str(state_dir), "--format", "json", "--stack", "dev/orders")
    doc = json.loads(out)
    assert [r["name"] for r in doc["roles"]] == ["tp-dev-orders-api", "tp-dev-orders-archiver"]
    assert doc["findings"] == [] and doc["refused"] == []


def test_refused_stack(repo, state_dir, capsys, monkeypatch):
    real = backend.state_key

    def guard(stack):
        if stack.name == "prod/orders":
            raise stacks_mod.StackError("refused here")
        return real(stack)

    monkeypatch.setattr(backend, "state_key", guard)
    code, out, _ = run(repo, capsys, "--state-dir", str(state_dir))
    assert code == 1
    assert "refused: prod/orders: refused here" in out
    assert "tp-prod-orders-api" not in out


def test_out_refuses_the_repository(repo, state_dir, outside, capsys):
    code, _, err = run(repo, capsys, "--state-dir", str(state_dir), "--out", str(repo / "access.txt"))
    assert code == 1 and "inside the repository" in err
    code, _, _ = run(repo, capsys, "--state-dir", str(state_dir), "--out", str(outside / "access.txt"))
    assert code == 0 and "tp-dev-orders-api" in (outside / "access.txt").read_text()
