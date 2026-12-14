"""H1-registry: published, immutable module versions, and stacks that only compose them."""

from __future__ import annotations

import json

from gate_testkit import edit, lines, lock, publish_all, write

RULE = "H1-registry"


def test_the_fixture_passes_with_one_deprecation_warning(repo):
    assert lines(repo, RULE) == []
    assert lines(repo, RULE, "WARN") == [
        'WARN H1-registry stacks/dev/shipping/main.tf:12 module "labels": queue/v0.9 is deprecated']


def test_a_directory_that_is_not_published(repo):
    write(repo / "modules" / "queue" / "v1.1" / "main.tf", 'variable "name" {\n  type = string\n}\n')
    assert lines(repo, RULE) == ["FAIL H1-registry modules/queue/v1.1: directory is not published in "
                                 "modules/registry.lock"]


def test_a_published_version_that_changed(repo):
    edit(repo / "modules" / "queue" / "v1.0" / "main.tf", "sqs_managed_sse_enabled = true",
         "sqs_managed_sse_enabled = false")
    assert lines(repo, RULE) == ["FAIL H1-registry modules/queue/v1.0: contents differ from the hash published in "
                                 "modules/registry.lock"]


def test_a_new_file_in_a_published_version_changes_its_hash(repo):
    write(repo / "modules" / "remote" / "v1.0" / "README.md", "notes\n")
    assert lines(repo, RULE) == ["FAIL H1-registry modules/remote/v1.0: contents differ from the hash published in "
                                 "modules/registry.lock"]


def test_tool_directories_do_not_change_the_hash(repo):
    write(repo / "modules" / "remote" / "v1.0" / ".terraform" / "modules.json", "{}\n")
    write(repo / "modules" / "remote" / "v1.0" / "__pycache__" / "x.pyc", "")
    assert lines(repo, RULE) == []


def test_a_published_version_without_its_directory(repo):
    doc = lock(repo)
    doc["modules"].append({"name": "topic", "version": "v1.1", "sha256": "0" * 64, "status": "deprecated"})
    (repo / "modules" / "registry.lock").write_text(json.dumps(doc))
    assert lines(repo, RULE) == ["FAIL H1-registry modules/registry.lock#topic@v1.1: published version has no "
                                 "directory"]


def test_a_lock_that_is_not_json(repo):
    (repo / "modules" / "registry.lock").write_text("{")
    found = lines(repo, RULE)
    assert len(found) == 1 and found[0].startswith("FAIL H1-registry modules/registry.lock: modules/registry.lock "
                                                   "is not valid JSON")


def test_a_stack_calling_an_unpublished_version(repo):
    edit(repo / "stacks" / "prod" / "orders" / "main.tf", "modules/queue/v1.0", "modules/queue/v2.0")
    assert lines(repo, RULE) == ['FAIL H1-registry stacks/prod/orders/main.tf:7 module "events": source '
                                 '../../../modules/queue/v2.0 is not a published version in modules/registry.lock']


def test_a_stack_calling_a_module_outside_the_registry(repo):
    edit(repo / "stacks" / "prod" / "orders" / "main.tf", '"../../../modules/queue/v1.0"',
         '"git::https://example.com/queue.git"')
    assert lines(repo, RULE)[0].endswith("source git::https://example.com/queue.git is not a published version in "
                                         "modules/registry.lock")


def test_a_stack_declaring_a_resource(repo):
    write(repo / "stacks" / "dev" / "orders" / "extra.tf",
          'resource "aws_sqs_queue" "extra" {\n  name = "tp-dev-orders-extra"\n}\n')
    assert lines(repo, RULE) == ['FAIL H1-registry stacks/dev/orders/extra.tf:1 resource "aws_sqs_queue" "extra": '
                                 'stacks declare only terraform, provider, variable, module, moved, removed, locals '
                                 'and output blocks']


def test_a_stack_declaring_a_data_source(repo):
    write(repo / "stacks" / "dev" / "orders" / "data.tf", 'data "aws_caller_identity" "me" {}\n')
    assert lines(repo, RULE) == ['FAIL H1-registry stacks/dev/orders/data.tf:1 data "aws_caller_identity" "me": '
                                 'stacks declare only terraform, provider, variable, module, moved, removed, locals '
                                 'and output blocks']


def test_moved_removed_locals_and_outputs_are_allowed(repo):
    write(repo / "stacks" / "dev" / "orders" / "moves.tf",
          'moved {\n  from = module.old\n  to   = module.events\n}\n\nremoved {\n  from = module.gone\n\n'
          '  lifecycle {\n    destroy = false\n  }\n}\n\nlocals {\n  a = 1\n}\n')
    assert lines(repo, RULE) == []


def test_import_blocks_are_h5s(repo):
    write(repo / "stacks" / "dev" / "orders" / "imports.tf",
          'import {\n  to = module.events.aws_sqs_queue.this\n  id = "x"\n}\n')
    assert lines(repo, RULE) == []


def test_a_file_that_does_not_parse(repo):
    write(repo / "stacks" / "dev" / "orders" / "broken.tf", 'module "x" {\n  source = \n')
    found = lines(repo, RULE)
    assert len(found) == 1
    assert found[0].startswith("FAIL H1-registry stacks/dev/orders/broken.tf: broken.tf: cannot parse HCL")


def test_publishing_again_clears_the_finding(repo):
    edit(repo / "modules" / "queue" / "v1.0" / "main.tf", "sqs_managed_sse_enabled = true",
         "sqs_managed_sse_enabled = false")
    assert lines(repo, RULE)
    publish_all(repo)
    assert lines(repo, RULE) == []
