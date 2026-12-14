# Service: notify

| | |
|---|---|
| Owner | `team-messaging` (catalog: `catalog/services.yaml`) |
| Tier | 2: a late notification is an annoyance; receipts and resets are resent on request |
| Environments | dev, prod |
| Stacks | `stacks/dev/notify/`, `stacks/prod/notify/` |
| Reads | nothing of another stack |
| Read by | `email` (the fan-out topic), through `modules/remote/v1.0` |
| On-call rules | team-messaging's own runbook (outside this repository); this page for the infrastructure |

Notify delivers customer notifications: order updates, delivery slots, price alerts a customer asked
for, reminders. A service that wants to tell a customer something publishes one message on notify's
fan-out topic; notify's delivery workers take it from there, render it, and hand it to the delivery
provider.

## What the stack owns

| Module call | Resource | Name |
|---|---|---|
| `fanout` | SNS topic | `tp-<env>-notify-fanout` |
| `outbound` | SQS queue subscribed to the topic, its dead-letter queue, the subscription, the queue policy that lets the topic deliver | the outbound queue and `-dlq` (below) |

The two environments' stacks are on different module families today. Dev's uses the v2 modules
(`topic/v2.0`, `queue/v2.1`), which compute every name from the context: `tp-dev-notify-outbound` and
`tp-dev-notify-outbound-dlq`. Prod's predates them and still uses the v1 family (`topic/v1.1`,
`queue/v1.2`, deprecated by ADR 0007), whose callers pass names (`docs/conventions/naming.md`: older
resources keep their names). Both
stacks take their tags from the context module. `bin/planectl env diff dev prod` shows the differences
between the two stacks' code.

### Data

- **The fan-out topic** carries one message per notification: the account, the template, the
  template's parameters (an order number, a delivery window), and the publishing service. Publishers
  never put contact details in a message; workers look them up.
- **The outbound queue** holds each notification until a delivery worker has handed it to a provider.
  Workers are idempotent on the notification's id. A notification a worker keeps failing on moves to
  the dead-letter queue, which team-messaging reads in working hours.

### Data classes

| Store | Class | Why |
|---|---|---|
| fan-out topic | confidential | account ids and order details of identifiable customers |
| outbound queue and its dead-letter queue | confidential | the same messages |

Neither module family in use takes a class (ADR 0011); the classes are stated here.

## How a notification is delivered

1. A service publishes on `tp-<env>-notify-fanout` (its role is granted `sns:Publish` on the topic in its
   own stack, from notify's `fanout_topic_arn` output, or by its application's pipeline).
2. SNS delivers the message to every subscription of the topic: notify's outbound queue, and email's
   digest queue (`docs/services/email.md`). Each subscription belongs to the stack that created it.
3. A delivery worker receives from the outbound queue, renders the template, and hands it to the
   provider. It deletes the message when the provider has accepted it.

Notify does not keep a history of what it sent; providers' delivery reports go to their own dashboards,
and email keeps its own records for digests and suppressions.

## Interfaces

| Output | Read by | What for |
|---|---|---|
| `fanout_topic_arn` | `email` (`module.notify.outputs.fanout_topic_arn`) | subscribes email's digest queue to the topic |
| `fanout_topic_arn` | publishers' pipelines | where to publish |
| `outbound_queue_url` | the delivery workers' pipeline | where to receive |

The topic is the interface (ADR 0014). email lists `<env>/notify` under `after`, so notify applies first.
A change that replaces the topic would delete every subscription to it, email's included, in another
team's state; a change to the topic keeps the same topic. `bin/planectl graph --readers <env>/notify`
lists the readers.

## Access

Notify's stack grants nothing to roles: the delivery workers' role and the publishers' grants are made by
their own pipelines and stacks. The queue policy (part of `outbound`) lets the topic deliver to the
outbound queue and nothing else. email's stack makes the equivalent policy for its digest queue.

## Settings

Neither stack has settings at the moment (`settings: {}` in both `stack.yaml`).

## Changing the stack

- **Adding a subscriber** is the subscriber's change, in its own stack, reading `fanout_topic_arn`. Notify
  does not create subscriptions for other services.
- **Moving prod off the v1 family** is planned with team-platform (ADR 0013): every address changes, and
  nothing may be recreated (ADR 0003). The topic and the queue hold messages in flight, and the topic's
  subscriptions belong to two stacks.
- **A plan of prod notify is read in full** before any apply. Prod is protected, and a replacement of the
  queue or the topic is refused without a waiver (`docs/runbooks/waivers.md`); a refusal is a reason to
  understand the plan, not to write one.
- **The fan-out topic is never renamed or replaced.** Publishers in several services hold its ARN.

## Cost and capacity

SNS publishes and SQS requests, both per message: a few million notifications a month in prod. The
outbound queue is usually near empty; a backlog means a provider is slow or the workers are down.

## History

- Notify began as one queue per notification kind; the fan-out topic replaced them when the third
  kind needed the same workers.
- The digest feature moved from notify's workers to email (`docs/services/email.md`, "History"), which
  made email the topic's second subscriber.
