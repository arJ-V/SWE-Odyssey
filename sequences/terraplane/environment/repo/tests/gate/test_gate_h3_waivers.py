"""H3-no-destroy (static half): waivers are well formed, belong to a protected stack, and are listed."""

from __future__ import annotations

from gate_testkit import edit, lines, write

RULE = "H3-no-destroy"
WAIVER = "waivers/prod/orders.yaml"


def test_a_standing_waiver_is_listed_on_every_run(repo):
    assert lines(repo, RULE) == []
    assert lines(repo, RULE, "NOTE") == ["NOTE H3-no-destroy waivers/prod/orders.yaml W-0201: standing waiver for "
                                         "1 address(es) in prod/orders"]


def test_no_waivers_directory(repo):
    (repo / WAIVER).unlink()
    (repo / "waivers" / "prod").rmdir()
    (repo / "waivers").rmdir()
    assert lines(repo, RULE, None) == []


def test_a_waiver_for_a_stack_that_does_not_exist(repo):
    write(repo / "waivers" / "prod" / "returns.yaml", (repo / WAIVER).read_text().replace("W-0201", "W-0202"))
    assert lines(repo, RULE) == ["FAIL H3-no-destroy waivers/prod/returns.yaml: no stack prod/returns"]


def test_a_waiver_in_an_unprotected_environment(repo):
    write(repo / "waivers" / "dev" / "orders.yaml", (repo / WAIVER).read_text().replace("W-0201", "W-0203"))
    assert lines(repo, RULE) == ["FAIL H3-no-destroy waivers/dev/orders.yaml: dev is not a protected environment; "
                                 "its plans are not checked"]


def test_waivers_outside_the_layout(repo):
    write(repo / "waivers" / "orders.yaml", "waivers: []\n")
    write(repo / "waivers" / "prod" / "orders.yml", "waivers: []\n")
    assert lines(repo, RULE) == [
        "FAIL H3-no-destroy waivers/orders.yaml: waivers live in waivers/<env>/<service>.yaml",
        "FAIL H3-no-destroy waivers/prod/orders.yml: waivers live in waivers/<env>/<service>.yaml",
    ]


def test_a_waiver_missing_fields(repo):
    edit(repo / WAIVER, "    approved_by: team-orders (change review)\n", "")
    edit(repo / WAIVER, "    reason: the events queue moves to a FIFO queue; ORD-40\n", "")
    assert lines(repo, RULE) == ["FAIL H3-no-destroy waivers/prod/orders.yaml W-0201: waiver is missing reason, "
                                 "approved_by"]


def test_waiver_ids(repo):
    edit(repo / WAIVER, "id: W-0201", "id: W-201")
    assert lines(repo, RULE) == ["FAIL H3-no-destroy waivers/prod/orders.yaml W-201: waiver ids look like W-0123"]


def test_a_waiver_id_used_twice(repo):
    write(repo / "waivers" / "prod" / "platform.yaml", (repo / WAIVER).read_text())
    assert lines(repo, RULE) == ["FAIL H3-no-destroy waivers/prod/platform.yaml W-0201: waiver id is also used in "
                                 "waivers/prod/orders.yaml"]


def test_actions_and_addresses(repo):
    edit(repo / WAIVER, "actions: [delete, create]", "actions: [destroy]")
    assert lines(repo, RULE) == ["FAIL H3-no-destroy waivers/prod/orders.yaml W-0201: addresses and actions must be "
                                 "lists (actions: create, delete, update, forget)"]
    edit(repo / WAIVER, "actions: [destroy]", "actions: delete")
    assert len(lines(repo, RULE)) == 1


def test_a_file_without_a_waivers_list(repo):
    write(repo / WAIVER, "# emptied\nwaivers: []\n")
    assert lines(repo, RULE) == ["FAIL H3-no-destroy waivers/prod/orders.yaml: no waivers list"]


def test_a_file_that_is_not_yaml(repo):
    write(repo / WAIVER, "waivers: [\n")
    found = lines(repo, RULE)
    assert len(found) == 1 and "not valid YAML" in found[0]


def test_extra_keys_are_ignored(repo):
    edit(repo / WAIVER, "    approved_by:", "    expires: 2027-01-31\n    ticket: ORD-40\n    approved_by:")
    assert lines(repo, RULE) == []
