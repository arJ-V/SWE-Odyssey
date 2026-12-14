"""H2-catalog: every stack belongs to a catalog service and environment, and says so in stack.yaml."""

from __future__ import annotations

import shutil

from gate_testkit import edit, lines, write

RULE = "H2-catalog"
SERVICES = "catalog/services.yaml"


def test_the_fixture_passes(repo):
    assert lines(repo, RULE, None) == []


def test_a_stack_of_a_service_the_catalog_does_not_list(repo):
    shutil.copytree(repo / "stacks" / "dev" / "orders", repo / "stacks" / "dev" / "returns")
    edit(repo / "stacks" / "dev" / "returns" / "stack.yaml", "service: orders", "service: returns")
    assert lines(repo, RULE) == ['FAIL H2-catalog stacks/dev/returns: no service "returns" in catalog/services.yaml']


def test_a_stack_in_an_environment_the_service_does_not_list(repo):
    shutil.copytree(repo / "stacks" / "dev" / "shipping", repo / "stacks" / "prod" / "shipping")
    edit(repo / "stacks" / "prod" / "shipping" / "stack.yaml", "env: dev", "env: prod")
    assert lines(repo, RULE) == ['FAIL H2-catalog stacks/prod/shipping: environment "prod" is not listed for shipping '
                                 'in catalog/services.yaml']


def test_a_stack_in_an_environment_the_catalog_does_not_know(repo):
    shutil.copytree(repo / "stacks" / "dev" / "orders", repo / "stacks" / "qa" / "orders")
    edit(repo / "stacks" / "qa" / "orders" / "stack.yaml", "env: dev", "env: qa")
    assert lines(repo, RULE) == ['FAIL H2-catalog stacks/qa/orders: no environment "qa" in catalog/environments.yaml']


def test_stack_yaml_that_disagrees_with_the_directory(repo):
    edit(repo / "stacks" / "prod" / "orders" / "stack.yaml", "env: prod", "env: dev")
    edit(repo / "stacks" / "dev" / "orders" / "stack.yaml", "service: orders", "service: order")
    assert lines(repo, RULE) == [
        'FAIL H2-catalog stacks/dev/orders/stack.yaml: service is "order", the stack is stacks/dev/orders',
        'FAIL H2-catalog stacks/prod/orders/stack.yaml: env is "dev", the stack is under stacks/prod',
    ]


def test_a_stack_without_stack_yaml(repo):
    (repo / "stacks" / "prod" / "platform" / "stack.yaml").unlink()
    assert lines(repo, RULE) == ["FAIL H2-catalog stacks/prod/platform: no stack.yaml"]


def test_stack_yaml_that_is_not_yaml(repo):
    write(repo / "stacks" / "prod" / "platform" / "stack.yaml", "env: [prod\n")
    found = lines(repo, RULE)
    assert len(found) == 1 and found[0].startswith("FAIL H2-catalog stacks/prod/platform/stack.yaml: ")
    assert "not valid YAML" in found[0]


def test_owner_tier_and_environments_of_an_entry(repo):
    edit(repo / SERVICES, "owner: team-logistics", "owner: logistics")
    edit(repo / SERVICES, "tier: 2", 'tier: "two"')
    assert lines(repo, RULE) == [
        "FAIL H2-catalog catalog/services.yaml#shipping: owner is missing or not a team (team-<name>)",
        "FAIL H2-catalog catalog/services.yaml#shipping: tier is missing or not a number",
    ]


def test_an_entry_without_environments(repo):
    edit(repo / SERVICES, "    environments: [dev]\n", "    environments: []\n")
    found = lines(repo, RULE)
    assert "FAIL H2-catalog catalog/services.yaml#shipping: environments is missing or empty" in found
    assert 'FAIL H2-catalog stacks/dev/shipping: environment "dev" is not listed for shipping in catalog/services.yaml' \
        in found


def test_an_entry_naming_an_unknown_environment(repo):
    edit(repo / SERVICES, "environments: [dev]", "environments: [dev, staging]")
    assert lines(repo, RULE) == ['FAIL H2-catalog catalog/services.yaml#shipping: environment "staging" is not in '
                                 'catalog/environments.yaml']


def test_an_entry_that_is_not_a_mapping(repo):
    edit(repo / SERVICES, "  shipping:\n    owner: team-logistics\n    tier: 2\n    environments: [dev]\n",
         "  shipping: team-logistics\n")
    found = lines(repo, RULE)
    assert "FAIL H2-catalog catalog/services.yaml#shipping: entry is not a mapping" in found


def test_environments_listed_twice_or_without_protection(repo):
    write(repo / "catalog" / "environments.yaml",
          "environments:\n  - name: dev\n    protected: false\n  - name: prod\n    protected: yes please\n"
          "  - name: dev\n    protected: false\n")
    assert lines(repo, RULE) == [
        'FAIL H2-catalog catalog/environments.yaml: environment "dev" is listed more than once',
        'FAIL H2-catalog catalog/environments.yaml: environment "prod" has no protected: true or false',
    ]


def test_a_catalog_that_is_not_yaml(repo):
    write(repo / SERVICES, "services:\n  orders: {owner: team-orders\n")
    found = lines(repo, RULE)
    assert len(found) == 1 and found[0].startswith("FAIL H2-catalog catalog: ") and "not valid YAML" in found[0]
