# Service: email

| | |
|---|---|
| Owner | `team-engagement` (catalog: `catalog/services.yaml`) |
| Tier | 2: e-mail that is late or missing is a support problem, not a money or security one (receipts and password resets are resent on request) |
| Environments | dev, prod |
| Stacks | `stacks/dev/email/`, `stacks/prod/email/` (one `main.tf`, settings in `stack.yaml`) |
| Reads | `<env>/notify` (the fan-out topic), through `modules/remote/v1.0`; listed under `after` |
| Read by | nothing in this repository; other services call the sender API, and the applications read email's outputs at deploy time |
| On-call rules | `docs/runbooks/service-email.md` |

Email sends the company's e-mail and keeps it from going where it must not. It owns three things:

- **Transactional e-mail** other services ask for, one message at a time, through the sender API
  (receipts from checkout, password resets and verifications from identity, order updates).
- **Digests**: a daily or weekly e-mail that sums up the notifications a customer received, for customers
  who opted in.
- **The suppression list**: addresses nothing is sent to (hard bounces, complaints, unsubscribes), and
  the handling of the delivery feedback that fills it.

Email does not own notifications. Notify fans each customer notification out on its topic and delivers
it; email's digest queue is a second subscriber of that topic and only records what was sent for the
digest.

## What the stack owns

| Module call | Module | Resource | Name |
|---|---|---|---|
| `notify` | `remote/v1.0` | (a read of `<env>/notify`'s outputs) | n/a |
| `digest` | `queue/v2.1` | SQS queue (no dead-letter queue), subscribed to notify's fan-out topic, with the queue policy that lets the topic deliver | `tp-<env>-email-digest` |
| `digests` | `table/v2.0` | DynamoDB table, keys `account_id` (S), `period` (S) | `tp-<env>-email-digests` |
| `preferences` | `table/v2.0` | DynamoDB table, key `account_id` (S) | `tp-<env>-email-preferences` |
| `suppressions` | `table/v2.0` | DynamoDB table, key `address_hash` (S) | `tp-<env>-email-suppressions` |
| `sends` | `table/v2.0` | DynamoDB table, key `message_id` (S) | `tp-<env>-email-sends` |
| `feedback` | `topic/v2.0` | SNS topic | `tp-<env>-email-feedback` |
| `sender_identity` | `param/v2.0` | SSM parameter | `/tp/<env>/email/sender-identity` |
| `templates_version` | `param/v2.0` | SSM parameter | `/tp/<env>/email/templates-version` |
| `sender` | `role/v2.0` | IAM role, policy `send` | `tp-<env>-email-sender` |
| `digest_collector` | `role/v2.0` | IAM role, policies `queue`, `digests` | `tp-<env>-email-digest-collector` |
| `digest_mailer` | `role/v2.0` | IAM role, policy `send` | `tp-<env>-email-digest-mailer` |
| `feedback_handler` | `role/v2.0` | IAM role, policy `main` | `tp-<env>-email-feedback-handler` |
| `support` | `role/v2.0` | IAM role, policy `support` | `tp-<env>-email-support` |
| `release` | `role/v2.0` | IAM role, policy `release` | `tp-<env>-email-release` |

The SES identities (the verified sending domains) and their notification settings are SES
configuration made when a domain is verified, outside this repository. The roles that send are granted
`ses:SendEmail` and `ses:SendRawEmail` on the account's identities
(`arn:aws:ses:us-east-1:<account id>:identity/*`); the stack takes the account id from the fan-out
topic's ARN, since stacks declare no data sources.

### Data

- **digest** (queue): every message notify publishes on its fan-out topic, delivered raw (the message
  body as notify published it, no SNS envelope). The collector reads it.
- **digests**: one item per account and open digest period (`d#<date>` for daily, `w#<ISO week>` for
  weekly): the list of notifications collected (template, time, a short summary the template renders).
  The mailer deletes the item once the digest is sent.
- **preferences**: one item per account: `digest` (`off`, `daily`, `weekly`), `send_hour` (local),
  `locale`, `time_zone`. Absent item: no digest.
- **suppressions**: one item per suppressed address, keyed by the SHA-256 of the lower-cased address:
  `reason` (`bounce`, `complaint`, `unsubscribe`, `support`), `since`, and the `message_id` that caused
  it. The address itself is not stored.
- **sends**: one item per message sent: the provider's `message_id`, `template`, `account_id`,
  `requested_by` (the calling service), `sent_at`, and `state` (`sent`, `delivered`, `bounced`,
  `complained`) the feedback handler updates. Kept 13 months by the support console's monthly sweep
  (the table module has no time-to-live input).

### Data classes

| Store | Class | Why |
|---|---|---|
| `digest` queue | personal | notifications name the customer's account and orders |
| `digests` | personal | the same, collected |
| `preferences` | personal | tied to an account |
| `suppressions` | personal (pseudonymous) | hashed addresses |
| `sends` | personal | which customer received what, when |
| `sender-identity`, `templates-version` | internal | names and versions |

## Transactional e-mail, end to end

1. A service calls the sender API (`tp-<env>-email-sender`, an ECS service) with a template, the
   account, the address and the template's values.
2. The sender checks the address's hash against `suppressions`. A suppressed address is not sent to;
   the API answers `suppressed` and the caller decides (identity shows the customer a message).
3. It renders the template from the bundle named by `/tp/<env>/email/templates-version`, sends it from
   the identity named by `/tp/<env>/email/sender-identity`, and writes the `sends` item with the
   provider's message id.
4. SES later publishes delivery, bounce or complaint feedback for the message on
   `tp-<env>-email-feedback` (below).

## Digests, end to end

1. Notify publishes a customer notification on its fan-out topic (`tp-<env>-notify-fanout`). The topic
   delivers to each of its subscriptions: notify's own outbound queue, which notify's delivery workers
   read, and email's digest queue. The two subscriptions are independent: each is in its own stack's
   state, with its own settings.
2. The collector (`tp-<env>-email-digest-collector`, a Lambda function reading the queue) looks at the
   notification's template and account. If the template is digest-eligible and the account's
   preference is `daily` or `weekly`, it appends the notification to the account's open `digests` item;
   otherwise it deletes the message and does nothing else.
3. Every hour the mailer (`tp-<env>-email-digest-mailer`) queries the digests that are due (the
   account's `send_hour` has passed in its time zone, for a daily period that has ended or a weekly one),
   checks suppressions, renders and sends each digest, records the send, and deletes the digest item.

The collector changes nothing about how notify delivers. A notification that never reaches the digest
queue is missing from a digest; the customer received the notification itself through notify.

### No dead-letter queue

The digest queue has none (`dlq = null`). A message the collector fails on returns to the queue after
the visibility timeout and is retried until its retention ends, then dropped. The reasoning: a digest
entry is a convenience, the notification was delivered by notify, and a dead-letter queue would need an
owner to read and redrive it. On-call watches the age of the oldest message and the collector's error
rate instead (`docs/runbooks/service-email.md`).

### The subscription to notify's topic

The digest queue's subscription and its queue policy are email's resources, created by email's apply
with the topic ARN read from notify's outputs:

```hcl
module "notify" {
  source = "../../../modules/remote/v1.0"
  stack  = "${var.env}/notify"
}

module "digest" {
  source = "../../../modules/queue/v2.1"
  ...
  subscription = {
    topic_arn = module.notify.outputs.fanout_topic_arn
  }
}
```

and `stack.yaml` lists `<env>/notify` under `after`. What that implies:

- **Order.** `planectl apply --all` and `--affected` apply notify before email in each environment. A
  change to notify's stack directory makes email affected too (`docs/runbooks/apply.md`), so a deploy
  that changes notify plans and applies email after it.
- **The topic is notify's, the subscription is email's.** Notify's state holds the topic and notify's
  own subscription; email's state holds the digest subscription and the queue policy whose condition
  names the topic's ARN. Notify can change its own queue and subscription without email noticing.
- **A replaced topic breaks the subscription silently.** If notify's topic were deleted and created
  again, its ARN would be the same (same name, same account), but the digest subscription would be
  gone with the old topic: SNS deletes a topic's subscriptions with it. Email's state would still list
  the subscription, nothing would arrive in the digest queue, and email's next plan would show the
  subscription to be created again. Digests would miss every notification in between.
- **The output is the contract.** Email reads `fanout_topic_arn` from
  `<env>/notify/terraform.tfstate`. If notify stops exporting it, email's plan fails ("Unsupported
  attribute"): a change to notify's outputs and the change to email's read of them ship in the same
  deploy.
- **Same environment.** Dev's digest queue subscribes to dev's topic, prod's to prod's.

## Feedback, end to end

SES publishes a notification for each delivery, bounce and complaint on `tp-<env>-email-feedback`. The
feedback handler (`tp-<env>-email-feedback-handler`, a Lambda function subscribed to the topic by the
application's deploy) updates the `sends` item's state, and on a hard bounce or a complaint writes a
`suppressions` item. Soft bounces are retried by SES and only recorded.

## Access

| Role | May | On |
|---|---|---|
| `sender` | send e-mail | the account's SES identities |
| `sender` | get, batch get | `suppressions` |
| `sender` | put | `sends` |
| `sender` | get, put, update | `preferences` (the preference page goes through the sender API) |
| `sender` | read the parameters | `sender-identity`, `templates-version` |
| `digest_collector` | receive, delete, change visibility, read attributes | the `digest` queue |
| `digest_collector` | get, update | `digests` |
| `digest_collector` | get | `preferences` |
| `digest_mailer` | send e-mail | the account's SES identities |
| `digest_mailer` | query, scan, delete | `digests` |
| `digest_mailer` | get, batch get | `preferences`, `suppressions` |
| `digest_mailer` | put | `sends` |
| `digest_mailer` | read the parameters | `sender-identity`, `templates-version` |
| `feedback_handler` | put, update | `suppressions` |
| `feedback_handler` | get, update | `sends` |
| `support` | get, delete | `suppressions` |
| `support` | get | `sends` |
| `support` | get, update | `preferences` |
| `release` | read and write the parameters | `sender-identity`, `templates-version` |

No role of another service is granted email's tables; services reach email through the sender API.
Email is granted nothing of notify's: the topic delivers to the queue through the queue policy.

## Settings

| Setting | dev | prod | What |
|---|---|---|---|
| `digest_visibility_timeout` | `60` | `120` | seconds a received digest message stays invisible (the collector's timeout, with margin) |
| `digest_retention_seconds` | `345600` (4 days) | `604800` (7 days) | how long an unprocessed message is kept: a weekly digest's worth in prod |

## Changing the stack

- **The subscription stays one.** One digest subscription per environment, created by this stack. A
  second subscriber for a new feature is a new queue in email's stack (and a queue counts against the
  platform's queue budget; ask team-platform first), never a subscription created by hand.
- **A change to notify's topic** is notify's change, but email's digest stops when the topic is
  replaced. Notify's reviewers include team-engagement when a plan of notify touches the topic.
- **Table keys** are permanent in practice: a key change replaces the table, which prod's no-destroy
  gate refuses (ADR 0003). Losing `suppressions` would send to addresses that bounced or complained,
  which harms the sending domain's reputation for every e-mail the company sends.
- **A new template** is application code (the template bundle), released by the release job; nothing in
  this repository changes.
- **Moving off the remote read** (say, notify's topic ARN published as a parameter) is a change in both
  stacks: export first, move email, then drop the `after` entry. Removing `after` while the remote
  module is still called fails `H4-state-layout`.

## Cost and capacity

The digest queue receives every notification notify publishes, most of which the collector discards;
SQS requests are the bulk of the service's cost after SES's per-message price. `sends` takes a write
per message and an update per feedback notification; `suppressions` is read on every send and is
small. On-demand tables.

## History

- Digests used to be built by notify's delivery workers from their own logs. They moved to email when
  email got its own team, and the digest queue became email's first read of another stack.
- The suppression list was a CSV the support team kept and the sender loaded at start. A complaint
  storm after a migration of the sending domain made it a table, written by the feedback handler.
