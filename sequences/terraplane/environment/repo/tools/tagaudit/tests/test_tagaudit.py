"""tagaudit: the catalog, the context and its tags, data classes and CODEOWNERS."""

from __future__ import annotations

import json

import pytest

import tagaudit


def ids(repo, level=None):
    return sorted({f.rule for f in tagaudit.audit(repo) if level is None or f.level == level})


def lines(repo):
    return [f.line() for f in tagaudit.audit(repo)]


def edit(path, old, new):
    text = path.read_text()
    assert old in text, (path, old)
    path.write_text(text.replace(old, new))


def test_the_fixture_passes(repo):
    assert tagaudit.audit(repo) == []


def test_command_exit_codes_and_summary(repo, capsys):
    assert tagaudit.main([], repo=repo) == 0
    assert capsys.readouterr().err.strip() == "tagaudit: 6 stack(s); 0 finding(s), 0 warning(s)"
    edit(repo / "stacks/dev/shipping/main.tf", "tags   = module.context.tags", 'tags   = { cost-center = "42" }')
    assert tagaudit.main([], repo=repo) == 1
    out = capsys.readouterr().out
    assert out.startswith("FAIL TA-011 stacks/dev/shipping/main.tf:7 module \"labels\": tags are")


# --- catalog ----------------------------------------------------------------------------------------------

def test_ta001_tier(repo):
    edit(repo / "catalog/services.yaml", "tier: 2", "tier: 3")
    assert lines(repo) == ["FAIL TA-001 catalog/services.yaml#shipping: tier 3 is not one of 0, 1, 2"]


def test_ta002_description(repo):
    edit(repo / "catalog/services.yaml", "    description: Shipment labels\n", "")
    assert lines(repo) == ["WARN TA-002 catalog/services.yaml#shipping: no description"]


def test_ta003_environment_without_a_stack(repo):
    edit(repo / "catalog/services.yaml", "environments: [dev, prod]\n    description: Shipment",
         "environments: [dev, prod, qa]\n    description: Shipment")
    assert lines(repo) == ["WARN TA-003 catalog/services.yaml#shipping: lists qa, but there is no stacks/qa/shipping"]


# --- context and tags -----------------------------------------------------------------------------------

def test_ta010_no_context(repo):
    (repo / "stacks/prod/platform/main.tf").write_text('variable "x" {\n  type = string\n}\n')
    assert lines(repo) == ["FAIL TA-010 stacks/prod/platform: no context module call; tags and names come from "
                           "modules/context (ADR 0002, ADR 0010)"]


def test_ta010_context_with_literals(repo):
    edit(repo / "stacks/prod/orders/main.tf", "service = var.service", 'service = "orders"')
    found = lines(repo)
    assert found == ["FAIL TA-010 stacks/prod/orders/main.tf:1 module \"ctx\": service is 'orders', not var.service"]


@pytest.mark.parametrize("tags", [
    '{ env = var.env, service = var.service, owner = "team-orders" }',
    'merge(module.context.tags, { cost-center = "logistics" })',
    "module.other.tags",
])
def test_ta011_hand_written_tags(repo, tags):
    edit(repo / "stacks/prod/shipping/main.tf", "tags   = module.context.tags", f"tags   = {tags}")
    assert ids(repo) == ["TA-011"]


def test_ta011_follows_the_context_calls_name(repo):
    # shipping names its context module "context", not "ctx": module.context.tags is the context's tags
    assert ids(repo) == []
    edit(repo / "stacks/dev/shipping/main.tf", "tags   = module.context.tags", "tags   = module.ctx.tags")
    assert ids(repo) == ["TA-011"]


def test_ta012_another_context(repo):
    edit(repo / "stacks/dev/orders/main.tf", "context = module.ctx\n  purpose = \"orders\"",
         'context = { tags = {}, name_prefix = "tp-dev-orders" }\n  purpose = "orders"')
    assert ids(repo) == ["TA-012"]


# --- data classes --------------------------------------------------------------------------------------

def test_ta020_unknown_class(repo):
    edit(repo / "stacks/dev/platform/main.tf", 'data_class = "internal"', 'data_class = "secret"')
    assert lines(repo) == ["FAIL TA-020 stacks/dev/platform/main.tf:7 module \"alerts\": data_class 'secret' is not "
                           "one of public, internal, confidential, restricted"]


def test_ta020_missing_class_without_a_default(repo):
    edit(repo / "stacks/prod/platform/main.tf", '  data_class = "internal"\n', "")
    assert lines(repo) == ["FAIL TA-020 stacks/prod/platform/main.tf:7 module \"alerts\": topic/v2.1 takes a data "
                           "class; none given"]


def test_ta020_a_default_class_is_enough(repo):
    # orders' limits parameter relies on param/v3.0's default
    assert "TA-020" not in ids(repo)


def test_ta020_class_from_settings(repo):
    edit(repo / "stacks/dev/orders/stack.yaml", "placed_class: confidential", "placed_class: personal")
    assert ids(repo) == ["TA-020"]
    edit(repo / "stacks/dev/orders/stack.yaml", "placed_class: personal", "other: 1")
    assert [f.what for f in tagaudit.audit(repo)] == ["data_class ${var.settings.placed_class} cannot be read from "
                                                      "the code or the stack's settings"]


def test_ta021_classes_differ_by_environment(repo):
    edit(repo / "stacks/dev/orders/stack.yaml", "placed_class: confidential", "placed_class: internal")
    assert lines(repo) == ["WARN TA-021 stacks/dev/orders/main.tf:13 module \"placed\": orders's store is classed "
                           "differently by environment (dev internal, prod confidential)"]


def test_settings_value():
    settings = {"a": {"b": "internal"}, "c": "x"}
    assert tagaudit.settings_value(settings, "var.settings.a.b") == "internal"
    assert tagaudit.settings_value(settings, "var.settings.c") == "x"
    assert tagaudit.settings_value(settings, "var.settings.a.z") is None
    assert tagaudit.settings_value(settings, "local.c") is None


# --- CODEOWNERS -------------------------------------------------------------------------------------------

def test_ta030_owner_disagrees(repo):
    edit(repo / "CODEOWNERS", "/stacks/*/shipping/  @example/team-logistics", "/stacks/*/shipping/  @example/team-orders")
    found = lines(repo)
    assert "WARN TA-030 stacks/dev/shipping: CODEOWNERS gives it to team-orders, the catalog to team-logistics" in found
    assert "WARN TA-031 CODEOWNERS: team-logistics owns services in the catalog and nothing in CODEOWNERS" in found


def test_ta030_no_file(repo):
    (repo / "CODEOWNERS").unlink()
    assert lines(repo) == ["WARN TA-030 CODEOWNERS: no CODEOWNERS file; every stack falls to whoever reviews"]


def test_codeowners_in_github_directory_wins(repo):
    (repo / ".github").mkdir()
    (repo / ".github" / "CODEOWNERS").write_text("* @example/team-platform\n")
    assert sorted({f.rule for f in tagaudit.audit(repo)}) == ["TA-030", "TA-031"]


@pytest.mark.parametrize("pattern,path,hit", [
    ("*", "stacks/dev/orders/main.tf", True),
    ("/stacks/*/orders/", "stacks/dev/orders/main.tf", True),
    ("/stacks/*/orders/", "stacks/dev/orders-archive/main.tf", False),
    ("/stacks/*/orders/", "x/stacks/dev/orders/main.tf", False),
    ("stacks/", "stacks/dev/orders/main.tf", True),
    ("docs/", "x/docs/a.md", True),
    ("/docs/", "x/docs/a.md", False),
    ("main.tf", "stacks/dev/orders/main.tf", True),
    ("*.md", "docs/services/orders.md", True),
    ("/docs/**/orders.md", "docs/services/orders.md", True),
    ("/tools/costreport/prices.yaml", "tools/costreport/prices.yaml", True),
    ("/tools/costreport/prices.yaml", "tools/costreport/prices.yaml.bak", False),
])
def test_codeowners_patterns(pattern, path, hit):
    assert tagaudit.pattern_matches(pattern, path) is hit


def test_last_matching_line_wins():
    rules = [("*", ["@o/team-platform"]), ("/stacks/*/orders/", ["@o/team-orders"]), ("*.yaml", ["@o/team-yaml"])]
    assert tagaudit.owners_of(rules, "stacks/dev/orders/main.tf") == ["@o/team-orders"]
    assert tagaudit.owners_of(rules, "stacks/dev/orders/stack.yaml") == ["@o/team-yaml"]
    assert tagaudit.owners_of([], "x") == []


# --- other output ----------------------------------------------------------------------------------------

def test_owners_table(repo, capsys):
    assert tagaudit.main(["--owners"], repo=repo) == 0
    assert capsys.readouterr().out.splitlines() == [
        "team-logistics: shipping (tier 2; dev, prod)",
        "team-orders: orders (tier 1; dev, prod)",
        "team-platform: platform (tier 0; dev, prod)",
    ]


def test_json_and_only(repo, capsys):
    edit(repo / "catalog/services.yaml", "tier: 2", "tier: 5")
    edit(repo / "catalog/services.yaml", "    description: Shipment labels\n", "")
    assert tagaudit.main(["--format", "json"], repo=repo) == 1
    doc = json.loads(capsys.readouterr().out)
    assert [f["rule"] for f in doc["findings"]] == ["TA-001", "TA-002"]
    assert tagaudit.main(["--only", "TA-002"], repo=repo) == 0
    assert capsys.readouterr().out.startswith("WARN TA-002")


def test_the_repository_passes():
    """The audit holds for this repository itself (the same check `make tagaudit` runs)."""
    fails = [f.line() for f in tagaudit.audit(tagaudit.REPO) if f.level == "FAIL"]
    assert fails == []
