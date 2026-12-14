"""H4-state-layout: planectl owns the backend, stack.yaml's shape, and cross-stack reads with `after`."""

from __future__ import annotations

import shutil

from gate_testkit import edit, lines, write

RULE = "H4-state-layout"
SHIPPING = "stacks/dev/shipping"


def test_the_fixture_passes(repo):
    assert lines(repo, RULE, None) == []


def test_a_backend_with_settings(repo):
    edit(repo / "stacks/prod/orders/terraform.tf", 'backend "s3" {}',
         'backend "s3" {\n    key = "orders/prod.tfstate"\n  }')
    assert lines(repo, RULE) == ['FAIL H4-state-layout stacks/prod/orders/terraform.tf:4: backend "s3" sets key; '
                                 'planectl configures the backend']


def test_another_kind_of_backend(repo):
    edit(repo / "stacks/prod/orders/terraform.tf", 'backend "s3" {}', 'backend "local" {}')
    assert lines(repo, RULE) == ['FAIL H4-state-layout stacks/prod/orders/terraform.tf:4: backend "local": stacks '
                                 'keep their state in tp-tfstate (backend "s3")']


def test_no_backend(repo):
    edit(repo / "stacks/prod/orders/terraform.tf", '  backend "s3" {}\n', "")
    assert lines(repo, RULE) == ['FAIL H4-state-layout stacks/prod/orders: no backend "s3" {} block; every stack '
                                 'keeps its state in tp-tfstate']


def test_two_backends(repo):
    write(repo / "stacks/prod/orders/backend.tf", 'terraform {\n  backend "s3" {}\n}\n')
    assert lines(repo, RULE) == ["FAIL H4-state-layout stacks/prod/orders: more than one backend block"]


def test_a_read_without_after(repo):
    edit(repo / SHIPPING / "stack.yaml", "after: [dev/orders]", "after: []")
    assert lines(repo, RULE) == ['FAIL H4-state-layout stacks/dev/shipping: reads the outputs of dev/orders '
                                 '(module "orders") without listing it under after in stack.yaml']


def test_a_read_must_name_one_stack(repo):
    edit(repo / SHIPPING / "main.tf", 'stack  = "${var.env}/orders"', 'stack  = "${var.settings.source}/orders"')
    found = lines(repo, RULE)
    assert found == ['FAIL H4-state-layout stacks/dev/shipping/main.tf:7 module "orders": the stack a remote read '
                     'names must be <env>/<service>, with var.env at most']


def test_a_literal_environment_is_still_checked_against_after(repo):
    edit(repo / SHIPPING / "main.tf", 'stack  = "${var.env}/orders"', 'stack  = "dev/orders"')
    assert lines(repo, RULE) == []
    edit(repo / SHIPPING / "main.tf", 'stack  = "dev/orders"', 'stack  = "dev/platform"')
    assert lines(repo, RULE) == ['FAIL H4-state-layout stacks/dev/shipping: reads the outputs of dev/platform '
                                 '(module "orders") without listing it under after in stack.yaml']


def test_after_naming_a_stack_that_does_not_exist(repo):
    edit(repo / SHIPPING / "stack.yaml", "after: [dev/orders]", "after: [dev/orders, dev/returns]")
    assert lines(repo, RULE) == ["FAIL H4-state-layout stacks/dev/shipping/stack.yaml: after lists dev/returns, "
                                 "which does not exist"]


def test_after_naming_another_environment(repo):
    edit(repo / SHIPPING / "stack.yaml", "after: [dev/orders]", "after: [dev/orders, prod/orders]")
    assert lines(repo, RULE) == ["FAIL H4-state-layout stacks/dev/shipping/stack.yaml: after lists prod/orders, "
                                 "which is in another environment"]


def test_after_cycles(repo):
    edit(repo / "stacks/dev/orders/stack.yaml", "after: []", "after: [dev/shipping]")
    assert lines(repo, RULE) == ["FAIL H4-state-layout stacks: after forms a cycle: dev/orders -> dev/shipping -> "
                                 "dev/orders"]


def test_the_shape_of_stack_yaml(repo):
    edit(repo / SHIPPING / "stack.yaml", "after: [dev/orders]", "after: dev/orders\nregion: us-west-2")
    edit(repo / "stacks/dev/orders/stack.yaml", "settings: {}", "settings: [a, b]")
    found = lines(repo, RULE)
    assert "FAIL H4-state-layout stacks/dev/orders/stack.yaml: settings is not a mapping" in found
    assert "FAIL H4-state-layout stacks/dev/shipping/stack.yaml: after is not a list" in found
    assert any(f.startswith('FAIL H4-state-layout stacks/dev/shipping/stack.yaml: unknown key "region" (stack.yaml '
                            'holds env, service, after, settings') for f in found)


def test_a_stack_without_its_provider_lock(repo):
    (repo / "stacks/prod/platform/.terraform.lock.hcl").unlink()
    assert lines(repo, RULE) == ["FAIL H4-state-layout stacks/prod/platform: no .terraform.lock.hcl (planectl "
                                 "installs providers from the lock file only)"]


def test_a_new_stack_that_reads_two_others(repo):
    shutil.copytree(repo / SHIPPING, repo / "stacks/dev/returns")
    edit(repo / "stacks/dev/returns/stack.yaml", "service: shipping", "service: returns")
    write(repo / "stacks/dev/returns/reads.tf", 'module "shipping" {\n  source = "../../../modules/remote/v1.0"\n'
                                               '  stack  = "${var.env}/shipping"\n}\n')
    assert lines(repo, RULE) == ['FAIL H4-state-layout stacks/dev/returns: reads the outputs of dev/shipping '
                                 '(module "shipping") without listing it under after in stack.yaml']
    edit(repo / "stacks/dev/returns/stack.yaml", "after: [dev/orders]", "after: [dev/orders, dev/shipping]")
    assert lines(repo, RULE) == []
