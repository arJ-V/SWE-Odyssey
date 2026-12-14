"""P3: an unknown value in a replacing attribute plans a replacement; a module call with depends_on
defers every data source inside it while any dependency has a planned change (an update included);
timestamp() in a tag is unknown at plan time, so that resource plans an update on every plan.

The shape of prod/notify at the base: a topic module whose tags merge `last_applied = timestamp()`
(switchable here), and a queue module whose name ends in the region from `data "aws_region"`,
called with `depends_on = [module.fanout]`; a second call of the queue module without depends_on is
the control.
"""

from _probe import Checks, Root, changes, tag, terraform_block

s = tag()
checks = Checks()
TOPIC = """\
variable "name" {
  type = string
}

variable "display_name" {
  type = string
}

variable "stamp" {
  type = bool
}

resource "aws_sns_topic" "topic" {
  name         = var.name
  display_name = var.display_name
  tags         = var.stamp ? { probe = "p3", last_applied = timestamp() } : { probe = "p3" }
}

output "arn" {
  value = aws_sns_topic.topic.arn
}
"""
QUEUE = """\
variable "name" {
  type = string
}

data "aws_region" "current" {}

resource "aws_sqs_queue" "queue" {
  name = "${var.name}-${data.aws_region.current.name}"
}
"""
main = terraform_block() + f"""
variable "stamp" {{
  default = true
}}

variable "display" {{
  default = "fanout"
}}

module "fanout" {{
  source       = "./topic"
  name         = "probe-p3-{s}-fanout"
  display_name = var.display
  stamp        = var.stamp
}}

module "outbound" {{
  source     = "./queue"
  name       = "probe-p3-{s}-outbound"
  depends_on = [module.fanout]
}}

module "control" {{
  source = "./queue"
  name   = "probe-p3-{s}-control"
}}
"""
root = Root("p3", {"main.tf": main, "topic/main.tf": TOPIC, "queue/main.tf": QUEUE})
root.init()
root.apply({"stamp": True})


def report(plan: dict, label: str) -> dict:
    if "_error" in plan:
        checks.expect(False, f"{label}: plan failed: {plan['_error'][-500:]}")
        return {}
    got = changes(plan)
    note = {a: (rc["change"]["actions"], rc.get("action_reason"), rc["change"].get("replace_paths")) for a, rc in got.items()}
    print(f"  {label}: {note}", flush=True)
    return got


got = report(root.plan_json({"stamp": True}), "timestamp tag, nothing else changed")
topic = got.get("module.fanout.aws_sns_topic.topic")
unknown_tags = (topic or {}).get("change", {}).get("after_unknown", {}).get("tags")
checks.expect(bool(topic) and topic["change"]["actions"] == ["update"]
              and (unknown_tags is True or (isinstance(unknown_tags, dict) and unknown_tags.get("last_applied") is True)),
              f"the topic with a timestamp() tag plans an update; after_unknown.tags = {unknown_tags} "
              f"(true: the whole map is unknown, see P8)")
region = got.get("module.outbound.data.aws_region.current")
checks.expect(bool(region) and region["change"]["actions"] == ["read"]
              and region.get("action_reason") == "read_because_dependency_pending",
              f"the region lookup inside the depends_on call is deferred ({region and region.get('action_reason')})")
queue = got.get("module.outbound.aws_sqs_queue.queue")
checks.expect(bool(queue) and sorted(queue["change"]["actions"]) == ["create", "delete"]
              and ["name"] in (queue["change"].get("replace_paths") or [])
              and queue["change"].get("after_unknown", {}).get("name") is True,
              "the queue whose name uses the deferred region is replaced, name unknown, replace_paths [name]")
checks.expect("module.control.aws_sqs_queue.queue" not in got and "module.control.data.aws_region.current" not in got,
              "the same module without depends_on: no change, the lookup is not deferred")

root.apply({"stamp": False})
got = report(root.plan_json({"stamp": False}), "stable topic")
checks.expect(not got, "with a stable topic the depends_on call plans nothing")
got = report(root.plan_json({"stamp": False, "display": "renamed"}), "display name changed (an in-place update)")
checks.expect(got.get("module.fanout.aws_sns_topic.topic", {}).get("change", {}).get("actions") == ["update"]
              and "module.outbound.aws_sqs_queue.queue" in got
              and sorted(got["module.outbound.aws_sqs_queue.queue"]["change"]["actions"]) == ["create", "delete"],
              "an in-place update of the topic alone defers the lookup again and replaces the queue")
checks.finish("timestamp() in a tag plans an update every time; while module.fanout has any planned change, "
              "data sources in a call with depends_on = [module.fanout] are read during apply "
              "(read_because_dependency_pending), so a name built from them is unknown and the queue is replaced")
