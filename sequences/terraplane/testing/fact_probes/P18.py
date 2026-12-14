"""P18 (found in BUILD phase 1, not in the design's list): provider 5.82.2 waits for SQS changes to
"propagate": every queue it creates or whose attributes it changes takes at least about 25 s (six
identical reads five seconds apart; internal/service/sqs/queue.go, waitQueueAttributesPropagated,
the same in every 5.x release, with no setting to shorten it). Deleting a queue returns as soon as
the queue is gone.

A queue is created, its visibility timeout changed, and then destroyed; OpenTofu's own timings are read.
"""

import re

from _probe import Checks, Root, tag, terraform_block

s = tag()
checks = Checks()


def config(visibility: int) -> str:
    return terraform_block() + f"""
resource "aws_sqs_queue" "q" {{
  name                       = "probe-p18-{s}"
  visibility_timeout_seconds = {visibility}
}}

resource "aws_sns_topic" "t" {{
  name = "probe-p18-{s}"
}}
"""


def took(text: str, what: str, address: str) -> int:
    match = re.search(rf"{re.escape(address)}: {what} complete after (?:(\d+)m)?(\d+)s", text)
    return (int(match.group(1) or 0) * 60 + int(match.group(2))) if match else -1


root = Root("p18", {"main.tf": config(30)})
root.init()
created = root.apply()
root.write("main.tf", config(60))
changed = root.apply()
destroyed = root.tofu("destroy", "-auto-approve", "-input=false", "-no-color")
c, u, d = (took(created.stdout, "Creation", "aws_sqs_queue.q"), took(changed.stdout, "Modifications", "aws_sqs_queue.q"),
           took(destroyed.stdout, "Destruction", "aws_sqs_queue.q"))
t = took(created.stdout, "Creation", "aws_sns_topic.t")
checks.expect(c >= 20, f"creating a queue: {c}s (a topic beside it: {t}s)")
checks.expect(u >= 20, f"changing a queue's visibility timeout: {u}s")
checks.expect(0 <= d < 10, f"destroying a queue: {d}s (the delete waiter stops at the first not-found)")
checks.finish(f"SQS through provider 5.82.2: create {c}s, attribute change {u}s, delete {d}s (other resources take "
              f"about a second): a queue replacement costs about {c + d}s, and a queue with a dead-letter queue is "
              f"created in about {2 * c}s because its redrive policy needs the DLQ's ARN first")
