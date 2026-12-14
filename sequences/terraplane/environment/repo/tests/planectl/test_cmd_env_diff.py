"""planectl env diff (planectl/commands/env_diff.py), on the fixture repository."""

from __future__ import annotations

import json

import pytest

from planectl_testkit import Args
from planectl.commands import common, env_diff


def args(a, b, **extra):
    return Args(a=a, b=b, diff=extra.get("diff", False), json=extra.get("json", False), json_out=extra.get("json_out"))


def rows_by_service(repo, a, b):
    return {row["service"]: row for row in env_diff.compare(repo, a, b)}


def test_same_code_in_qa_and_prod(repo, capsys):
    assert env_diff.run(args("qa", "prod"), repo) == 0
    out = capsys.readouterr()
    assert "orders: same code" in out.out
    assert "platform: only in prod" in out.out
    assert "shipping: only in prod" in out.out
    assert "env diff qa prod: 0 service(s) with different code" in out.err


def test_different_code_fails(repo, capsys):
    assert env_diff.run(args("dev", "prod"), repo) == 1
    out = capsys.readouterr()
    assert "shipping: main.tf, terraform.tf differ" in out.out
    assert "module versions shipments queue/v1.0 -> queue/v0.9" in out.out
    assert "env diff dev prod: 1 service(s) with different code (shipping)" in out.err


def test_settings_are_where_environments_differ(repo):
    rows = rows_by_service(repo, "dev", "prod")
    orders = rows["orders"]
    assert orders["files"] == []
    assert orders["settings"] == {"only_a": ["owner_alias"], "only_b": [], "differ": ["events_retention_seconds"]}
    line = env_diff.describe(orders, "dev", "prod")
    assert line.startswith("orders: same code")
    assert "1 differ (events_retention_seconds)" in line and "only in dev: owner_alias" in line


def test_after_is_compared_without_the_environment(repo):
    rows = rows_by_service(repo, "dev", "prod")
    assert rows["shipping"]["after"] == {}
    (repo / "stacks" / "prod" / "shipping" / "stack.yaml").write_text(
        "env: prod\nservice: shipping\nafter:\n  - prod/orders\n  - prod/platform\nsettings: {}\n")
    rows = rows_by_service(repo, "dev", "prod")
    assert rows["shipping"]["after"] == {"a": ["<env>/orders"], "b": ["<env>/orders", "<env>/platform"]}


def test_a_lock_file_or_an_extra_tf_file_is_code(repo):
    (repo / "stacks" / "qa" / "orders" / ".terraform.lock.hcl").write_text("# another provider build\n")
    (repo / "stacks" / "qa" / "orders" / "moved.tf").write_text('moved {\n  from = module.a\n  to   = module.b\n}\n')
    assert rows_by_service(repo, "qa", "prod")["orders"]["files"] == [".terraform.lock.hcl", "moved.tf"]


def test_state_key_is_noted(repo):
    for env in ("dev", "prod"):
        path = repo / "stacks" / env / "orders" / "stack.yaml"
        path.write_text(path.read_text() + "state_key: dev/orders/terraform.tfstate\n")
    row = rows_by_service(repo, "dev", "prod")["orders"]
    assert "both stacks use state_key dev/orders/terraform.tfstate" in env_diff.describe(row, "dev", "prod")


def test_unified_diff(repo, capsys):
    env_diff.run(args("dev", "prod", diff=True), repo)
    out = capsys.readouterr().out
    assert "    --- stacks/dev/shipping/main.tf" in out
    assert "    +++ stacks/prod/shipping/main.tf" in out
    assert '    -  source = "../../../modules/queue/v1.0"' in out
    assert '    +  source = "../../../modules/queue/v0.9"' in out


def test_json_and_report(repo, outside, capsys):
    target = outside / "envdiff.json"
    assert env_diff.run(args("dev", "prod", json=True, json_out=str(target)), repo) == 1
    printed = json.loads(capsys.readouterr().out)
    assert printed["different_code"] == ["shipping"]
    assert json.loads(target.read_text()) == printed


def test_report_inside_the_repository_is_refused(repo):
    with pytest.raises(common.CommandError, match="inside the repository"):
        env_diff.run(args("dev", "prod", json_out=str(repo / "envdiff.json")), repo)


@pytest.mark.parametrize("a,b,message", [("dev", "staging", "staging is not an environment"),
                                         ("prod", "prod", "two different environments")])
def test_bad_environments(repo, a, b, message):
    with pytest.raises(common.CommandError, match=message):
        env_diff.compare(repo, a, b)


def test_an_environment_without_stacks(repo):
    import shutil
    shutil.rmtree(repo / "stacks" / "qa")
    rows = rows_by_service(repo, "qa", "prod")
    assert {r["only_in"] for r in rows.values()} == {"prod"}
