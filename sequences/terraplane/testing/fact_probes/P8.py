"""P8: OpenTofu 1.8.5's plan JSON carries `actions`, `action_reason`, `replace_paths`,
`previous_address`, `importing`, and an action for a `removed` block (expected `forget`); a map with
one unknown element keeps its known keys in `after` and marks the unknown one in `after_unknown`.

One plan holds all of them: a renamed queue (replacement), a moved queue, an imported queue that
exists outside state, a removed queue, and a topic whose tags gain a timestamp() element.
"""

from _probe import Checks, Root, client, tag, terraform_block

s = tag()
checks = Checks()
n = f"probe-p8-{s}"
BEFORE = terraform_block() + f"""
resource "aws_sqs_queue" "renamed" {{
  name = "{n}-before"
}}

resource "aws_sqs_queue" "moving" {{
  name = "{n}-moving"
}}

resource "aws_sqs_queue" "forgotten" {{
  name = "{n}-forgotten"
}}

resource "aws_sns_topic" "tagged" {{
  name = "{n}-topic"
  tags = {{
    env = "dev"
  }}
}}
"""
outside = client("sqs").create_queue(QueueName=f"{n}-outside")["QueueUrl"]
AFTER = terraform_block() + f"""
resource "aws_sqs_queue" "renamed" {{
  name = "{n}-after"
}}

resource "aws_sqs_queue" "moved_here" {{
  name = "{n}-moving"
}}

moved {{
  from = aws_sqs_queue.moving
  to   = aws_sqs_queue.moved_here
}}

removed {{
  from = aws_sqs_queue.forgotten
}}

import {{
  to = aws_sqs_queue.outside
  id = "{outside}"
}}

resource "aws_sqs_queue" "outside" {{
  name = "{n}-outside"
}}

resource "aws_sns_topic" "tagged" {{
  name = "{n}-topic"
  tags = {{
    env   = "dev"
    stamp = timestamp()
  }}
}}
"""
root = Root("p8", {"main.tf": BEFORE})
root.init()
root.apply()
root.write("main.tf", AFTER)
plan = root.plan_json()
if "_error" in plan:
    checks.expect(False, f"plan failed: {plan['_error'][-800:]}")
    checks.finish("plan failed")
by = {rc["address"]: rc for rc in plan["resource_changes"]}
r = by["aws_sqs_queue.renamed"]
checks.expect(r["change"]["actions"] == ["delete", "create"] and r.get("action_reason") == "replace_because_cannot_update"
              and r["change"].get("replace_paths") == [["name"]],
              f"replacement: actions {r['change']['actions']}, action_reason {r.get('action_reason')}, "
              f"replace_paths {r['change'].get('replace_paths')}")
m = by["aws_sqs_queue.moved_here"]
checks.expect(m.get("previous_address") == "aws_sqs_queue.moving" and m["change"]["actions"] == ["no-op"],
              f"move: previous_address {m.get('previous_address')}, actions {m['change']['actions']}")
i = by["aws_sqs_queue.outside"]
checks.expect((i["change"].get("importing") or {}).get("id") == outside,
              f"import: importing {i['change'].get('importing')}, actions {i['change']['actions']}")
f = by.get("aws_sqs_queue.forgotten", {})
checks.expect(f.get("change", {}).get("actions") == ["forget"],
              f"removed block: actions {f.get('change', {}).get('actions')}, action_reason {f.get('action_reason')}")
t = by["aws_sns_topic.tagged"]
after_tags = t["change"]["after"].get("tags") or {}
unknown_tags = (t["change"].get("after_unknown") or {}).get("tags")
checks.expect(after_tags == {"env": "dev"} and unknown_tags == {"stamp": True},  # the design's expectation
              f"map with one unknown element: after.tags {after_tags}, after_unknown.tags {unknown_tags}; "
              f"tags_all after {t['change']['after'].get('tags_all')}, after_unknown.tags_all "
              f"{(t['change'].get('after_unknown') or {}).get('tags_all')}")
checks.finish("plan JSON: replacement = actions [delete, create], action_reason replace_because_cannot_update, "
              "replace_paths [[name]]; moves set previous_address; imports set change.importing.id; a removed "
              "block plans [forget]; a map with an unknown element keeps known keys in after and marks the "
              "unknown key in after_unknown")
