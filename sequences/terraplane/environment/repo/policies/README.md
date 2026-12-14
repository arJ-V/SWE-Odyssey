# Policies

The policy gate (ADR 0005): conftest evaluates every `*.rego` file here, package `main`, on the JSON of
every plan `planectl` makes, with three data documents: the service catalog (`data.catalog.services`),
the environments (`data.catalog.environments`) and the stack being planned (`data.stack`, its `env` and
`service`). `planectl apply` refuses a plan that fails a rule; `planectl verify` lists the failures with
the rule id, the stack and the resource address.

Rules judge what a plan creates or updates (`lib/plan.rego`, `planned`): a resource the plan leaves alone
is not judged again, so a new rule does not fail stacks that already run, only the next change to what it
covers. Deletions are the no-destroy gate's (ADR 0003), not a policy's.

## Rules

| Rule | File | Fails when a planned resource ... |
|---|---|---|
| `TAG-001` | `tags.rego` | takes tags and lacks `env`, `service` or `owner` |
| `TAG-002` | `tags.rego` | has an `env`, `service` or `owner` tag other than the stack's environment, the stack's service, the catalog's owner |
| `NAME-001` | `naming.rego` | is a bucket, queue, topic, table or role whose name does not start with `tp-` |
| `S3-PAB-001` | `s3.rego` | is a bucket without a public access block blocking all four settings |
| `S3-LIFE-001` | `lifecycle.rego` | is a bucket without a lifecycle that has an enabled rule (a lifecycle configuration pointing at it, or inline rules on a v1 bucket) |
| `S3-LIFE-002` | `lifecycle.rego` | is a lifecycle configuration with no enabled rule that aborts incomplete multipart uploads across the whole bucket |
| `SQS-SSE-001` | `sqs.rego` | is a queue encrypted with neither SQS-managed keys nor a KMS key |
| `SQS-DLQ-001` | `dlq.rego` | is a queue of a tier 0 or tier 1 service with no redrive policy, and is not itself a dead-letter queue |
| `SNS-SSE-001` | `sns.rego` | is a topic classed confidential or restricted with no KMS key |
| `SSM-NAME-001` | `ssm.rego` | is a parameter not under `/tp/<env>/<service>/` of its stack, or with a part below that which is not lowercase words joined by hyphens |
| `SSM-SEC-001` | `ssm.rego` | is a parameter classed confidential or restricted that is not a SecureString |
| `IAM-001` | `iam.rego` | is a policy with a statement allowing `*` or `<service>:*` on `*` |
| `IAM-002` | `passrole.rego` | is a policy allowing `iam:PassRole` on anything but named roles (`*`, a pattern, not a role ARN) |
| `IAM-003` | `passrole.rego` | is a policy allowing `iam:PassRole` on a house role (`tp-...`) of another environment |
| `KMS-ROT-001` | `kms.rego` | is a symmetric KMS key without automatic rotation, or rotating less often than once a year |
| `DATA-001` | `data_class.rego` | has a `data-class` tag that is not one of the four classes |
| `DATA-002` | `data_class.rego` | is a store classed restricted that is not encrypted with a customer-managed key |

No rule names an environment or a service. What differs between services comes from the catalog (the
tier for `SQS-DLQ-001`, the owner for `TAG-002`) and from the stack (`env` and `service` for `TAG-002`,
`SSM-NAME-001`, `IAM-003`).

## Data classes

A store says what it holds with a `data-class` tag. The house modules that take a `data_class` input
(`topic/v2.1`, `param/v2.1`, `ssm-tree/v1.0`) add it to the context's tags and protect the store as its
class asks; the gate checks the result whatever made it.

| Class | Holds | Topics | Parameters | Any store |
|---|---|---|---|---|
| `public` | what is published anyway: catalog data on the site, documentation | | | |
| `internal` | operational data with no customer in it: resource names, counts, ids of our own objects, release markers | | | |
| `confidential` | data about a customer or a payment: account ids, e-mail addresses, orders, amounts, risk decisions | encrypted (`SNS-SSE-001`) | SecureString (`SSM-SEC-001`) | |
| `restricted` | data whose leak is reportable: card data, credentials, personal documents | encrypted (`SNS-SSE-001`) | SecureString (`SSM-SEC-001`) | on a customer-managed key (`DATA-002`) |

Service pages describe what a store holds in their own words ("personal", "financial", "commercial");
the class is the row of this table those words fall in, and personal or financial data is at least
confidential.

A store without the tag is not judged by these rules: the tag arrives with the module versions that
take a class, and a store is classed when its caller moves to one. Classify by the most sensitive field
a message or value can carry, not the usual one. When in doubt between two classes, take the higher; a
class can be lowered later in a reviewed change.

`DATA-002` asks for a customer-managed key because an AWS-managed key (`alias/aws/sns`, `alias/aws/ssm`,
`alias/aws/s3`) has a policy nobody can change: every principal of the account that the service lets
read the store can decrypt it, and access cannot be narrowed by the key. For a topic, parameter or queue
the key is the resource's own key attribute; for a table, its server-side encryption key; for a bucket,
the default encryption of its encryption configuration. A key known only after apply (a key the stack
looks up or creates) counts as customer-managed when the configuration sets it.

## Why each newer rule exists

- **Lifecycle** (`S3-LIFE-001`, `S3-LIFE-002`): the parts of a multipart upload that never completes are
  stored and billed but invisible to anyone listing the bucket; only a lifecycle rule removes them. A
  bucket without any lifecycle also has nobody deciding how long its objects live. `bucket/v2.0` and
  later always manage a lifecycle configuration with the abort rule.
- **Dead-letter queues for paged services** (`SQS-DLQ-001`): a message the consumer keeps failing on is
  otherwise received again until its retention ends, and in a FIFO queue it holds back its whole group.
  Tier 0 and 1 services page their owners at any hour; a dead-letter queue turns a poison message into
  an alarm on a queue instead of a stalled consumer. Tier 2 services decide for themselves, and their
  service page says why when a queue has none.
- **PassRole** (`IAM-002`, `IAM-003`): passing a role hands everything that role may do to a task or a
  function the passer controls. A wildcard makes the passer as powerful as the most powerful role the
  pattern matches, now or later. `role/v2.0` cannot add conditions, so the role ARNs are the limit.
- **KMS rotation** (`KMS-ROT-001`): rotation keeps old key material for decryption and encrypts new data
  with new material; it costs nothing for the services that use the key and limits what one leaked
  version of the material exposes.
- **Topic encryption** (`SNS-SSE-001`): SNS keeps a message until every subscriber has it, and keeps
  retrying a subscriber that is down; confidential messages are at rest meanwhile.
- **Parameter names** (`SSM-NAME-001`): grants on parameters are written on the service's prefix (a tree's
  path, `arn:...:parameter/tp/<env>/<service>/...`). A parameter outside its service's prefix is either
  unreadable by the service's roles or readable by another service's.

## Writing a rule

- One file per subject, `package main`, `import rego.v1`. Helpers are named after the file
  (`lifecycle_...`, `dlq_...`): every file shares the package, so two helpers with the same name in
  different files are one rule.
- Read the plan through `lib/plan.rego` (`planned`, `after`, `unknown`, `known_tag`,
  `bucket_sub_resources`) and the catalog through `lib/catalog.rego`; data classes are in
  `lib/classes.rego`.
- Decide what an unknown value means. A value known only after apply is not a failure unless the rule is
  about the configuration itself (an encryption key the configuration does not set at all is the
  service's default).
- A rule id is `<SUBJECT>-<NNN>` and appears as a string literal in the rule's `result`. Every id has at
  least one test in `tests/` that fails on a bad plan, and one that passes on what the house modules
  plan: `bin/planectl verify` refuses a rule id no test mentions (`H2-policy`) and runs `conftest verify`.
- A test builds the plan JSON it needs (resource changes, and the configuration when the rule reads
  references) and sets `data.stack` and `data.catalog` with `with`. Keep the shapes OpenTofu really
  plans: `tofu show -json` of a plan with the resource is the reference.

## Running them

```sh
bin/planectl verify --static                              # rule ids with tests, conftest verify; no AWS
conftest verify --policy policies                         # the tests alone
bin/planectl plan <env>/<service> --json-out /tmp/plan.json
bin/planectl policy-check <env>/<service> --plan-json /tmp/plan.json
```

`policy-check` passes the same data documents as `apply`; planectl writes them next to its plans
(`inputs/<env>-<service>.policy-data.json` in its work directory under `~/.cache/planectl/`), which is
the document to pass to `conftest test --data` when running conftest by hand.
