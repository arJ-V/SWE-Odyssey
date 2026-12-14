"""planectl graph (planectl/commands/graph.py), on the fixture repository."""

from __future__ import annotations

import json

import pytest

from planectl_testkit import Args
from planectl import backend
from planectl import stacks as stacks_mod
from planectl.commands import common, graph


def args(**extra):
    base = {"env": None, "readers": None, "modules": False, "dot": False, "json": False, "json_out": None}
    return Args(**(base | extra))


def nodes(repo):
    return {n.stack: n for n in graph.build(repo)}


def test_output_uses():
    text = 'a = module.orders.outputs.queue_url\nb = module.orders.outputs["table-arn"]\nc = module.other.outputs.x\n' \
           'd = module.orders.outputs.queue_url\n'
    assert graph.output_uses(text, "orders") == ["queue_url", "table-arn"]
    assert graph.output_uses(text, "missing") == []


def test_reads_outputs_and_modules(repo):
    found = nodes(repo)
    shipping = found["dev/shipping"]
    assert [(r.target, r.call, r.outputs) for r in shipping.reads] == [
        ("dev/orders", "orders", ["orders_queue_url", "orders_table_arn", "orders_table_stream"])]
    assert shipping.reads[0].file == "main.tf" and shipping.reads[0].line == 1
    assert shipping.modules == {"orders": "remote/v1.0", "shipments": "queue/v1.0"}
    assert found["prod/orders"].outputs == ["orders_queue_url", "orders_table_arn"]
    assert found["dev/orders"].state_key == "dev/orders/terraform.tfstate"


def test_layers_follow_apply_order(repo):
    found = nodes(repo)
    assert found["dev/platform"].layer == 0
    assert found["dev/orders"].layer == 1
    assert found["dev/shipping"].layer == 2
    assert found["qa/orders"].layer == 3
    assert found["prod/platform"].layer == 4


def test_warns_about_an_output_nobody_declares(repo):
    found = graph.warnings(list(nodes(repo).values()))
    assert 'dev/shipping: reads output orders_table_stream of dev/orders (module "orders"), which dev/orders does not ' \
           'declare' in found
    assert len(found) == 2


def test_warns_about_a_read_without_after(repo):
    (repo / "stacks" / "prod" / "shipping" / "stack.yaml").write_text("env: prod\nservice: shipping\nafter: []\nsettings: {}\n")
    found = graph.warnings(list(nodes(repo).values()))
    assert 'prod/shipping: reads the outputs of prod/orders (module "orders") without listing it under after' in found


def test_warns_about_a_read_of_no_stack(repo):
    path = repo / "stacks" / "dev" / "shipping" / "main.tf"
    path.write_text(path.read_text().replace('"${var.env}/orders"', '"${var.env}/invoices"'))
    found = graph.warnings(list(nodes(repo).values()))
    assert 'dev/shipping: module "orders" reads the outputs of dev/invoices, which is not a stack' in found


def test_shared_state_and_refusals(repo, monkeypatch):
    real = backend.state_key

    def key(stack):
        if stack.name == "prod/orders":
            return "qa/orders/terraform.tfstate"
        if stack.name == "prod/shipping":
            raise stacks_mod.StackError("H4-state-layout stacks/prod/shipping/stack.yaml: refused")
        return real(stack)

    monkeypatch.setattr(backend, "state_key", key)
    found = graph.build(repo)
    assert graph.shared_state(found) == {"qa/orders/terraform.tfstate": ["qa/orders", "prod/orders"]}
    refused = next(n for n in found if n.stack == "prod/shipping")
    assert refused.state_key is None and "refused" in refused.refused


def test_readers(repo):
    info = graph.readers_of(graph.build(repo), "prod/orders")
    assert info["outputs"] == ["orders_queue_url", "orders_table_arn"]
    assert [r["reader"] for r in info["readers"]] == ["prod/shipping"]
    assert info["unread"] == []
    assert info["waiting"] == []
    info = graph.readers_of(graph.build(repo), "prod/platform")
    assert info["readers"] == [] and info["unread"] == ["alerts_topic_arn"]
    with pytest.raises(common.CommandError):
        graph.readers_of(graph.build(repo), "prod/billing")


def test_readers_lists_stacks_that_only_wait(repo):
    (repo / "stacks" / "dev" / "orders" / "stack.yaml").write_text(
        "env: dev\nservice: orders\nafter:\n  - dev/platform\nsettings: {}\n")
    info = graph.readers_of(graph.build(repo), "dev/platform")
    assert info["waiting"] == ["dev/orders"]


def test_module_callers(repo):
    every = stacks_mod.discover(repo)
    rows = {r["module"]: r for r in graph.module_callers(repo, graph.build(repo, every), every)}
    assert rows["queue/v0.9"] == {"module": "queue/v0.9", "status": "deprecated", "stacks": ["prod/shipping"]}
    assert rows["remote/v1.0"]["stacks"] == ["dev/shipping", "prod/shipping"]
    assert rows["table/v1.0"]["stacks"] == ["dev/orders", "prod/orders", "qa/orders"]


def test_dot(repo):
    lines = graph.dot(graph.build(repo))
    assert lines[0] == "digraph stacks {" and lines[-1] == "}"
    assert '  "dev/shipping" -> "dev/orders" [label="orders_queue_url\\norders_table_arn\\norders_table_stream"];' in lines
    assert '  subgraph "cluster_qa" { label="qa";' in lines


def test_run_text(repo, capsys):
    assert graph.run(args(), repo) == 0
    out = capsys.readouterr()
    assert "dev/shipping" in out.out and "dev/orders (orders_queue_url, orders_table_arn, orders_table_stream)" in out.out
    assert "WARN graph dev/shipping: reads output orders_table_stream" in out.out
    assert "graph: 7 stack(s), 2 cross-stack read(s), 0 shared state object(s), 2 warning(s)" in out.err


def test_run_one_environment(repo, capsys):
    graph.run(args(env=["prod"]), repo)
    out = capsys.readouterr()
    assert "dev/" not in out.out
    assert "graph: 3 stack(s), 1 cross-stack read(s)" in out.err
    with pytest.raises(common.CommandError, match="no stacks in staging"):
        graph.run(args(env=["staging"]), repo)


def test_run_readers_modules_and_json(repo, outside, capsys):
    graph.run(args(readers="dev/orders"), repo)
    out = capsys.readouterr().out
    assert "dev/orders declares 2 output(s): orders_queue_url, orders_table_arn" in out
    assert 'dev/shipping reads orders_queue_url, orders_table_arn, orders_table_stream (module "orders", ' \
           'stacks/dev/shipping/main.tf:1)' in out
    graph.run(args(modules=True), repo)
    out = capsys.readouterr().out
    assert "queue/v0.9   deprecated  prod/shipping" in out
    target = outside / "graph.json"
    graph.run(args(json=True, json_out=str(target), readers="prod/orders"), repo)
    printed = json.loads(capsys.readouterr().out)
    assert printed == json.loads(target.read_text())
    assert printed["readers"]["readers"][0]["reader"] == "prod/shipping"
