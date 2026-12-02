# tenantforge

A chain sequence of eight tickets in one system: the control plane of a multi-tenant
job-processing product, on LocalStack Community 4.14.0 (services `apigateway, dynamodb, events,
iam, kms, lambda, logs, s3, secretsmanager, sqs, ssm, stepfunctions, sts`). Tool `tfctl`, ticket
prefix `TF`. Design: `docs/design/tenantforge/`. Ticket contract and grader rules:
`archive/pilot/atlas-commerce/AUTHORING.md` (this sequence does not depart from it; chain mode as in
`docs/design/TOOLING.md`).

## The system (base repository, `environment/repo/`, 98 files)

Creating a tenant (`POST /tenants`) provisions a set of resources that belong to that tenant alone;
everything later in a tenant's life has to account for every one of them.

| Component | Resources | Role |
|---|---|---|
| `registry` | DynamoDB `tenants`, `tenant_data` (pk `TENANT#<id>`, sk `JOB#<job>` / `COUNTER`) | Source of truth; job results |
| `audit` | EventBridge bus `tf-bus`, rule `tf-audit-all`, SQS `tf-audit` | `TenantStateChanged` events |
| `cells` | SSM `/tf/cells/<cell>/*`, `/tf/placement/default-cell` | Two cells, `a` and `b` |
| `worker` | Lambda `tf-worker` | Runs jobs; enforces the tenant's role policy in process |
| `legacy_shared` | SQS `tf-shared-jobs` + mapping | Shared queue of two early tenants (until TF-07) |
| `provisioning` | Lambda `tf-provisioner`, state machine `ProvisionTenant` | One handler operation per invocation |
| `control_api` | REST API `ControlAPI` (stage `prod`), Lambda `tf-control`, usage plans `tf-basic`, `tf-pro` | Public API |
| `seed` | 8 tenants (2 on the shared queue), 7 jobs each, through the API | 64 items in `tenant_data` |
| `migrations` | runs `deploy/migrations/*.py` | How references change existing tenants at deploy time |

Per-tenant resources at the base: jobs queue + DLQ (`t-<id>-jobs`, `-dlq`), worker mapping, 14 SSM
parameters under `/tf/tenants/<id>/`, secret `tf/<id>/webhook-signing`, role `tf-<id>-worker`,
API key `t-<id>-key` in the tier's usage plan. Operator tools: `tools/seed.py`, `submit_job.py`,
`fault_drill.py`, `audit_tail.py`, `queue_depth.py`.

House mechanisms, each with an ADR and a rule in the static gate (`tfctl verify`, 7 rules at the base):

| | Mechanism | Lives in | Gate rule |
|---|---|---|---|
| H1 | Resource manifest: kinds, handlers (`ensure`/`status`/`remove`), machines that declare what they cover | `tenancy/resources.yaml`, `tenancy/handlers/`, `machines/`, ADR 0001 | `H1-manifest`, `H1-handlers-only` (+ `H1-remove` from TF-03) |
| H2 | Naming: 12-char base32 ids, names built only in `tenancy/names.py` | ADR 0002 | `H2-names` |
| H3 | States via `tenancy/state.py:transition()`, conditional on `version`, event with contract | ADR 0003, `contracts/events/` | `H3-transitions` |
| H4 | Role policies from `iam/templates/*.json.j2`, tested by `iam/tests/*.yaml` with the bundled simulator; the worker evaluates the tenant's policy itself | ADR 0004, `tenancy/policy*.py`, `tenancy/access.py` | `H4-policy-tests` (+ `H4-cross-tenant` from TF-05) |
| H5 | Recorded resources: `ensure` returns the entry recorded under `resources.<kind>`; later operations use the record | ADR 0005, `tenancy/dispatch.py` | `H5-recorded` |
| H6 | Queue-name cooldown (fallback for P2) | ADR 0006, `tenancy/sqs_cooldown.py` | `H6-queue-cooldown` |

Fault drills (`/tf/faults/<tenant>`, `tenancy/faults.py`, `docs/runbooks/fault-drills.md`) are how an
engineer, and the graders, make one lifecycle step fail or stall.

## The chain

| ID | Kind | Class | Title | F2P / P2P / regression | Known-bad |
|---|---|---|---|---|---|
| TF-01 | debug | core | Retried provisioning leaves broken tenants | 6 / 4 / 0 | swallow-exists, recreate-on-conflict |
| TF-02 | feature | core | Suspend and resume | 5 / 4 / 3 | delete-mapping, worker-drops |
| TF-03 | feature | core | Offboarding | 8 / 4 / 4 | params-one-page, secret-scheduled, queue-before-export |
| TF-04 | change | core | Per-tenant encryption keys | 6 / 3 / 6 | recreate-queues, kms-star |
| TF-05 | debug | gate | A tenant can reach another tenant's queue | 6 / 5 / 6 | no-rollout, deny-by-list |
| TF-06 | feature | core | Move a tenant between cells | 7 / 4 / 9 | switch-before-copy, source-by-name-guess |
| TF-07 | removal | core | Retire the shared queue | 7 / 4 / 8 | drain-one-batch, queues-only |
| TF-08 | incident | core | Offboarded tenants cannot be re-onboarded | 9 / 4 / 10 | new-id-silently, old-key-revived |

Every ticket's grader has: the design's checks against the live platform with fresh tenants and
job ids (grader-only key for protected writes); `tfctl verify` exits 0 on the grading copy; the
three functions run what the repository packages (shared dirs `common, tenancy, contracts, iam`);
the gate's existing source is unchanged (new rule modules allowed in TF-03 and TF-05, where the
grader also plants a violation and expects the new rule to name it).

Shared grader helpers: `testing/tfh.py` and `testing/policy_eval.py` (the graders' own policy
evaluation) are the master copies; `testing/sync_helpers.sh` copies them into every ticket's
`tests/`, because a ticket's tests and the regression checks taken from them run with only their
own directory.

## Fact ledger

| Fact | Where it lives in the repository | Required by | Revealed by |
|---|---|---|---|
| H1 manifest, handlers, machine coverage | ADR 0001, `tenancy/resources.yaml`, gate output | 01, 03, 04, 06, 07, 08 | 01 (ensure), 03 (remove) |
| H2 names only in `names.py` | ADR 0002, gate output | 06, 07 | 06 (cell prefix rule) |
| H3 states through `transition()`, one event per move | ADR 0003, `tenancy/state.py` | 02, 03, 06, 08 | 02 |
| H4 templates + policy tests + worker enforcement | ADR 0004, `iam/`, `tenancy/access.py` | 04, 05, 07 | 04, 05 (rollout procedure) |
| H5 the record, not the name | ADR 0005, `tenancy/dispatch.py`, gate output | 01, 02, 03, 04, 06, 07, 08 | 01 |
| H6 / P2 queue-name cooldown (house rule, see below) | ADR 0006, `tenancy/sqs_cooldown.py` | 03, 06, 08 | 03 |
| P1 SQS create with other attributes fails, identical returns the queue | experiment; error text | 01, 04 | 01, 04 |
| P3 a deleted secret is only scheduled; force; restore | experiment | 03, 08 | 03 |
| P4 a key is scheduled (>= 7 days), the alias is separate | experiment; ADR 0008 after TF-04 | 04, 08 | 04 |
| P5 one mapping per queue+function; a mapping can be disabled in place | experiment; error text | 01, 02, 06 | 01, 02 |
| P6 `GetParametersByPath` pages at 10 | experiment; `tenancy/cells.py` and `parameters.read` paginate | 03 | 03 |
| P7 execution names are single-use; same name+input while running returns it | experiment; `docs/emulator-differences.md` | 01, 08 | 01 |
| P8 an API key works only inside a usage plan of the stage | `docs/runbooks/api-keys.md`, `support.ensure_usage_plan` | 02 | 02 |
| P9 explicit deny wins; `t-*` matches every tenant | `tenancy/policy_sim.py`, `tfctl policy-test` | 05 | 05 |
| P10 a mapping deleted while disabled stays `Deleting` and blocks the queue (found during the build) | `docs/emulator-differences.md`; experiment | 03, 06, 07 | 03 |
| Deploy/packaging: all three functions carry `tenancy/`; `control_api` republishes the stage; migrations | `README.md`, `docs/runbooks/deploys.md`, `deploy/migrations/README.md` | all | 01, 04 (backfill) |
| Fault drills | `docs/runbooks/fault-drills.md` | 01, 03, 06 | 01 |

Platform facts were probed first (`testing/fact_probes/`, `RESULTS.md`): P1, P3 to P9 hold; **P2 does
not hold** on this image (a deleted queue's name is reusable at once), so the design's fallback was
used: `tenancy/sqs_cooldown.py` keeps a tombstone parameter per deleted queue name and refuses the
name for 60 seconds, and gate rule `H6-queue-cooldown` forces queue creation and deletion through
it.

## Protected data (`environment/platform/builder-policy.json`)

The builder key is denied: item writes to `tenants` and `tenant_data`; `sqs:SendMessage(Batch)` to
`t-*`, `tf-shared-jobs`, `tf-audit`; `lambda:InvokeFunction` on `tf-worker`; `s3:PutObject` /
`DeleteObject` on `tf-exports/*`. An engineer exercises changes through the API
(`tools/submit_job.py`, `curl`), by invoking `tf-provisioner` (allowed; it is how `tfctl backfill`,
`rollout-roles` and `drain-shared` work) and with fault drills (SSM, allowed). Seed data is created
by `tools/seed.py` through the API.

## Decisions where the design was silent, and deviations

1. **Base handlers record on the success path.** The design says base `ensure` functions "do not
   record what they made". Here `ensure` returns its entry and `tenancy/dispatch.py` records it, so
   healthy tenants have complete records at the base (H5 holds and the worker and API can use the
   record); what is missing at the base is any lookup, so a step that dies between creating and
   recording (the fault drill's `at: after`) leaves a resource the next attempt collides with.
2. **Manifest order** `queue, parameters, mapping, secret, role, api_key` so that "a failure after
   the third kind" hits the mapping, whose id cannot be re-derived (it is what separates the
   reference from the "swallow already-exists" known-bad).
3. **Templates are `.json.j2` files with `{{ variable }}` placeholders only**, rendered by
   `tenancy/policy.py`: Jinja2 is not in the workstation or Lambda image and the environment image
   may not be changed. The "bundled simulator" is `tenancy/policy_sim.py`.
4. **The worker enforces the tenant's role policy itself** (ADR 0004): LocalStack Community does
   not enforce IAM, and this makes "the role allows exactly what the worker needs" checkable live
   (jobs fail when the policy misses a call) rather than only on paper.
5. **`tfctl render-policy` exists at the base** (not in the design's list of base subcommands): the
   TF-05, TF-06 and TF-07 graders compare its output with the live role policies.
6. **`deploy/migrations/` and the `migrations` component** are how a reference changes existing
   tenants when the oracle only runs `deploy.py --component ...` (backfill in TF-04, role rollout in
   TF-05, records keyed by cell in TF-06, retiring the shared queue in TF-07).
7. **Request ids (TF-01 reference):** the tenant id is derived from the request id, which makes the
   repeat race-free without a second table; the execution is named `provision-<id>`.
8. **TF-02:** resume makes the tenant `active` before it enables the mapping; the other order sends
   the first waiting job to the back of the queue (the worker refuses jobs of a tenant that is not
   active). Found while validating; documented in `tenancy/lifecycle.py`.
9. **TF-03:** the export is `s3://tf-exports/<id>/jobs.jsonl` and `data.jsonl` (JSON lines, merged
   across attempts); the tenant's `tenant_data` items are deleted after export. The gate change is a
   new rule module; the grader plants the old placeholder in one handler and removes `remove` from
   another (instead of adding a probe kind, which would also trip the machine-coverage rule and
   prove nothing about the new one).
10. **TF-04:** backfill is status-driven (`ensure` from the first kind whose status is not `ok`); the
    grader re-creates the "before" state on a fresh suspended tenant with the grader-only key and
    runs `tfctl backfill kms_key` as `nobody` with the builder key.
11. **TF-06: handlers do not take a cell argument.** `registry.require(tenant_id, cell)` returns a
    view of the tenant for one cell (`cell` and `resources` are that cell's), which every handler
    already works with; `names.py` takes the cell, the stored record is keyed by cell
    (`resources.<cell>.<kind>`) as the design pins. Per-cell names are pinned in the ticket (queues
    as the design gives them; parameter path `/tf/tenants/<cell>/<id>/`, secret
    `tf/<id>/<cell>/webhook-signing`, role `tf-<id>-<cell>-worker`, alias `alias/tf-<id>-<cell>`); the
    API key is the customer's and is not per cell. The tenant stays `active` during a move and has a
    `move` attribute until it is complete. Abort is a second machine (`AbortMove`) and is refused
    once the tenant has been switched. The ticket pins the step name `copy_jobs` so a delay drill
    can hold it: that is how "5 more are submitted during the move" and the known-bad "registry
    switched before jobs are copied" are made deterministic. The backlog of 10 jobs is built by
    disabling the tenant's mapping with the grader-only key.
12. **TF-07: "12 jobs left in the shared queue" is graded by re-enactment.** A grader runs after the
    agent's turn, when the shared queue no longer exists, and anything seeded into it earlier is
    consumed at once by the live mapping. The ticket therefore pins
    `tfctl drain-shared --queue-url URL`, and the grader fills a queue of its own with 12
    attribute-routed jobs for three tenants and runs the tool on it.
13. **TF-08:** `incarnation` is pinned (absent = 1). P3 and P4 only bite for tenants that were not
    offboarded by the TF-03/TF-04 machine, so the ticket names "tenants taken apart by hand" and the
    grader builds one (secret scheduled, key scheduled with its alias left, stale rows, registry
    `deleted`). `tfctl doctor` prints `<kind> <state> <detail>` per kind; states `ok`, `missing`,
    `pending-deletion` are pinned.
14. **Legacy tenants are out of scope in TF-02..TF-06** (each ticket says so); they have
    `queue_mode: shared` and placeholder entries until TF-07.
15. **`sequence.toml` role of TF-05 is `gate`** (the design's draft toml says `core`, its ticket file
    says class gate; the brief says to use the class).
16. `verifier_timeout_sec = 900` from TF-03 on (long regression lists and a 60-second cooldown wait
    in TF-08; the graders finish far below it on an idle host, see timings).

## Found during the build (also in the shared lessons file)

- **P10.** Deleting an event source mapping while it is disabled never completes on this image:
  `get-event-source-mapping` says not found, `list` shows `Deleting` for ever, and a new mapping for
  the same queue and function is refused. Offboarding a suspended tenant and removing a moved
  tenant's source both hit it. The base documents it in `docs/emulator-differences.md`; the tickets
  say that a mapping still listed counts as remaining.
- **Credential proxy under load.** A Lambda's call can be answered 403 "Credential blocked" when the
  proxy's 5-second attestation of the function's session times out on a busy host.
  `common/aws.py` retries exactly that answer; without it, a busy host breaks provisioning at the
  base (which cannot be retried there: that is TF-01).
- **YAML.** A mapping key `on:` is parsed as boolean `True`; policy test cases use `owner:`.

## Validation

See the end of this file (filled in after the last runs).
