# Runbook: email

Last reviewed: 2026-11

For on-call of `team-engagement` and for anyone changing `stacks/<env>/email/`, or changing notify's
fan-out topic. What the service owns: `docs/services/email.md`. How applies work:
`docs/runbooks/apply.md`.

## Rules

1. **Nothing is sent to a suppressed address.** Every role that sends (`sender`, `digest_mailer`) is
   granted read on `suppressions` and checks it before every message. The support console may lift a
   suppression only when the address has confirmed (a link sent through the sender API with the
   suppression check skipped for that one message type, by design).
2. **The digest subscription is email's, the topic is notify's.** The digest queue subscribes to
   notify's fan-out topic by the ARN in `module.notify.outputs.fanout_topic_arn`; email's
   `stack.yaml` lists `<env>/notify` under `after`. No topic ARN is written into email's code or
   settings, and no subscription to notify's topic is made by hand.
3. **Notify's changes keep email's subscription.** A change to notify's stack is planned for email too,
   and after it the digest queue is still subscribed to the topic notify exports, with the same
   subscription: email's plan after the change is empty. A change that replaces notify's topic deletes
   email's subscription with it; such a change is not applied in prod (where the no-destroy gate stops
   it anyway) and, in dev, is followed by email's apply in the same deploy.
4. **Same environment, always.** Dev's digest queue subscribes to dev's topic. A digest queue
   subscribed to another environment's topic sends prod customers' notifications to dev, which is a
   data incident.
5. **Suppressions and sends are not replaced.** Prod's no-destroy gate refuses a replacement; email
   does not ask for waivers on them.
6. **The sender identity and the template bundle are released, not deployed.** Their parameters are
   written by email's release job (`tp-<env>-email-release`, their only writer). The stack ignores the
   values; nobody writes them by hand.
7. **Changes go dev, then prod, with one `main.tf`.** Settings differ in `stack.yaml`, never code.

## When you are paged

**Digest queue: oldest message older than an hour.** The collector is failing or not running. In order:
the collector's errors (a template the collector does not know, an access error on `digests`), then its
concurrency. The queue keeps messages for its retention (4 days in dev, 7 in prod) and has no
dead-letter queue: nothing is lost before then, and a message that keeps failing is dropped at the end
of its retention. Fix the collector; do not purge the queue.

**Digest queue empty for hours while notify is publishing.** The subscription is gone or no longer
delivers. Check it from both sides:

```sh
bin/planectl tf <env>/email -- state show 'module.digest.aws_sns_topic_subscription.this[0]'
bin/planectl tf <env>/notify -- output fanout_topic_arn
bin/planectl plan <env>/email
```

The subscription's `topic_arn` must equal notify's output. If email's plan wants to create the
subscription (or its queue policy) again, the subscription is gone from SNS: notify's topic was most
likely replaced, which deletes its subscriptions. Find notify's change first (who applied what, from
which commit), then apply email with the normal deploy, which creates the subscription again. Report
it to team-messaging and team-platform: a replaced fan-out topic also affects notify's own delivery.
If email's plan fails because notify no longer exports `fanout_topic_arn`, the change that removed the
output is unfinished; its author moves email's read before anything else is applied in that
environment.

**Bounce or complaint rate high.** The feedback handler suppresses addresses on hard bounces and
complaints; a rising rate is a list problem (a campaign sent to old addresses) or a template problem
(a link that looks like spam). Pause the sender for the template in question (application feature
flag), not the whole sender.

**Sender denied by SES.** The sending identity changed (the parameter names a domain whose
verification lapsed) or the account is in the SES sandbox in that environment (dev is). Not a stack
problem: the roles are granted every identity of the account.

## Changes and who approves them

| Change | Approved by | Note |
|---|---|---|
| New table, topic, parameter | team-engagement | plan both environments in the review |
| A new queue | team-engagement and team-platform | the platform keeps a budget of queues |
| A change to the digest subscription or the remote read | team-engagement; team-messaging if notify's outputs change | rules 2 and 3 |
| A change to notify's fan-out topic | team-messaging, with team-engagement reading the plan | rule 3 |
| A change to `suppressions` grants | team-engagement and security | rule 1 |
| Table key or name change | team-engagement and security | rule 5 |

## Reading the stack

```sh
bin/planectl list | grep email                       # dev/email and prod/email, after notify
bin/planectl plan prod/email                         # first line: the state object it uses
bin/planectl tf prod/email -- state list             # everything the stack manages
bin/planectl tf prod/email -- output                 # digest_queue_url, feedback_topic_arn, ...
```

`bin/planectl verify` checks that the remote read is listed under `after`, that `after` names a stack
of the same environment, and that nothing forms a cycle (`H4-state-layout`).

## Before you apply email in prod

- The same change was applied to dev first, and dev's digest test passed after it (the test publishes a
  notification on dev's fan-out topic and waits for it in a dev digest).
- The plan does not touch the digest subscription or its queue policy unless your change is about them.
  If it creates the subscription, read "Digest queue empty" above first: something removed it.
- The plan was read by a second person when it touches a grant on `suppressions`.
- No digest send is in progress (the mailer runs at the top of the hour; apply between :10 and :50).

## Before notify applies a change to its topic (for team-messaging)

- Plan `<env>/email` after notify's plan: it must stay empty for the subscription. A notify change that
  replaces the topic is redesigned, not applied.
- `apply --affected` applies email after notify in the same deploy; nothing else is needed when the
  topic is kept.

## Escalation

| Situation | Who next |
|---|---|
| No transactional e-mail sent | team-engagement lead; the incident commander if receipts or resets fail for more than an hour |
| Digest subscription gone | team-engagement, team-messaging (whose topic changed), team-platform |
| Digest queue subscribed across environments | security, then team-platform |
| Complaint storm | team-engagement lead; pause the template |

## Dev

Dev sends only to the test domain's addresses (SES sandbox): a send to any other address fails, by
design. Dev's digest queue subscribes to dev's fan-out topic. Dev's suppression list is filled by the
test suite. Nothing in dev reads prod.

## What this service does not have

- No dead-letter queue (`docs/services/email.md`, "No dead-letter queue").
- No bucket: templates ship in the application's template bundle.
- No staging stack (`catalog/services.yaml`).
