# fifo-queue/v1.0

A FIFO queue `tp-<env>-<service>-<purpose>.fifo` with its FIFO dead-letter queue
`tp-<env>-<service>-<purpose>-dlq.fifo`, both encrypted with SQS-managed keys, optionally subscribed to a
FIFO SNS topic.

```hcl
module "settlements" {
  source             = "../../../modules/fifo-queue/v1.0"
  context            = module.ctx
  purpose            = "settlements"
  visibility_timeout = var.settings.settlements_visibility_timeout
  throughput         = "per-group"
}
```

## When to use it

A FIFO queue when the order of messages for one subject matters and the consumer cannot reorder: the
state changes of one order, the entries of one account. Senders put the subject in `MessageGroupId`;
messages of a group arrive in the order they were sent, one batch in flight per group. Groups are
independent, so throughput comes from having many of them (`throughput = "per-group"`).

Use `queue/v2.1` when order does not matter. A standard queue is cheaper, has no per-group stalls, and
S3 can deliver to it (S3 event notifications cannot target FIFO queues).

## The dead-letter queue is always there

In a standard queue a message that keeps failing is retried while the others go past it. In a FIFO queue
it holds back every later message of its group: the group stops until the message leaves. With a
dead-letter queue it leaves after `max_receive_count` receives (default 3); without one, only when its
retention ends, days later. So this module has no `dlq = null`. The gate asks for a dead-letter queue on
every queue of a tier 0 or 1 service anyway (`SQS-DLQ-001`); for a FIFO queue it is part of the design.

The dead-letter queue keeps messages 14 days, the longest SQS allows, so that a message is never lost
from it before the queue's own retention. Its redrive allow policy names this queue only: no other queue
can move messages into it, and an operator redriving from it knows where each message came from.

Redriving messages back from the dead-letter queue (`StartMessageMoveTask`) keeps their group ids; the
consumer sees them after the messages that went past them. A consumer that cannot accept that order for a
group drains the dead-letter queue by hand instead.

## Inputs

| Input | Default | |
|---|---|---|
| `purpose` | | at most 40 characters, so that the dead-letter queue's name fits SQS's 80 |
| `visibility_timeout` | 30 | also how long a failing message holds back its group per receive |
| `retention_seconds` | 345600 (4 days) | at most 14 days |
| `receive_wait_seconds` | 20 | long polling |
| `max_receive_count` | 3 | receives before a message moves aside |
| `content_based_deduplication` | false | deduplicate on the body's hash; otherwise senders pass `MessageDeduplicationId` |
| `throughput` | `per-queue` | `per-group`: deduplication and the throughput limit per message group (high-throughput FIFO) |
| `subscription` | null | `{ topic_arn, raw }`: subscribe to a FIFO topic (`topic/v2.1` with `fifo = true`) |

Every value the module sets is managed: a value changed in the console shows in the next plan and is set
back by the next apply. A value on-call needs to change during an incident goes into the caller's
settings in the same change (`docs/runbooks/apply.md`, "Live tuning").

## Resource addresses

`aws_sqs_queue.this`, `aws_sqs_queue.dlq`, `aws_sqs_queue_redrive_allow_policy.dlq`, and with a
subscription `aws_sns_topic_subscription.this[0]` and `aws_sqs_queue_policy.this[0]`.

A standard queue cannot become a FIFO queue: moving a caller from `queue/v2.1` is a new queue (a new
name), with the consumer draining the old one before it is removed.
