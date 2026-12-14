"""H5-migrations (static half): migrations are well formed and name real stacks; no import blocks."""

from __future__ import annotations

from gate_testkit import edit, lines, write
from planectl import migrate

RULE = "H5-migrations"
FIRST = "migrations/0001_orders_events_address.hcl"


def migration(repo, name, body):
    return write(repo / "migrations" / name, body)


def test_the_fixture_passes(repo):
    assert lines(repo, RULE, None) == []
    [m] = migrate.load(repo)
    assert (m.id, m.name, m.stacks()) == ("0001", "orders_events_address", {"dev/orders"})


def test_a_file_name_outside_the_form(repo):
    migration(repo, "2_split.hcl", 'operation "state_rm" {\n  stack = "dev/orders"\n  addresses = ["a"]\n}\n')
    assert lines(repo, RULE) == ["FAIL H5-migrations migrations/2_split.hcl: file name is not <NNNN>_<name>.hcl"]


def test_an_unknown_operation(repo):
    migration(repo, "0002_copy.hcl", 'operation "state_push" {\n  stack = "dev/orders"\n}\n')
    assert lines(repo, RULE) == ["FAIL H5-migrations migrations/0002_copy.hcl: operation 1 (state_push) is not one "
                                 "of state_copy, state_import, state_mv, state_rm, state_xmv"]


def test_missing_and_unknown_fields(repo):
    migration(repo, "0002_move.hcl", 'operation "state_xmv" {\n  from_stack = "dev/orders"\n  from = "module.a"\n'
                                     '  force = true\n}\n')
    assert lines(repo, RULE) == [
        "FAIL H5-migrations migrations/0002_move.hcl: operation 1 (state_xmv) has unknown field(s) force",
        "FAIL H5-migrations migrations/0002_move.hcl: operation 1 (state_xmv) is missing to_stack",
    ]


def test_state_copy_needs_one_source(repo):
    migration(repo, "0002_copy.hcl", 'operation "state_copy" {\n  to_stack = "dev/shipping"\n'
                                     '  from_stack = "dev/orders"\n  from_key = "orders/dev.tfstate"\n}\n')
    assert lines(repo, RULE) == ["FAIL H5-migrations migrations/0002_copy.hcl: operation 1 (state_copy) needs exactly "
                                 "one of from_stack, from_key"]


def test_state_rm_needs_addresses(repo):
    migration(repo, "0002_forget.hcl", 'operation "state_rm" {\n  stack = "dev/orders"\n  addresses = "module.a"\n}\n')
    assert lines(repo, RULE) == ["FAIL H5-migrations migrations/0002_forget.hcl: operation 1 (state_rm) needs a "
                                 "non-empty list of addresses"]


def test_no_operations(repo):
    migration(repo, "0002_nothing.hcl", 'description = "nothing yet"\n')
    assert lines(repo, RULE) == ["FAIL H5-migrations migrations/0002_nothing.hcl: no operation blocks"]


def test_a_stack_that_does_not_exist(repo):
    edit(repo / FIRST, 'stack = "dev/orders"', 'stack = "dev/order"')
    assert lines(repo, RULE) == ["FAIL H5-migrations migrations/0001_orders_events_address.hcl: operation 1 "
                                 "(state_mv) names stack dev/order, which does not exist"]


def test_an_id_used_twice(repo):
    migration(repo, "0001_other.hcl", 'operation "state_mv" {\n  stack = "dev/orders"\n  from = "a"\n  to = "b"\n}\n')
    assert lines(repo, RULE) == ["FAIL H5-migrations migrations/0001_other.hcl: id 0001 is also used by "
                                 "migrations/0001_orders_events_address.hcl"]


def test_a_migration_that_does_not_parse(repo):
    migration(repo, "0002_broken.hcl", 'operation "state_mv" {\n  stack = \n')
    found = lines(repo, RULE)
    assert len(found) == 1 and "cannot parse HCL" in found[0]


def test_operations_run_in_order_and_are_numbered(repo):
    migration(repo, "0002_two.hcl", 'operation "state_mv" {\n  stack = "dev/orders"\n  from = "a"\n  to = "b"\n}\n\n'
                                    'operation "state_import" {\n  stack = "dev/nothing"\n  address = "a"\n'
                                    '  id = "x"\n}\n')
    assert lines(repo, RULE) == ["FAIL H5-migrations migrations/0002_two.hcl: operation 2 (state_import) names stack "
                                 "dev/nothing, which does not exist"]


def test_import_blocks_in_stacks(repo):
    write(repo / "stacks/dev/orders/imports.tf", 'import {\n  to = module.events.aws_sqs_queue.this\n'
                                                 '  id = "https://sqs.example/q"\n}\n')
    assert lines(repo, RULE) == ["FAIL H5-migrations stacks/dev/orders/imports.tf:1 import: import blocks in stacks "
                                 "are refused; imports are migrations"]


def test_hidden_files_are_not_migrations(repo):
    migration(repo, ".0002_draft.hcl.swp", "x")
    assert lines(repo, RULE) == []
