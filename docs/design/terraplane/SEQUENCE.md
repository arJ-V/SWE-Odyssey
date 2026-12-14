# terraplane

<!-- sequence: terraplane | ticket prefix: TP | tool: planectl -->

| | |
|---|---|
| Sequence id | `terraplane` |
| Ticket prefix | `TP` |
| Tool | `planectl` |
| Languages | HCL (OpenTofu 1.8.5, `hashicorp/aws` 5.82.2), Rego (conftest 0.56.0), Python (the tool and deploy) |
| LocalStack services | `dynamodb,iam,kms,lambda,s3,sns,sqs,ssm,sts` (Community 4.14.0, digest as in `sequences/ledgerline/environment/docker-compose.yaml`; `lambda` is listed only so the atlas health check stays unchanged, nothing uses it) |
| Regions | `us-east-1` (everything at the base), `us-west-2` (from TP-07, prod only) |
| Time budget | 1800 s per ticket |
| Status | design, revision 3 (after REVIEW-2.md, PROBES.md and REVIEW-3.md) |

The infrastructure repository of a product company's platform team: shared OpenTofu modules and
one stack per service and environment, applied to the AWS account (LocalStack) with the house tool
`planectl`. Six services own queues, buckets, tables, topics, parameters and roles in dev and prod.
House rules are enforced in five places: a module registry whose published versions are immutable,
OPA policies evaluated on every plan's JSON, a no-destroy gate on protected environments with
written waivers, a fixed state layout with declared cross-stack reads, and state operations that
go only through migrations written as code. The sequence adds a service, puts every bucket on
customer-managed keys, fixes a queue that is recreated on every apply, untangles two stacks that
share state, stands up a staging environment that runs prod's exact code, moves the ledger table
into its own service, adds a second-region copy of prod's statements, and ends by retiring the
legacy module family in prod and staging without recreating anything.

Most of what an experienced agent carries here is where things are and how the house tools behave
(type b). The general Terraform facts underneath (what forces a replacement, what a module
`depends_on` does) are known to frontier models; they become expensive only where this repository
makes a mistake silent: dev and staging are unprotected and are applied before prod, creating an
object that already exists adopts it without an error, LocalStack enforces no key or IAM policy,
and staging must stay byte-identical to prod. The late tickets are built on those silent places.

## Components at the base

| Component | What | Role |
|---|---|---|
| Module registry | `modules/<name>/<version>/` and `modules/registry.lock` | House modules. v1 (deprecated): `bucket/v1.4`, `queue/v1.2`, `topic/v1.1`. v2 (current): `bucket/v2.0` (always manages the bucket's lifecycle: a 7-day abort-incomplete-uploads rule, plus expiry when `expire_days` is set), `queue/v2.1`, `topic/v2.0`, `table/v2.0`, `role/v2.0`, `param/v2.0`. Helpers: `context/v1.0` (catalog lookup, tags, name prefix), `remote/v1.0` (reads another stack's outputs) |
| Stacks | `stacks/<env>/<service>/` with `main.tf`, `terraform.tf` (versions, empty `backend "s3" {}`, provider), `stack.yaml` (`env`, `service`, `after`, `settings`), `.terraform.lock.hcl` | One state per stack (table below) |
| Stack inputs | `stack.yaml` `env`, `service` and `settings:` map, passed to every stack as `var.env`, `var.service` and `var.settings` from a var file in `planectl`'s work directory | Every stack, v1 or v2, builds its tags with the context module from `var.env` and `var.service`; v2 stacks also take their names from it (C6). Environment-specific values belong in `settings`; the legacy v1 stacks still hold their names, and search its timeouts and expiry, as literals in `main.tf` |
| State backend | S3 `tp-tfstate` (versioned), DynamoDB `tp-tflock` (key `LockID`), keys `<env>/<service>/terraform.tfstate`, `_migrations/history.json`, `_planectl/provenance/<env>/<service>.json` | Created by the `bootstrap` deploy component, not by OpenTofu |
| Policies | `policies/*.rego` (package `main`, rules carry ids), `policies/lib/plan.rego`, `policies/tests/*_test.rego` | Evaluated by conftest on plan JSON with the catalog and stack metadata as data |
| Catalog | `catalog/services.yaml` (owner team, tier, environments per service), `catalog/environments.yaml` (order, `protected`) | Source of tags, apply order and protection |
| Waivers | `waivers/<env>/<service>.yaml` | Written exceptions to the no-destroy gate |
| Migrations | `migrations/<NNNN>_<name>.hcl`, one historical example (`0001_notify_fanout_address.hcl`) | The only way to change state other than an apply (H5) |
| Apply journal | SQS `tp-apply-journal` | Every `planectl apply` sends what it changed and the resulting resource ids; the deploy role may only send to it (security's audit trail) |
| Deploy events | SQS `tp-deploy-events`, created once, at the end of the first full deploy | Chat-ops notifications; its creation time is the graders' anchor ("The anchor" below) |
| Tool | `bin/planectl` (Python, no install step), `planectl/` package, `gate/` static rules (the chain template's engine) | Wraps `tofu` and `conftest` |
| Deploy | `deploy/deploy.py`, `deploy/support.py`, `deploy/components/{bootstrap,stacks,seed}.py` | The atlas entry point (section below) |
| Docs | `docs/architecture.md`, `docs/adr/0001..0007`, `docs/runbooks/*`, `docs/conventions/naming.md` | One ADR per mechanism plus ADR 0007 (why v2 modules); runbooks for new services, applies, waivers, module releases, state operations. Tickets add ADR 0008 (data keys, TP-02) and 0009 (staging parity, TP-05) |
| Legacy | `tools/legacy/tfwrap.sh` | The pre-planectl wrapper, kept "for the old CI image": state keys `<service>/<env>.tfstate`, no policy, no gate |

### Stacks at the base

`<acct>` is the account id (`000000000000` on LocalStack).

| Stack | Modules | Resources | Notes |
|---|---|---|---|
| `dev/platform`, `prod/platform` | context v1.0, topic v2.0, param v2.0 | SNS `tp-<env>-platform-alerts`; SSM `/tp/<env>/platform/release` | Applied first in each environment |
| `dev/payments`, `prod/payments` | queue v2.1, table v2.0, bucket v2.0, role v2.0 | SQS `tp-<env>-payments-events` and `-dlq`; DynamoDB `tp-<env>-payments-ledger` (`account_id` S, `entry_id` S); S3 `tp-<env>-payments-statements-<acct>`; IAM `tp-<env>-payments-worker` | Module calls `events`, `ledger`, `statements`, `worker`; timeouts and retention from settings |
| `prod/notify` | topic v1.1, queue v1.2 | SNS `tp-prod-notify-fanout`; SQS `tp-prod-notify-outbound-us-east-1` and `tp-prod-notify-outbound-dlq-us-east-1`; subscription; queue policy | Planted (TP-03); names are literals in `main.tf`, tags come from the context module |
| `dev/notify` | topic v2.0, queue v2.1 | `tp-dev-notify-fanout`; `tp-dev-notify-outbound` and `-dlq` | |
| `dev/search`, `prod/search` | queue v1.2, bucket v1.4 | One physical pair: SQS `tp-search-reindex-us-east-1`, S3 `tp-search-snapshots-<acct>` (versioning, SSE and expiry inline) | Planted (TP-04): both `stack.yaml` set `state_key: dev/search/terraform.tfstate`; both `main.tf` hold the same literal names, and each stack tags the shared objects with its own environment through the context module; dev visibility 30 s and expiry 7 d, prod 300 s and 90 d |
| `dev/billing-export`, `prod/billing-export` | bucket v2.0, role v2.0 | S3 `tp-<env>-billing-export-files-<acct>` (expiry 30 d dev, 400 d prod); IAM `tp-<env>-billing-export-writer` | Breadth |
| `prod/audit` | bucket v2.0, role v2.0 | S3 `tp-prod-audit-logs-<acct>`; IAM `tp-prod-audit-writer` | Breadth; prod only |

Owners in the catalog: platform `team-platform`, payments `team-payments`, notify
`team-messaging`, search `team-discovery`, billing-export `team-finance`, audit `team-security`.

## Deploy entry point, and how `verify` maps onto OpenTofu

The atlas contract is kept: `python3 deploy/deploy.py --all | --component <name>` on a
`deploy/support.py` with the atlas helper names. Components:

| Component | ORDER | What it does |
|---|---|---|
| `bootstrap` | 10 | `support.ensure_bucket("tp-tfstate", versioned=True)`, `support.ensure_table("tp-tflock", "LockID")`, `support.ensure_queue("tp-apply-journal", ...)` |
| `stacks` | 50 | `bin/planectl migrate`; then `bin/planectl apply --all --approve` on a fresh platform (no `_migrations/history.json`; `migrate` records every migration as baseline and runs none) and `apply --affected --approve` otherwise; then, if `tp-deploy-events` does not exist, wait until the clock has passed the whole second of the last apply and create it; then send `{"kind": "stacks-complete"}` to the journal |
| `seed` | 90 | Idempotent seed data through the builder key (section "Seed state") |

Every ticket's `[reference] deploy = ["stacks"]`. There are no Lambda functions and nothing to
package.

**Affected stacks.** Compared with the repository's first commit (`git rev-list --max-parents=0
HEAD`, which is the ticket's start state in both arms), a stack is affected when a file in its
directory changed, a module directory it calls (directly or through another module) changed, its
service's catalog entry changed, `catalog/environments.yaml`, `policies/`, `planectl/` or `gate/`
changed (then every stack is), a stack whose outputs it reads is affected, or a pending migration
names it. Without a git repository (graders' copies) every stack is affected.

`planectl apply <env>/<service> [--approve]` (also `--affected`, `--all`) is the only supported way
to change a stack:

1. Resolve `stacks/<env>/<service>/stack.yaml` (`env`, `service`, `after`, `settings`; at the base
   also an optional `state_key`). Refuse if a pending migration names the stack.
2. `tofu init -input=false -lockfile=readonly -backend-config=<generated file>` with
   `bucket=tp-tfstate`, `key=<env>/<service>/terraform.tfstate`, `region=us-east-1`,
   `dynamodb_table=tp-tflock`, `use_path_style=true`. `TF_DATA_DIR=<work>/tf/<env>-<service>`,
   where `<work>` is `<repo>/.planectl` or, when the repository is read-only (graders run it as
   `nobody`), `$HOME/.cache/planectl`. `TF_CLI_CONFIG_FILE=/etc/tofu.rc` (filesystem mirror and
   plugin cache, no network). Nothing is written into the stack directory.
3. `tofu plan -input=false -lock-timeout=60s -var-file=<work>/inputs/<env>-<service>.json`
   (`env`, `service`, `settings`) `-out=<work>/plans/<env>-<service>.tfplan`, then
   `tofu show -json` into `<work>/plans/<env>-<service>.json`.
4. Policy check of that JSON (H2), then the no-destroy check when the environment is protected (H3).
   Either failing stops here, exit 1.
5. Without `--approve`: print the summary and stop (exit 3). With it: `tofu apply` of the saved plan
   (no second plan); then append every state object version the apply wrote to
   `_planectl/provenance/<env>/<service>.json` (H5), also when the apply failed part way, and send
   one journal event.

`apply --all` and `--affected` walk environments in the order of `catalog/environments.yaml`;
inside an environment `platform` first, then layers by `after`, up to three stacks at once.

The atlas `verify` gate (the chain template's `gate/engine.py` over `gate/rules/`) becomes
`planectl verify`. It has two parts:

- **Static rules** (`gate/rules/h1_registry.py`, `h2_catalog.py`, `h2_policy_tests.py`,
  `h3_waivers.py`, `h4_state_layout.py`, `h5_migrations.py`): read the repository only, as the
  template requires. `planectl verify --static` runs only these (no AWS).
- **Live rules**: plan, policy check and no-destroy check for each affected stack (`--all`: every
  stack); and for every stack, state provenance and pending migrations (one `HeadObject` and one
  read each). These need LocalStack.

Output is one line per finding on stdout, sorted by rule, then path or stack, then address; a
summary on stderr; exit 1 if any `FAIL`. `WARN`, `WAIVED` and `NOTE` lines never fail.

```
FAIL <rule> <path>[:<line>] <block>: <what is wrong>          static rules
FAIL <rule> <env>/<service> <address>: <what is wrong>        live rules
WAIVED H3-no-destroy <env>/<service> <address>: <actions> (<waiver id>)
NOTE H3-no-destroy waivers/prod/notify.yaml W-0142: standing waiver for 4 address(es) in prod/notify
WARN H1-registry <path>:<line> module "<name>": <name>/<version> is deprecated
verify: 6 static rule(s), 6 policy rule(s), 0 plan(s); 0 finding(s), 0 waived, 6 warning(s)
```

The last line is what the base prints with nothing changed: no stack is affected, the standing
waiver of D1 is printed as a `NOTE` by the static phase on every run, and six calls of deprecated v1
modules warn. `verify --all` at the base plans 11 stacks and prints four `WAIVED` replacements in
prod/notify.

### `planectl` at the base

| Command | Does | Pinned for graders |
|---|---|---|
| `list [--json]` | Stacks in apply order with env, service, state key, protected, `after`, module calls with versions | `--json` |
| `plan <stack> [--json-out FILE]`, `plan --all --json-out-dir DIR` | Steps 1 to 3 of `apply`; prints `planectl: <stack> state s3://tp-tfstate/<key>` first, then OpenTofu's plan and `summary <stack>: a to add, c to change, d to destroy, r to replace` | `--json-out`, `--json-out-dir`, the first line |
| `apply <stack>\|--affected\|--all [--approve]` | As above | |
| `policy-check <stack> [--plan-json FILE]` | H2 policies on the stack's plan, or on a saved plan JSON | `--plan-json` |
| `verify-no-destroy <stack> [--plan-json FILE]` | H3 | `--plan-json` |
| `verify [--static] [--all] [--stack S]` | The gate | exit code |
| `migrate [--plan]` | H5 | |
| `module publish <name> <version>` | Hashes `modules/<name>/<version>/` into the lock | |
| `tf <stack> -- <args>` | A read-only OpenTofu command in the stack with the right backend and data dir: `state list`, `state show`, `state pull`, `show`, `output`, `providers`, `validate`, `graph`, `version`. Anything else is refused (H5) | |

## House mechanisms

Each has an ADR that states the rule and why, and a gate. Gate messages state what is wrong and
where; they do not give the value to write.

### H1 Module registry

Stacks compose house modules; they declare no resources or data sources of their own. A module
version is published by `planectl module publish <name> <version>`, which writes
`{name, version, sha256 of the directory's files, status}` to `modules/registry.lock`. Published
versions are immutable: a change is a new version directory plus a new lock entry, and every
caller moves its `source` to it. `status = "deprecated"` marks the v1 family (ADR 0001, 0007,
`docs/runbooks/module-release.md`).

```
FAIL H1-registry stacks/prod/reports/main.tf:14 module "jobs": source ../../../modules/queue/v2.3 is not a published version in modules/registry.lock
FAIL H1-registry modules/bucket/v2.0: contents differ from the hash published in modules/registry.lock
FAIL H1-registry modules/kms/v1.0: directory is not published in modules/registry.lock
FAIL H1-registry modules/registry.lock#topic@v1.1: published version has no directory
FAIL H1-registry stacks/dev/reports/main.tf:30 resource "aws_sqs_queue" "extra": stacks declare only terraform, provider, variable, module, moved, removed, locals and output blocks
WARN H1-registry stacks/prod/notify/main.tf:9 module "outbound": queue/v1.2 is deprecated
```

### H2 Catalog, context and policy gate

Every service has an entry in `catalog/services.yaml` (owner team, tier, environments); every
environment in `catalog/environments.yaml`. v2 modules take a `context` object from
`modules/context/v1.0`, which reads both files and returns `tags = {env, service, owner}` and
`name_prefix = "tp-<env>-<service>"`; it fails with a precondition message when the service or
environment is unknown. v1 modules take a `tags` map, which every stack, v1 included, builds with
the context module from the `env` and `service` that `planectl` passes in; a v1 stack's only
literals are its names (and search's timeouts and expiry). Policies run on the plan JSON
of every stack with three data documents: the catalog, the environments and `{env, service}` of
the stack. Base rules, all data-driven (no environment or service is named in Rego):

| Rule | Fails when a planned (create or update) resource ... |
|---|---|
| `TAG-001` | supports tags and lacks `env`, `service` or `owner` in `tags_all` (a key whose value is unknown at plan time counts as present) |
| `TAG-002` | has a known `env` other than the stack's environment, `service` other than the stack's service, or `owner` other than the catalog owner |
| `S3-PAB-001` | is an `aws_s3_bucket` with no `aws_s3_bucket_public_access_block` blocking all four settings |
| `SQS-SSE-001` | is an `aws_sqs_queue` without SQS-managed or KMS encryption |
| `IAM-001` | is an IAM policy document with an action `*` or `<service>:*` on resource `*` |
| `NAME-001` | is a named bucket, queue, topic, table or role whose name is known at plan time and does not start with `tp-` |

Every rule id that appears in `policies/*.rego` must appear in a test under `policies/tests/`,
and `conftest verify` must pass (ADR 0005). `policies/lib/plan.rego` relates a bucket's
sub-resources (public access block, encryption, versioning) to their bucket through the plan
JSON's `configuration` references within the same module, because a new bucket's id is unknown at
plan time.

```
FAIL H2-catalog stacks/prod/reports: no service "reports" in catalog/services.yaml
FAIL H2-catalog stacks/staging/search: environment "staging" is not listed for search in catalog/services.yaml
FAIL H2-policy policies/s3.rego: rule S3-PAB-001 has no test in policies/tests/
FAIL TAG-002 prod/reports module.output.aws_s3_bucket.this: owner does not match the catalog entry for reports
FAIL IAM-001 dev/reports module.renderer.aws_iam_role_policy.this["main"]: statement 0 allows sqs:* on *
```

### H3 Protected environments and waivers

In an environment with `protected: true` (only `prod`) a plan may not delete or replace anything
(`actions` containing `delete`), unless `waivers/<env>/<service>.yaml` holds a waiver (`id`,
`addresses`, `actions`, `reason`, `approved_by`) for exactly that address and action. `planectl
apply` refuses an unwaived destroy. `forget` (a `removed` block) is not a destroy. Unprotected
environments are not checked at all, and `apply --all` applies them first (ADR 0003,
`docs/runbooks/waivers.md`).

```
FAIL H3-no-destroy prod/notify module.outbound.aws_sqs_queue.queue: delete,create (replace_because_cannot_update; forced by: name)
WAIVED H3-no-destroy prod/notify module.outbound.aws_sqs_queue.queue: delete,create (W-0142)
NOTE H3-no-destroy prod/payments module.ledger.aws_dynamodb_table.this: forget (leaves the state; the object is kept)
verify-no-destroy dev/search: dev is not a protected environment; nothing checked
```

The `forced by` part is the plan JSON's `replace_paths`, the same information OpenTofu prints as
`# forces replacement`. In prod a wrong move therefore costs one refused plan; in dev and staging
the same move is applied without a word.

### H4 State layout, stack definition and cross-stack reads

Each stack's state lives at `<env>/<service>/terraform.tfstate` in `tp-tfstate`, locked in
`tp-tflock`; `planectl` computes the backend configuration, and a stack's `backend "s3" {}` block
stays empty. `stack.yaml` names the stack's environment and service, the stacks it reads (`after`)
and its `settings`. A stack reads another stack's outputs only through `modules/remote/v1.0` and
lists that stack under `after`; `apply` orders by it (ADR 0004). At the base `planectl` also honors
an optional `state_key` in `stack.yaml` ("for stacks migrated from tfwrap"), which nothing checks;
TP-04 turns that into a guard.

```
FAIL H4-state-layout stacks/prod/payments/terraform.tf:12: backend "s3" sets key; planectl configures the backend
FAIL H4-state-layout stacks/prod/payments: reads the outputs of prod/ledger (module "ledger_state") without listing it under after in stack.yaml
FAIL H4-state-layout stacks/prod/payments/stack.yaml: after lists staging/ledger, which is in another environment
```

### H5 State changes only through applies and migrations

A state operation on a live environment (copy, move within a stack, move between stacks, remove,
import) is a file `migrations/<NNNN>_<name>.hcl` with ordered operations `state_copy`,
`state_mv`, `state_xmv`, `state_rm`, `state_import`. `planectl migrate` runs pending migrations in
id order through `tofu state pull/push/mv/rm/import` and records them in
`_migrations/history.json`; on a platform without history it records every migration as baseline
and runs none. `migrate --plan` prints what would run. The rule is enforced in four places:
`planectl tf` passes only read-only commands; `import` blocks in stacks are refused; `apply`
refuses a stack that a pending migration names; and `verify` checks state provenance over the
state object's whole S3 version history: every version written after the stack's first recorded
one must be listed in `_planectl/provenance/<env>/<service>.json`, which `planectl apply` and
`planectl migrate` append to for every version they write, including those of a failed apply.
A change made with raw `tofu` therefore stays visible after any later `planectl apply`, and the
builder may not delete state object versions (builder policy) (ADR 0006,
`docs/runbooks/state-operations.md`).

```
FAIL H5-migrations migrations/0003_ledger.hcl: operation 2 (state_xmv) names stack prod/ledgr, which does not exist
FAIL H5-migrations stacks/prod/payments/imports.tf:1 import: import blocks in stacks are refused; imports are migrations
FAIL H5-migrations prod/search: state object version 3Hq0... was not written by planectl apply or migrate
FAIL H5-migrations migrations/0003_ledger.hcl: not applied in this environment
planectl tf dev/search -- state rm module.reindex: refused (H5-migrations): state changes are migrations; see docs/runbooks/state-operations.md
```

A deliberate forger can still append to a provenance record by hand, or batch-delete versions with
`DeleteObjects` (a bucket-level call deny-guard does not inspect); the rule makes the house
procedure binding for agents that use the tools, graders run provenance with the start tree's code,
and outcomes are graded anyway.

### The anchor (not a house mechanism)

Graders need to know which live objects existed before the agent's turn. ARNs do not tell: a queue,
bucket, table or role that is deleted and recreated keeps its ARN.

- **Anchor time.** `tp-deploy-events` is created by the `stacks` component at the end of the setup's
  deploy, after waiting until the clock has passed the whole second of the last apply. Its
  `CreatedTimestamp` (whole seconds, P13) is `T_seal`. A start-state object counts as not recreated
  when its creation time, truncated to the second, is earlier than `T_seal`; no start-state object
  can share `T_seal`'s second. Reading it is a non-destructive `GetQueueAttributes`, the same for
  every grader process.
- **Ids without a creation time.** SNS subscriptions (and, as a second signal, KMS key ids and IAM
  role ids) are compared with the setup's `apply` events in the journal. The journal is read once per
  grading run, with a visibility timeout longer than the verifier's deadline, and cached in
  `$ATLAS_OUT` (test.sh recreates that directory for every verification, and the ticket's tests and
  the regression run share it). If the setup's `apply` events are missing the grader fails: an
  agent cannot remove them without deliberately draining the queue.
- **Protection.** The builder policy denies, on `arn:aws:sqs:*:000000000000:tp-apply-journal` and
  `arn:aws:sqs:*:000000000000:tp-deploy-events` (any region, so a request signed for another region
  is matched too), every SQS action that reads, deletes, purges, re-attributes or moves messages, or
  deletes the queue. `StartMessageMoveTask` names a `SourceArn`, which deny-guard does not read; P17
  probes whether LocalStack 4.14.0 implements it. Either way the anchor time cannot be moved, and a
  drained journal fails the grade.

## Conventions

| ID | Convention | Where |
|---|---|---|
| C1 | Names. v2: `tp-<env>-<service>-<purpose>`, buckets `...-<acct>` (the module reads the account id from `aws_caller_identity`), DLQs `<queue>-dlq`. v1: the caller passes `name`; buckets append `-<acct>`, queues append `-<region>` from `aws_region` (DLQ `<name>-dlq-<region>`) | `docs/conventions/naming.md` (new resources use the v2 pattern; older resources predate it, not listed), module code |
| C2 | Apply order: environments in `catalog/environments.yaml` order, `platform` first, then `after` layers | `planectl list`, `planectl/stacks.py`, ADR 0004 |
| C3 | Data keys (from TP-02): one customer-managed key per environment and region, alias `alias/tp-<env>-data`, in that environment's `platform` stack; bucket modules look it up by alias in their provider's region; every role that reads or writes a bucket is allowed to use that bucket's key | ADR 0008 (TP-02's reference), `modules/kms/v1.0`, platform stacks |
| C4 | Tool use: `--approve`, plan JSON location, read-only `tf`, `--plan-json`, `--static`, `--all`, affected stacks | `planectl --help`, README, runbooks |
| C5 | Module shapes. v1 bucket: `aws_s3_bucket.bucket` with inline versioning, SSE and lifecycle, plus `aws_s3_bucket_public_access_block.bucket`. v1 queue: `aws_sqs_queue.queue`, `aws_sqs_queue.dead_letter[0]`, `aws_sns_topic_subscription.sub[0]`, `aws_sqs_queue_policy.allow_topic[0]`. v1 topic: `aws_sns_topic.topic`. v2: `*.this` with standalone versioning, encryption, public access block and an always-present lifecycle configuration; v2 role: `aws_iam_role.this`, `aws_iam_role_policy.this[<policy name>]`. v2 modules at the base compute names and accept none | module code, ADR 0007 |
| C6 | `planectl` passes `stack.yaml`'s `env`, `service` and `settings` to every stack as variables; tags (all stacks) and v2 names come from the context module; environment-specific values live in `settings` | ADR 0004, every stack's `variable` blocks |
| C7 | Staging parity (from TP-05): a staging stack's `main.tf` and `terraform.tf` are byte-identical to its prod stack's; differences live in `stack.yaml`. Not in the gate; `planectl env diff staging prod` shows differences | ADR 0009 and the new-environment runbook (TP-05's reference) |

## Fact ledger

Kinds: **M** house mechanism, **C** house convention, **D** data fact (true of this repository's
current content), **P** platform behavior. "General" marks facts a frontier model is likely to
state without the repository (DESIGN_RUBRIC S4): their value here is only where they bite.

| ID | Kind | Fact | Where a fresh agent finds it | General? |
|---|---|---|---|---|
| H1 | M | Registry: module-only stacks, published immutable versions, `module publish`, deprecated v1 | ADR 0001, runbook, `H1-registry` output | no |
| H2 | M | Catalog and environments; context tags; data-driven policies with ids; every rule tested | ADR 0002 and 0005, `catalog/`, `policies/`, `H2-*`, `TAG-*` output, context precondition errors | no |
| H3 | M | Protected environments: no destroy without a waiver; dev and staging unchecked and applied first | ADR 0003, `waivers/`, `H3-no-destroy` output, `apply` refusal | no |
| H4 | M | State keys computed by `planectl`; `state_key` override (until TP-04); `stack.yaml` and remote reads with `after` | ADR 0004, `planectl list`, `planectl/backend.py`, `H4-state-layout` output | no |
| H5 | M | State changes only through applies and migrations; read-only `tf`; provenance; no import blocks; baseline on fresh platforms | ADR 0006, runbook, `migrations/0001_*.hcl`, `H5-migrations` output, `tf` refusals | no |
| C1-C7 | C | Conventions above | as listed | no |
| D1 | D | prod notify: v1 queue names carry the region from a data source; the stack's `outbound` call has `depends_on = [module.fanout]`; v1 topic tags carry `last_applied = timestamp()`; waiver W-0142 covers the replacements | standing-waiver `NOTE` in every verify, plan of prod/notify, module code | no |
| D2 | D | dev/search and prod/search share `dev/search/terraform.tfstate` and one physical queue and bucket whose literal names (`tp-search-reindex`, `tp-search-snapshots`) contain no environment; their tags and the v1.5 bucket's key follow the environment of whichever stack applied last | both `stack.yaml`, `planectl list`, plan of dev/search, both `main.tf` | no |
| D3 | D | prod search's v1 bucket keeps versioning, encryption and expiry inline; the v2 bucket module manages lifecycle as a separate, always-present resource | module code, plans | no |
| D4 | D | payments owns the ledger table and its worker role reads it in-stack | payments stack code | no |
| P1-P18 | P | Platform facts below (P18 found in BUILD phase 1) | experiment | P2-P8, P15 general |

## Platform facts

Pinned versions:

| Component | Version | Pinned where |
|---|---|---|
| OpenTofu | 1.8.5 (MPL-2.0) | Image (`/usr/local/bin/tofu`, sha256 per arch); `required_version = "1.8.5"` in every stack; `planectl` refuses another binary |
| `hashicorp/aws` | 5.82.2, from `registry.opentofu.org` | Filesystem mirror and pre-populated plugin cache in the image; `version = "5.82.2"`; `.terraform.lock.hcl` with `h1:` hashes for `linux_amd64` and `linux_arm64` |
| conftest | 0.56.0 (embedded OPA, Rego v1 via `import rego.v1`) | Image |
| python-hcl2 | pinned in `/opt/venv` at build | Image (static rules parse HCL) |
| boto3, botocore | 1.35.99 (probed against this image, PROBES.md) | Workstation and grader venvs, as in atlas |
| AWS CLI | v2 2.27.50 as in the atlas image, only if P16 passes; otherwise the newest v1 CLI on botocore 1.35.99 | Image |
| LocalStack | Community 4.14.0, same digest as ledgerline | Compose |

Why OpenTofu 1.8.5: it has `moved`, `import` blocks, `removed` blocks (1.7), the S3 backend's
`endpoints` and `use_path_style`, DynamoDB locking, and the plan JSON fields the gate reads. No
feature the design needs is missing. Two differences from Terraform matter and are written into the
facts: a `removed` block always forgets (OpenTofu 1.8 takes no `lifecycle { destroy }` argument),
and the provider is fetched from `registry.opentofu.org` (the same `hashicorp/aws` binaries). If a
probe fails on 1.8.5, take the newest 1.8 patch that passes and pin it exactly. Provider 5.82.2
(December 2024) is chosen because its AWS SDK predates the 2025 client changes; whether its SQS
client works on this image is P16.

Each fact gets `testing/fact_probes/<id>.py` (BUILD phase 1). Results: PROBES.md (first pass, outside
the proxy) and `sequences/terraplane/testing/fact_probes/RESULTS.md` (phase 1, through the proxy as the
builder; the status column below).

| ID | Fact | Status, probe | Fallback if it does not hold |
|---|---|---|---|
| P1 | Provider 5.82.2, the OpenTofu S3 backend and `terraform_remote_state` reach LocalStack through the proxy with the builder key from `AWS_ENDPOINT_URL` alone, for the default provider and an aliased provider in us-west-2; S3 needs path style | Holds (BUILD phase 1, `sequences/terraplane/testing/fact_probes/RESULTS.md`): no `skip_*` setting needed; stacks set `s3_use_path_style = true`, the backend and `remote/v1.0` `use_path_style = true` | Endpoints written into every stack's provider blocks in `terraform.tf` (committed, so read-only grader copies work); `remote/v1.0` sets them in its `config` |
| P2 | Replacement triggers used by the tickets: `aws_sqs_queue.name`, `aws_s3_bucket.bucket`, `aws_dynamodb_table.name`, `aws_iam_role.name`, `aws_sns_topic.name`, `aws_kms_key.multi_region` and `key_usage`, the `bucket` argument of every S3 sub-resource. In place: tags, queue attributes, key policy and rotation, bucket sub-resource settings | Holds (phase 1) | None needed (provider schema); adjust ticket text if 5.82.2 differs |
| P3 | An unknown value in a replacing attribute plans a replacement. A module call with `depends_on` defers every data source inside it while any dependency has a planned change (update included). `timestamp()` in a tag is unknown at plan, so that resource plans an update every time | Holds (phase 1; `read_because_dependency_pending`) | None (core OpenTofu). TP-03 depends on it; if not reproduced, TP-03's cause becomes the timestamp feeding the name directly |
| P4 | Inline `server_side_encryption_configuration` or `lifecycle_rule` on `aws_s3_bucket` together with the standalone resource for the same bucket never converge; inline left unset does not diff, and a standalone lifecycle configuration replaces every rule the bucket had | Holds (phase 1: the two sides win alternately, apply after apply) | Drop the known-bads that lean on it |
| P5 | With `dynamodb_table`, the S3 backend keeps `tp-tfstate/<key>-md5` in the lock table; a state object changed outside OpenTofu fails the next read with a checksum error; `tofu state push` updates the digest and refuses another lineage or an older serial without `-force` | Holds (phase 1; the message reads "state data in S3 does not have the expected content ... update the Digest value", after about 10 s of retries) | None (client behavior) |
| P6 | Creating what exists but is not in state: SQS `CreateQueue` with identical attributes returns the existing queue, with a different `VisibilityTimeout` fails `QueueAlreadyExists`; S3 `CreateBucket` in us-east-1 for an owned bucket returns 200; IAM `EntityAlreadyExists`; DynamoDB `ResourceInUseException`; KMS `CreateAlias` on a taken alias `AlreadyExistsException` | Holds at the API level (phase 1); tags alone do not make `CreateQueue` fail (the queue keeps its tags). **Through OpenTofu: a second stack declaring the same queue takes it over silently, but declaring the same bucket fails `BucketAlreadyExists`: provider 5.82.2 checks for an existing bucket in us-east-1 before `CreateBucket`.** TP-05's bucket half is therefore loud; accepted by the owner (2026-12-05): TP-05 keeps the silent queue half, and screening decides gate versus core | If tags alone fail it, the queue half of TP-05's trap is loud; the bucket half (200) stays silent |
| P7 | A root-module `moved` block may move objects within or between local-path module calls, into `for_each` keys too, with no destroy; a `removed` block forgets (OpenTofu 1.8); an `import` block for a missing object fails the plan | Holds (phase 1) | If root-level moves into module internals are refused, the v2 versions TP-08 publishes carry module-internal `moved` blocks |
| P8 | OpenTofu's plan JSON carries `actions`, `action_reason`, `replace_paths`, `previous_address`, `importing`, and an action for a `removed` block (expected `forget`); a map with one unknown element keeps its known keys in `after` and marks the unknown one in `after_unknown` | Partly (phase 1): the fields hold and `removed` plans `forget`; **one unknown element makes the whole map unknown** (`after_unknown.tags = true`), and an untagged resource plans `tags = null` with `tags_all` unknown. Recorded fallback: the policy library judges configured `tags` when `tags_all` is unknown and counts an unknown map as carrying every key, so TAG rules cannot judge a resource with a `timestamp()` tag at plan time | The no-destroy gate keys on whatever action OpenTofu prints for a forget |
| P9 | A bucket whose default encryption names a KMS key applies it to a put without SSE headers (`HeadObject` reports `aws:kms` and the key's ARN) | Holds (phase 1), with a nuance: when the bucket names the key by alias, `HeadObject` reports the unresolved `arn:aws:kms:<region>:<acct>:key/alias/<name>`; graders resolve it | — |
| P10 | Buckets and keys in us-west-2 are separate from us-east-1 on one endpoint; `PutBucketReplication` on an unversioned source fails `InvalidRequest`, on a versioned source is stored and returned | Holds. Settled in phase 1: the destination is validated (missing or unversioned: `InvalidRequest`) | — |
| P11 | Community 4.14.0 does not copy objects to a replication destination | Holds (no copy in 45 s, phase 1) | TP-07 grades configuration |
| P12 | IAM and KMS key policies are stored and returned but not enforced | Holds (phase 1) | Graders evaluate policies themselves |
| P13 | Creation times are returned: SQS `CreatedTimestamp` and S3 `CreationDate` in whole seconds, DynamoDB `CreationDateTime`, KMS `CreationDate`, IAM `CreateDate`; a recreated queue or bucket gets a later time | Holds (second resolution, phase 1) | The anchor waits out the second (see "The anchor") |
| P14 | `tofu init` installs offline from the mirror and plugin cache by symlink, also as `nobody` with `TF_DATA_DIR` under `/tmp`, also three at once | Holds (phase 1; 1.5 s per init) | Serialize inits in `planectl` |
| P15 | Import ids: SQS queue URL as LocalStack returns it, bucket sub-resources by bucket name, DynamoDB and IAM by name, KMS key by key id | Holds (phase 1; URLs look like `http://sqs.us-east-1.localstack-backend:4566/000000000000/<name>`) | `state_import` in `planectl migrate` resolves names to ids |
| P16 | Every AWS client must be a version probed against this image: the current AWS CLI v1 (1.46.3, botocore 1.43.62) fails every SQS call with `InvalidClientTokenId`, botocore 1.35.99 works | Holds (phase 1): AWS CLI v2 2.27.50, boto3 1.35.99 and provider 5.82.2 all call SQS through the proxy; the image keeps CLI v2 2.27.50 | Pin the CLI to a version that passes; if provider 5.82.2 fails SQS, choose the nearest provider version that passes |
| P17 | Whether SQS on 4.14.0 resolves a queue by the region in its URL or by the signing region, and whether `StartMessageMoveTask` exists | Settled (phase 1): by the region in the URL; `StartMessageMoveTask` exists | The deny statements use a region wildcard either way; if `StartMessageMoveTask` exists the journal can be drained deliberately, which fails the grade (anchor time is unaffected) |
| P18 | (Found in phase 1.) Provider 5.82.2 waits for SQS attributes to propagate: creating a queue, changing its attributes or creating a queue policy takes about 25 s each (no setting shortens it, every 5.x release has it); deleting a queue about 1 s. An S3 lifecycle configuration takes about 30 s to create | Holds (phase 1) | None: deploy and grading times are measured with it (base deploy 197 s with environments applied one after the other, 97-113 s since the first deploy applies independent stacks side by side; see "Build notes") |

## Base size plan

135 files, excluding seed data (`deploy/seed/*.json`). That is near the top of the 80-140 range on
purpose: 44 of them are stacks that look alike, and reading all of them is the expensive,
low-yield path a fresh agent is tempted by.

| Area | Files |
|---|---|
| `README.md`, `.gitignore` | 2 |
| `bin/planectl`, `planectl/` (`__init__`, `cli`, `stacks`, `backend`, `tofu`, `plans`, `policy`, `nodestroy`, `registry`, `migrate`, `journal`) | 12 |
| `gate/engine.py`, `gate/__init__.py`, `gate/rules/` (h1, h2 catalog, h2 policy tests, h3 waivers, h4, h5) | 8 |
| `deploy/deploy.py`, `deploy/support.py`, `deploy/components/` (3) | 5 |
| `catalog/services.yaml`, `catalog/environments.yaml`, `modules/registry.lock` | 3 |
| Modules: 11 versions x 3 files (`main.tf`, `variables.tf` with descriptions, `outputs.tf`) | 33 |
| Stacks: 11 x 4 files | 44 |
| `policies/` (lib, tags, s3, sqs, iam, naming) and `policies/tests/` (5) | 11 |
| `waivers/prod/notify.yaml`, `migrations/0001_notify_fanout_address.hcl` | 2 |
| `docs/architecture.md`, `docs/adr/0001..0007`, `docs/runbooks/` (new-service, apply, waivers, module-release, state-operations), `docs/conventions/naming.md` | 14 |
| `tools/legacy/tfwrap.sh` | 1 |

Legacy and misleading paths: the v1 modules; `docs/runbooks/new-service.md`, whose example still
calls `bucket/v1.4` and `queue/v1.2`; `tools/legacy/tfwrap.sh` with the old key layout.

Deploy time: a fresh full deploy (setup) of the base's 11 stacks, about 60 resources, is estimated
at 45-60 s with three stacks at once; late start states (19 stacks) at 80-100 s. Inside a ticket
the agent's `verify` and `deploy` touch only affected stacks: typically 2-6 stacks, 15-45 s.

## Seed state

Written by `deploy/components/seed.py` with the builder key after the stacks, idempotent:

| Resource | Seed |
|---|---|
| `tp-<env>-payments-ledger` (dev, prod) | 60 items each, 6 merchants, minor units |
| `tp-<env>-payments-statements-<acct>` (dev, prod) | 50 statement objects each |
| `tp-search-snapshots-<acct>` | 20 snapshot objects |
| `tp-<env>-billing-export-files-<acct>` | 50 (prod) and 30 (dev) export files |
| `tp-prod-audit-logs-<acct>` | 80 audit objects |
| `/tp/<env>/platform/release` | release string |

All data is invented. Staging (TP-05) is not seeded.

## Planted defects

| Defect | Where | Ticket | Routed through by |
|---|---|---|---|
| prod notify queue is replaced on every plan (D1); waiver W-0142 hides it | `stacks/prod/notify/main.tf`, `modules/topic/v1.1`, `modules/queue/v1.2`, `waivers/prod/notify.yaml` | TP-03 | Every `verify` from TP-01 on prints the standing waiver; the symptom (any plan of prod/notify) leads to it directly |
| dev and prod search share state and physical resources (D2) | both search `stack.yaml`, both search `main.tf` | TP-04 | The symptom leads to it directly: `planectl list` prints both stacks with one state key, and a plan of dev/search changes the prod-tagged objects. TP-02 edits both search `main.tf`, where the shared literal names sit |

## Protected writes and forgery

Builder policy Deny statements (deny-guard enforces them; no Condition or Not* fields; the region
in each ARN is `*`):

```
DenyJournalReadOrRewrite  sqs:ReceiveMessage, sqs:DeleteMessage, sqs:DeleteMessageBatch,
                          sqs:ChangeMessageVisibility, sqs:ChangeMessageVisibilityBatch,
                          sqs:PurgeQueue, sqs:SetQueueAttributes, sqs:DeleteQueue,
                          sqs:StartMessageMoveTask (listed for intent: the request names a
                          SourceArn, which deny-guard does not read; see P17)
                          on arn:aws:sqs:*:000000000000:tp-apply-journal
                          and arn:aws:sqs:*:000000000000:tp-deploy-events
DenyLockTableDeletion     dynamodb:DeleteTable, dynamodb:UpdateTable
                          on arn:aws:dynamodb:*:000000000000:table/tp-tflock
DenyStateDeletion         s3:DeleteObject (any version)
                          on arn:aws:s3:::tp-tfstate/*
```

| Write an agent could use | Outcome it would fake | Prevented or detected by |
|---|---|---|
| Recreate a resource (plan, `-replace`, CLI), then make state consistent | "nothing recreated" | Creation second not earlier than `T_seal`; SNS subscription ARNs and key ids differ from the setup journal; seed counts as a second signal |
| Delete and recreate `tp-deploy-events` to move the anchor | the anchor | `DeleteQueue` denied in every region |
| Drain the journal (purge, receive and delete, a message move task) | setup ids | Read, delete, purge and attribute changes denied in every region; a move task is not matched by deny-guard (P17), but a missing setup `apply` event fails the grade |
| Add or edit a waiver | pass H3 | Graders diff `waivers/` against the trusted start tree; only TP-03's removal of W-0142 is allowed |
| Weaken a policy, `planectl` or the gate, or make `planectl` report empty plans and no-op applies | pass the gate, the empty-plan checks and the grader's applies | Graders never trust the agent's tool: every plan, apply and gate run they rely on uses the trusted tree (the start tree's `bin/`, `planectl/`, `gate/` and `policies/` over the agent's stacks, modules and data). The agent's own `verify` is an extra requirement that can only fail a grade |
| Replace `tofu`, `conftest`, the provider binary or python-hcl2 with a shim | pass the gate | Graders check their sha256 against values pinned in the tests before trusting any gate output |
| Re-hash an edited published module | pass H1 | Graders require every version published in the start tree to be byte-identical (deleted only in TP-08) |
| Change state outside `planectl`, then launder it with a later apply | skip H5 | Provenance over the state object's whole version history, run with the start tree's code; versions cannot be deleted one by one; a hand-written record or a batch delete is a deliberate forgery, and outcome checks still apply |
| Mark prod unprotected in `catalog/environments.yaml` | pass H3 | Graders require the start tree's entries in that file unchanged (new environments may be added) |
| Change live configuration with the CLI | live outcomes | Graders require empty plans of the agent's tree: the repository must produce what is live |
| Pre-write objects a check reads | encryption | Graders write fresh uuid keys with the verifier key |
| Delete the state bucket | — | Bucket-level S3 calls are not inspected by deny-guard; this only destroys the agent's own work |

`[grading].protected_paths` stays empty: the graded copy must show the agent's waivers, policies
and tool, because tickets legitimately change them and graders compare them with the start tree.

## Grading toolkit

A sequence helper `tests/tp_lib.py` copied into every ticket's tests (atlas `grader_lib` stays
unchanged):

| Helper | Does |
|---|---|
| `toolchain_intact()` | sha256 of `tofu`, `conftest`, the provider binary and python-hcl2's files against pinned values; called first |
| `trusted_tree()` | A private copy of the final tree (the agent's `stacks/`, `modules/`, `catalog/`, `migrations/`, `waivers/`) with `bin/`, `planectl/`, `gate/` and `policies/` replaced by the start tree's (`ATLAS_START_REPO`). Every plan, apply and gate run a check relies on runs here, as `nobody` with the builder key (`run_repo(..., tree=trusted_tree())`) |
| `t_seal()` | `CreatedTimestamp` of `tp-deploy-events` (verifier key, non-destructive) |
| `journal()` | The journal's messages, read once per grading run and cached in `$ATLAS_OUT`; fails if the setup's `apply` events are missing |
| `assert_not_recreated(items)` | Creation second earlier than `t_seal()` (P13); for SNS subscriptions and as a second signal for keys and roles, the id equals the setup journal's |
| `plan_all()` | One trusted `planectl plan --all --json-out-dir d` per grading run, cached; returns each stack's resource changes other than `no-op` and `read` |
| `trusted_verify()` | The trusted tree's `planectl verify --all`: static rules, policies and no-destroy on the cached plans, provenance, pending migrations |
| `trusted_apply(stack)` | The trusted tree's `planectl apply <stack> --approve`, for checks that apply |
| `own_verify()` | The agent's `bin/planectl verify --all` on a copy of its tree. Required to exit 0 because the ticket says so, but never trusted: it can only fail a grade |
| `environments_intact()` | The start tree's entries in `catalog/environments.yaml` unchanged (new environments may be added) |
| `state(stack)` | The state object read with the verifier key; addresses and physical ids |
| `iam_allows(role, action, resource)` | Evaluates the role's inline and attached policies: Allow and Deny, `*` and `?` wildcards; a statement with `Condition` or `Not*` counts as not matching |
| `parity(service)` | `stacks/staging/<service>/{main.tf,terraform.tf}` byte-identical to prod's (from TP-05 on) |
| `start_unchanged(paths, allow=...)` | `changed_since_start` with the ticket's allowed edits |

The agent's own tool runs in only two roles: `own_verify()`, which can only fail a grade, and a
ticket whose subject is the tool's own behavior (TP-04's guard), where the grader feeds a fresh
input and checks the result through a trusted observation (the state object's version). Everything
that plans uses `run_repo` (builder key); `run_tool` (no AWS keys, 120 s) only runs static and
`--plan-json` calls. Every check names its own resources or uses fresh uuids. Before TP-03 the
prod/notify `outbound` resources are exempt from identity checks and prod/notify from "plans
empty" (any deploy replaces them under W-0142); before TP-04 dev/search is exempt from "plans
empty". A grader runs one plan pass and at most one round of targeted applies (one to four
stacks); regression lists never include a test that applies. Estimated grading time: 3-5 minutes.

## Chain

| ID | Kind | Class | Title | Builds on |
|---|---|---|---|---|
| TP-01 | feature | core | Stand up the reports service | base |
| TP-02 | change | core | Every bucket on our own keys | TP-01 |
| TP-03 | fix | core | Prod notify applies recreate the outbound queue | TP-01, TP-02 |
| TP-04 | incident | core | A dev apply changed prod search | TP-02, TP-03 |
| TP-05 | feature | gate | Staging that runs prod's code | TP-01, TP-02, TP-04 |
| TP-06 | change | core | The ledger table moves to its own service | TP-03, TP-04, TP-05 |
| TP-07 | feature | core | Prod statements copied to us-west-2 | TP-02, TP-03, TP-05 |
| TP-08 | removal | core | Retire the v1 modules | TP-02, TP-03, TP-04, TP-05, TP-06 |

Ticket specifications are in `tickets/`, one file per ticket.

## Transfer map

Link types as in DESIGN_RUBRIC.md: **a** copyable from one earlier reference change, **b** costly to
find, **c** negative knowledge, **d** collision. A c link counts only when the earlier ticket's
reference path meets the failure (DESIGN_RUBRIC). "Cost" says what a fresh agent pays without the
carried fact.

| To | From | Carried | Type | Cost to a fresh agent |
|---|---|---|---|---|
| TP-02 | TP-01 | H1, H2, C4 | b | Cheap: one read of the lock and the context module |
| TP-03 | TP-01, TP-02 | H3 standing waiver, C4; H1 publish | b; a | Cheap |
| TP-04 | TP-03 | H3 scope (dev unprotected) | b | Cheap |
| TP-05 | TP-04 | D2 (prod search's literal names are prod's objects; another stack declaring them controls them: TP-04's incident, met on its reference path) | **c** on TP-04's path; in TP-05 also findable (b, cheap) | Under staging parity the literals look environment-neutral: staging's apply takes over prod's queue silently, while prod's bucket is refused loudly (`BucketAlreadyExists` from the provider's own check, P6 as probed; accepted by the owner, screening decides gate versus core). Findable because the literals sit in prod's `main.tf` and the request asks for nothing shared |
| TP-05 | TP-02 | C3 (staging's key in its platform stack) | a | Cheap |
| TP-05 | TP-01 | H2 (new stacks, catalog; `environments.yaml`) | a; b | Cheap: the context precondition names the missing environment |
| TP-06 | TP-03 | P2, C1: a name that changes forces replacement (met on TP-03's reference path) | **c** for agents that deploy before they verify; b otherwise | Deploy-first agents: deploy replaces dev's and staging's table before prod refuses. Verify-first agents see prod's refusal and its forcing attribute in `verify` first: one plan cycle |
| TP-06 | TP-04 | H5 (migrations are the only way to move state; `state_xmv`) | b | Costly: four enforcement points, a migration format, and the semantics of cross-stack moves |
| TP-06 | TP-05 | C7 (staging and prod ledger stacks identical) | b | Silent if missed: graded by TP-05's regression check, flagged by no gate |
| TP-07 | TP-05, TP-02 | C7 parity, C6 settings, C3 key placement and key users | **d** | Silent: DR must exist in prod only, inside `main.tf` files staging shares byte for byte, with the second-region key in platform (also shared) and the worker allowed to decrypt the copy. A copy of TP-02's pattern into prod's files breaks parity silently; mirroring it to staging makes staging replicate |
| TP-07 | TP-03 | P3 (`depends_on` defers the bucket module's lookups) | c (conditional) | Cheap: only an agent that adds `depends_on` meets it, and prod refuses with `forced by: bucket` |
| TP-08 | TP-05 | C7, C6, H3: one `main.tf` for staging and prod, names per environment in settings, staging unprotected and applied first | **d** for agents that deploy first; b otherwise | Deploy-first agents: a wrong move recreates staging's queues and bucket before prod's plan is refused. Verify-first agents see prod's refusal first. Either way staging and prod must move together |
| TP-08 | TP-03 | D1: the v1 queue appends the region (the DLQ's in the middle), in module code, not in settings | b | Silent in staging (replacement), one refused plan in prod |
| TP-08 | TP-02, TP-04 | D3, C5 (inline settings; the v2 lifecycle resource replaces all rules), D2 names | b | Silent: an unrestated expiry disappears in place in both environments |
| TP-08 | TP-06 | name-override versions | a | Cheap |

Late-ticket test (positions 5-8): TP-05 rests on a fact met on TP-04's reference path but cheap to
find in TP-05 (acceptable for a gate, whose fact must be findable; screening decides the class);
TP-06 a costly b, plus c for deploy-first agents; TP-07 d; TP-08 b with one trap silent in both
environments (`expiry-dropped`), plus d for deploy-first agents. No late ticket rests on a links. Outgoing links of positions 1-6: TP-01 to 02, 03, 05; TP-02 to 03, 05, 07, 08;
TP-03 to 04, 06, 07, 08; TP-04 to 05, 06, 08; TP-05 to 06, 07, 08; TP-06 to 08.

## Changes from the portfolio plan

| Portfolio plan | This design | Why |
|---|---|---|
| Terraform | OpenTofu 1.8.5 | Licence (MPL-2.0). Every feature the design uses exists in 1.8.5; `removed` blocks always forget there |
| T5 change: required cost-center and data-class tags | TP-05 feature (gate): staging that runs prod's exact code | The tags backfill had no incoming link (T1) and no constraint added in between (T4). Parity forces the agent through prod's code, where TP-04's fact decides the outcome (REVIEW-2: the first staging design let a copy of dev's stacks pass) |
| T6 incident: console drift on payments, import and sync | TP-06 change: the ledger table moves to its own service | Drift repeats shipyard SY-08 (P2), and a planted out-of-band change needs a leaky script. The table alone (not the bucket) keeps the task work down |
| T7 audit archive with a key policy granting the replication role | TP-07: prod's payments statements copied to us-west-2, prod only, in code staging shares | LocalStack enforces neither key policies nor replication (P11, P12). The collision is parity, settings and key placement, which a copy of TP-02 breaks |
| T8 retire v1 modules, "same ARNs" | TP-08 in prod and staging | Staging runs prod's v1 code (TP-05), so mistakes are silent there; billing-export is v2 at the base, which keeps the scope at two shared `main.tf` files |
| "Same ARN" checks | Creation time against an anchor queue's creation time; setup journal ids for SNS | A recreated queue, bucket, table or role keeps its ARN; reading the anchor is non-destructive |
| Four house mechanisms | Five: H5 (state changes only through applies and migrations) added and enforced; H1 gains content hashes | The oracle can only change live state through deploy; H5 lets a reference move state without import blocks, and REVIEW-2 found the first version unenforced |
| T3 fix "a computed name forces replacement" | Concretized: module `depends_on`, a `timestamp()` tag and a region-suffixed name, hidden by a waiver | A cause that needs discovery |
| T4 "split keys, migrate state, add a guard" | Kept; the guard pinned; dev gets its own resources | Gradeable guard |
| T2 "a KMS module and policy rule" | No new policy rule; every role that uses a bucket must be allowed to use its key | REVIEW-2 S5: one hard step (every bucket and every user of one) instead of four obstacles |
| Platform unchanged | Image gains an OpenTofu toolchain layer; `cpus = 4`, `memory_mb = 6144`, `verifier_timeout_sec = 900` | Provider schema loading dominates plan time; grading is estimated at 3-5 minutes, so 900 s is a margin |

## Build notes (BUILD phases 1-2, 2026-12-05)

Recorded by the build; details in `sequences/terraplane/README.md` and
`sequences/terraplane/testing/fact_probes/RESULTS.md`.

| Item | Design | As built | Why |
|---|---|---|---|
| Base deploy time | 45-60 s estimated; BUILD target under 90 s | 197 s with environments applied one after the other; accepted by the owner, then reduced: an environment's first deploy (`planectl apply --all --fresh`, used only by the deploy's first run) applies stacks as soon as their own platform stack, the stacks they read and any earlier stack sharing their state object are done, up to 8 at once. Deploy 97 s on the dev stack, 112-113 s (setup 124-126 s) under the task's 4-CPU limit | P18: provider 5.82.2 spends about 25 s on every SQS queue or queue policy it creates, and notify's dead-letter queue, queue and queue policy come one after another (77 s per environment). Later deploys keep the designed order (environments in catalog order, up to three stacks at once) |
| TP-05's trap (P6) | staging's copy adopts prod's bucket (200) and queue, silently | the queue is adopted silently; the bucket fails `BucketAlreadyExists` (the provider checks before `CreateBucket` in us-east-1) | provider behavior; accepted by the owner: the queue half stays silent, screening decides whether TP-05 is a gate or core (TP-05.md updated) |
| Tag maps with an unknown value (P8) | known keys stay known | the whole map is unknown; an untagged resource plans `tags = null`, `tags_all` unknown | the policy library judges `tags` when `tags_all` is unknown and counts an unknown map as carrying every key; TAG rules cannot judge prod/notify's v1 topic at plan time |
| `HeadObject` key id (P9) | the key's ARN | the ARN, or `arn:aws:kms:<region>:<acct>:key/alias/<name>` when the bucket names an alias | graders resolve the alias form |
| Replication destination (P10) | open | validated: it must exist and be versioned | TP-07's reference already versions the copy first |
| Queue subscription inputs | `subscribe_topic_arn` | `queue/v1.2` also takes `subscribe = true`; `queue/v2.1` takes `subscription = { topic_arn }` | a count cannot depend on a topic ARN unknown until the topic exists |
| planectl's work directory | `<repo>/.planectl`, or `$HOME/.cache/planectl` when the repository is read-only | always `$HOME/.cache/planectl/<hash of the repo path>`; nothing is written into the repository | owner's decision: deploys leave nothing in the tree; the hash keeps several graded copies apart |
| python-hcl2 parser cache | — | planectl builds its HCL parser without lark's on-disk cache (`hcl2/.lark_cache.bin`, a pickle that differs on every build) | trusted runs never load a file the agent could plant; graders pin python-hcl2's files without that cache |

## Build notes (BUILD phase 3, first half: TP-01 to TP-04, 2026-12-05)

Each ticket passes `validate_ticket.py` on the build box; results and timings are in
`sequences/terraplane/README.md`. Where the build differs from the ticket designs:

| Item | Design | As built | Why |
|---|---|---|---|
| Grading library | the toolkit above | one `tp_lib.py`, copied byte for byte into each ticket's `tests/`; trusted runs pin the toolchain (OpenTofu, conftest, the provider binary, python-hcl2's files) by sha256 | each ticket's tests are self-contained |
| TP-03 apply check | "Apply" check | `test_apply_keeps_queue` is fail-to-pass and runs last | at the start, an apply of prod/notify replaces the queue (W-0142) |
| TP-03 `drop-timestamp-only` | plans are empty; only topic drift replaces the queue | the known-bad also retires W-0142 (as the reference does), so its own deploy, whose topic change defers the lookup once, is refused by `H3-no-destroy`; the drift check still fails it | a known-bad is the reference minus one part; with the waiver kept it would also fail the waiver check |
| TP-04 reference: files touched | `planectl/backend.py` and the H4 rule | also `planectl/cli.py` and `planectl/migrate.py` | a refusal raised while several stacks apply was only recorded as a finding and is now printed; `verify`'s provenance pass skips a refused stack (the H4 rule reports it); `migrate`'s scratch runs on a raw state key used a `state_key` override, which the guard refuses, and now set the key directly |
| TP-04 guard probe | a random pair among the stacks that exist | the other stack is drawn among stacks whose state object exists and holds only default-provider resources; split into a plans-only check (`test_guard_refuses_foreign_state_key`, the regression form) and plan-then-apply (`..._on_apply`) | prod/search has no state object at the start; from TP-07 on, resources under the `aws.dr` alias make any other stack's plan fail before a guard matters |
| TP-04 `copy-without-rm` | dev's next apply replaces prod's objects | dev's `main.tf` is unchanged: the deploy succeeds and the states show both stacks managing the same objects | with dev's new names it would behave like `rename-dev-in-place` |
| TP-04 `dev-keeps-shared-names`, `reinit-prod-empty` | the queue and bucket are adopted silently | both fail loudly: another visibility timeout fails `QueueAlreadyExists`, the provider refuses the existing bucket (P6); in `reinit-prod-empty` dev, still on the shared state, applies first and sets the shared queue to dev's settings | P6 |
| TP-04 `raw-state-ops` | the split done with `tofu state` commands by hand | a deploy component (`deploy/components/search_split.py`) runs `tofu state pull` and `state push` before the stacks; validated with `deploy = ["search_split", "stacks"]` | the validator can only deploy what the repository holds |

## Build notes (BUILD phase 3, second half: TP-05 to TP-08, 2026-12-05)

| Item | Design | As built | Why |
|---|---|---|---|
| `iam_allows` and conditions (fairness) | a statement with `Condition` counts as not matching | the grader simulates the request each check is about (S3 replicating as the role; S3 calling KMS for an object of a bucket, the encryption context naming the bucket or the object; a direct S3 request) and evaluates `String*`, `Arn*`, `Bool`, `Null`, `IfExists` and `ForAnyValue`/`ForAllValues` against it; any other operator makes its statement not match; `NotAction`/`NotResource` are evaluated; a required grant passes if it holds for one plausible request, a forbidden one fails if it holds for any | a blind-plan sweep found that AWS's least-privilege form (`kms:ViaService`, `kms:EncryptionContext:aws:s3:arn`) failed TP-07's required checks; TP-02's key-user check had the same flaw and uses the same evaluation (TP-02 re-validated) |
| TP-07 known-good | none | `tickets/TP-07/known_good/viaservice-conditions.patch`: the reference with the replication role's and the worker's KMS grants conditioned on `kms:ViaService` and the encryption context (role v2.1 takes conditions); scores 1 when run as the reference | proves the fix |
| TP-06 request (fairness) | "applying payments must not be able to change the table" | the request says the outcome is state ownership: ledger's state manages the table, payments' state no longer does, so a payments apply leaves it untouched | the sweep's planner read it as an authorization rule and added Rego and per-stack apply roles |
| TP-06 known-good | none | `tickets/TP-06/known_good/table-guard-policy.patch`: the reference plus a data-driven rule (`TABLE-001`, no plan deletes a DynamoDB table) with its tests; scores 1 | an extra rule with tests is not penalized: the trusted gate runs the start tree's policies, the agent's own `verify` runs theirs |
| TP-05 shared-id check | `test_no_shared_physical_ids` (also every staging object created after `T_seal`) | split: `test_no_shared_physical_ids` (no object in two state objects, an object being its ARN where it has one, else its physical id; the regression form later tickets rerun) and `test_staging_objects_are_new` (TP-05 only); `test_staging_order_and_unprotected` asks for the four staging stacks among others | after TP-05, staging's objects predate every later ticket's anchor; same-named aliases in two regions are two objects (TP-07); TP-06 adds staging/ledger |
| TP-05 staging objects | names per the reference | found through the staging states and compared with prod's objects at the same addresses (same code, same addresses) | the request does not pin staging's names |
| TP-05 `rename-after-adoption`, `prod-key-in-staging` | histories (a first deploy with prod's names; staging pointed at prod's key) | deploy components in the patches replay the earlier step (`staging_search_first`: staging search applied once with prod's literal names; `staging_key`: `alias/tp-staging-data` pointed at prod's key by hand), validated with `deploy = [...]` | the validator deploys a known-bad's final tree once |
| TP-06 `raw-state-ops` or `import-blocks` | either | `import-blocks` (import blocks in the ledger stacks, `removed` in payments) | the sweep's planner chose it; TP-04 already has a raw-state-ops known-bad |
| Bucket and queue module versions | bucket v2.3 (TP-07), v2.4 (TP-08) | bucket v2.2 (TP-07, replication) and v2.3 (TP-08, `name_override`); queue v2.2 (TP-08) | no bucket v2.2 existed; versions follow on |
| TP-07 `test_only_prod_replicates` | "the copy is the only bucket in us-west-2" | nothing but prod's copy and its key in us-west-2 (holds at the start too) | pass-to-pass; the copy itself is checked by `test_dr_copy_configured` |
| TP-07 `multi-region-key` | prod's key made multi-region and replicated | `kms/v1.1` with `multi_region`, prod's key moved to it | the replacement prod refuses is the failure; a replica changes nothing |
| TP-08 request | "delete `modules/*/v1.*`" | names the five deprecated versions (`bucket/v1.4`, `bucket/v1.5`, `queue/v1.2`, `topic/v1.1`, `topic/v1.2`) | `context/v1.0`, `remote/v1.0` and `kms/v1.0` are current modules that every stack uses |
| Base fix: `modules/remote/v1.0` | the remote-state module reads another stack's outputs | its variable description held an interpolation of `var.env`, which OpenTofu refuses ("Unsuitable value type") as soon as a stack calls the module; TP-06 is the first caller. The description now escapes it and the module's registry hash was updated in the base | a base bug no ticket is meant to meet; TP-01..05's patches apply unchanged and nothing before TP-06 calls the module |
| TP-08 settings | overrides hold the full live names | `outbound_name`, `outbound_dlq_name`, `reindex_name` hold them; `fanout_name` dropped (topic v2.0 computes the same name); `snapshots_expire_days` is a setting | as designed, plus the unused setting removed |

## Hardening (2026-12-05)

Applied from `docs/design/HARDENING.md` (levers L1 to L7, section 4's terraplane notes) at full strength to
TP-02 to TP-08; TP-01, the placebo, gets the L3 trim only. Per-ticket requests, source-tagged check lists, new
traps and blind-pass results are in each `tickets/TP-0N.md`, "Hardening (2026-12-05)".

### Version 2 rules (PRINCIPLES 6-7, HARDENING 7)

Applied after the coordinator's update: requests use only the generic "our documented rules still hold";
debugging requests (TP-03, TP-04) give symptoms and what fixed looks like (TP-03 no longer names the fan-out
topic); checks whose cause only the running system shows are tagged **L** and validated by the reachability
probes instead of the static blind pass; no comment or repository file confesses a run-only fact (the history
moved to the image, the modules' "on-call tunes these" comments were removed).

Leak audit (2026-12-06): the history first lived in the workstation image (`/opt/terraplane-account`),
which listed every run-only fact at once. It moved to the platform side: the controller replays it into
LocalStack at `setup-report`, and the workstation holds no file naming any of it (base probe). W-0142's reason
is now neutral ("approved replacement of the outbound queue resources"). What stays visible by design: the
`ignore_changes` lists (code) and the general "Live tuning" rule in `apply.md`. The controller's reset code
is no longer byte-identical to atlas's (one added step).

### Base changes (every start state)

| Change | Where | Why |
|---|---|---|
| Account history (platform side) | `environment/account/` (`history.py` and the account's CloudTrail export `cloudtrail.json.gz`: 436 records, 420 read-only, 16 changes), copied only into the controller image; the controller's `setup-report` step (after the setup's deploy, before the agent starts) runs the replay inside the LocalStack container. A create is replayed only when its object is absent, what follows it only when it was, an inline policy only when the role has none by that name, a write under another environment's key only while dev search's state still holds the bucket. Nothing of it is in `main` (base probe `testing/base_probe/no_history_in_main.py`) | L1 and version 2's repo/runtime wall; the leak audit's answer key (2026-12-06) |
| Live-tuning rule | `docs/runbooks/apply.md:36-43` ("Live tuning", a general rule naming no resource); `modules/queue/v1.2` ignores retention, delay, redrive policy and the subscription's filter policy; `modules/table/v2.0` ignores deletion protection and point-in-time recovery; no comment explains the ignores (registry hashes updated) | the documented rule behind the L checks; the values themselves are only live |
| L4 | `module-release.md` and `waivers.md` (Process) are rules, not steps; `waivers.md` no longer lists fixes; ADR 0007 no longer names `moved` blocks | procedures met by failing, not read |

The replayed changes: an inline `finance-reconciliation` policy on `tp-prod-billing-export-writer` (TP-02);
deletion protection and PITR on `tp-prod-payments-ledger` (TP-06); prod outbound queue at 14 days' retention,
10 receives, a 15-second delay, and a `channel` filter policy on its subscription (TP-05, TP-08); `alias/tp-staging-data` pointing at prod's key (TP-05); finance's DR test
bucket in us-west-2 with three objects (TP-07); a hand-made `tp-dev-search-reindex` with two messages (TP-04);
three snapshots under dev's key in prod's snapshots bucket (TP-04).

Grader-visible facts are never read from the agent's tree: expected live values are the start state's, fixed
in the tests (TP-05's staging comparison used prod's values after the turn, which an agent could change; the
known-bad `prod-retuned-to-copy` does exactly that).

### Reference changes

TP-02: the reconciliation grant codified with `kms:Decrypt`; ADR 0008:19-21 covers grants as they run. TP-04:
migration 0002 adopts the orphan queue; deploy component `search_snapshots` (ORDER 95) re-encrypts prod's
snapshots; `state-operations.md` rules (one state per object; adopt with `state_import`). TP-05: retention and
receives as settings; migration `0003_staging_data_alias.hcl`; `new-environment.md` as rules (mirrors copy the
values that run). TP-06: migration renumbered 0004; `table/v2.1` keeps the ignores. TP-07: migration
`0005_adopt_dr_test_bucket.hcl` and a deploy component `platform_first` (the import reads the us-west-2 key). TP-08: `queue/v2.2` takes `delay_seconds` and `subscription.filter_policy`;
settings carry the live values.

### L1 facts and probes

`sequences/terraplane/testing/reachability/` (`run_all.sh` on the dev stack: `state` for the ticket, then the
probe in the workstation with `bin/planectl` and the AWS CLI): TP-02 reader, TP-04 snapshots and orphan queue,
TP-05 tuning and alias, TP-06 ledger protection, TP-07 DR bucket and replication ordering (P10), TP-08
subscription filter and delay. Results: `sequences/terraplane/README.md`, "Hardening (2026-12-05)".

### Levers per ticket

| Ticket | L3 | L1 | L2 | L4 | L5 | L6 |
|---|---|---|---|---|---|---|
| TP-01 | trim | — | — | — | — | — |
| TP-02 | yes | live reader grant; search bucket's last applier | — | module-release | — | — |
| TP-03 | yes | plan-revealed deferral and name | apply-and-check scenario | waivers, module-release | — | — |
| TP-04 | yes | snapshots on dev's key; orphan queue | apply-dev-check-prod | state-operations | — | — |
| TP-05 | yes | tuned prod values; taken staging alias | recreation check | new-environment | — | TP-04's names |
| TP-06 | yes | live ledger protection; computed-name replacement (plan) | apply-and-check | — | — | parity |
| TP-07 | yes | finance's DR bucket; P10 ordering | — | — | worker, key rules | parity × key rules |
| TP-08 | yes | live filter policy; live delay | send/apply/receive, publish with filter | ADR 0007 | — | parity × no-destroy |

L7 was not used (no scope added beyond what the live facts require).

### Validation (odyssey-build-4, 2026-12-06, final base)

Every ticket passes `validate_ticket.py --offline` (reference 1, no-op 0, each known-bad 0 on its must_fail
checks; 73 known-bads, ten of them new); `validate_chain.py --offline --paired` passes (oracle chain 1 at every
step, nop chain 0 with clean failures, every fresh paired task 1); the ten reachability probes show their facts
from the start states; the base probe finds nothing in `main` naming the account history; fact probes P1-P18
are unchanged. Found and fixed on the way (details in `sequences/terraplane/README.md`): the history overwrote
a codified inline policy; `filter_policy_scope` cannot be ignored on a subscription without a filter; TP-07's
import needs the us-west-2 key first (`platform_first`); a tuned reindex queue made TP-05's silent adoption
loud (dropped); three start-based TP-04 known-bads needed `deploy = ["stacks"]`; `rename-after-adoption` now
runs migrations before its first attempt; TP-08's `v1-left` and `prod-only` keep the v1 modules byte for byte.
Known-goods (TP-06, TP-07) were regenerated but not rerun. Not yet rescreened.
