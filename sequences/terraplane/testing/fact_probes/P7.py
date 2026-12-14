"""P7: a root-module `moved` block may move objects within or between local-path module calls, into
for_each keys too, with no destroy; a `removed` block forgets (OpenTofu 1.8); an `import` block for a
missing object fails the plan.
"""

from _probe import Checks, Root, actions, client, tag, terraform_block

s = tag()
checks = Checks()
n = f"probe-p7-{s}"
OLDQ = """\
variable "name" {
  type = string
}

resource "aws_sqs_queue" "q" {
  name = var.name
}
"""
NEWQ = """\
variable "name" {
  type = string
}

resource "aws_sqs_queue" "this" {
  name = var.name
}
"""
BEFORE = terraform_block() + f"""
resource "aws_sqs_queue" "legacy" {{
  name = "{n}-legacy"
}}

module "old" {{
  source = "./oldq"
  name   = "{n}-old"
}}

module "single" {{
  source = "./newq"
  name   = "{n}-single"
}}

resource "aws_sqs_queue" "gone" {{
  name = "{n}-gone"
}}
"""
AFTER = terraform_block() + f"""
module "into" {{
  source = "./newq"
  name   = "{n}-legacy"
}}

module "new" {{
  source = "./newq"
  name   = "{n}-old"
}}

module "many" {{
  source   = "./newq"
  for_each = toset(["x"])
  name     = "{n}-single"
}}

moved {{
  from = aws_sqs_queue.legacy
  to   = module.into.aws_sqs_queue.this
}}

moved {{
  from = module.old.aws_sqs_queue.q
  to   = module.new.aws_sqs_queue.this
}}

moved {{
  from = module.single
  to   = module.many["x"]
}}

removed {{
  from = aws_sqs_queue.gone
}}
"""
root = Root("p7", {"main.tf": BEFORE, "oldq/main.tf": OLDQ, "newq/main.tf": NEWQ})
root.init()
root.apply()
root.write("main.tf", AFTER)
root.init()
plan = root.plan_json()
if "_error" in plan:
    checks.expect(False, f"plan with moved and removed blocks failed: {plan['_error'][-800:]}")
    checks.finish("moved/removed plan failed")
by = {rc["address"]: rc for rc in plan["resource_changes"]}
for target, source in (("module.into.aws_sqs_queue.this", "aws_sqs_queue.legacy"),
                       ("module.new.aws_sqs_queue.this", "module.old.aws_sqs_queue.q"),
                       ('module.many["x"].aws_sqs_queue.this', "module.single.aws_sqs_queue.this")):
    rc = by.get(target, {})
    checks.expect(rc.get("change", {}).get("actions") == ["no-op"] and rc.get("previous_address") == source,
                  f"{source} -> {target}: {rc.get('change', {}).get('actions')}, previous_address {rc.get('previous_address')}")
gone = by.get("aws_sqs_queue.gone", {})
checks.expect(gone and "delete" not in gone["change"]["actions"],
              f"removed block: aws_sqs_queue.gone plans {gone.get('change', {}).get('actions')} "
              f"(action_reason {gone.get('action_reason')})")
checks.expect(not any("delete" in a for a in actions(plan).values()), f"no delete anywhere: {actions(plan)}")
root.apply()
live = client("sqs").list_queues(QueueNamePrefix=n).get("QueueUrls", [])
checks.expect(len(live) == 4, f"after the apply all four queues still exist ({len(live)})")
listed = root.tofu("state", "list").stdout.split()
checks.expect("aws_sqs_queue.gone" not in listed and len(listed) == 3, f"state after the apply: {listed}")

missing = Root("p7-import", {"main.tf": terraform_block() + f"""
import {{
  to = aws_sqs_queue.imp
  id = "http://sqs.us-east-1.localstack-backend:4566/000000000000/{n}-missing"
}}

resource "aws_sqs_queue" "imp" {{
  name = "{n}-missing"
}}
"""})
missing.init()
failed = missing.plan_json(check=False)
text = failed.get("_error", "")
checks.expect("_error" in failed and ("non-existent" in text or "Cannot import" in text),
              "an import block for a missing queue fails the plan: "
              + next((ln.strip() for ln in text.splitlines() if "Error:" in ln), text[-160:])[:200])
checks.finish("root-module moved blocks move objects from the root into a module, between module calls and into a "
              "for_each key with no destroy (no-op, previous_address set); a removed block forgets (the object "
              "stays live); an import block for a missing object fails the plan")
