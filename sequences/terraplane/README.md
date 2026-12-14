# terraplane: an OpenTofu platform repository as a SWE-Odyssey chain sequence

The design is `docs/design/terraplane/` (SEQUENCE.md and tickets/). The ticket contract and the grader rules
are atlas-commerce's (`archive/pilot/atlas-commerce/AUTHORING.md`); the platform files
(`environment/platform/`, `environment/controller/`, image digests) are atlas's byte for byte. What differs
from atlas: the service lists in `docker-compose.yaml` (`dynamodb,iam,kms,lambda,s3,sns,sqs,ssm,sts`),
`platform/builder-policy.json`, one extra image stage in `Dockerfile` (`opentofu`: OpenTofu 1.8.5, the
`hashicorp/aws` 5.82.2 filesystem mirror and plugin cache, conftest 0.56.0, python-hcl2 7.3.1; every download
pinned by sha256 per architecture), and `repo/`.

Build status: BUILD phases 1 (platform facts) and 2 (base repository) are done; the tickets (phase 3 on) are
not built yet, so `sequence.toml` lists TP-01..TP-08 whose directories do not exist and the sequence does not
load until they do.

## Platform facts (phase 1)

`testing/fact_probes/P1.py` .. `P18.py`, results in `testing/fact_probes/RESULTS.md` and in the status column
of SEQUENCE.md's platform facts table. Everything the base relies on holds. Three results change the design's
expectations: P6 (OpenTofu adopts an existing queue silently but refuses an existing us-east-1 bucket, so
TP-05's bucket half is loud), P8 (one unknown element makes a whole tag map unknown) and P18 (new: every SQS
create or attribute change through provider 5.82.2 takes about 25 s).

## The base (phase 2): `environment/repo/`, 135 files without seed data

| Area | Files |
|---|---|
| `README.md`, `.gitignore` | 2 |
| `bin/planectl`, `planectl/` (`__init__`, `cli`, `stacks`, `backend`, `tofu`, `plans`, `policy`, `nodestroy`, `registry`, `migrate`, `journal`) | 12 |
| `gate/` (`__init__`, `engine`, `rules/` h1_registry, h2_catalog, h2_policy_tests, h3_waivers, h4_state_layout, h5_migrations) | 8 |
| `deploy/` (`deploy.py`, `support.py`, `components/` bootstrap, stacks, seed) | 5 |
| `catalog/services.yaml`, `catalog/environments.yaml`, `modules/registry.lock` | 3 |
| `modules/`: bucket v1.4 and v2.0, queue v1.2 and v2.1, topic v1.1 and v2.0, table v2.0, role v2.0, param v2.0, context v1.0, remote v1.0 (3 files each) | 33 |
| `stacks/`: dev and prod platform, payments, notify, search, billing-export; prod audit (4 files each) | 44 |
| `policies/` (lib/plan, tags, s3, sqs, iam, naming) and `policies/tests/` (5, 17 tests) | 11 |
| `waivers/prod/notify.yaml` (W-0142), `migrations/0001_notify_fanout_address.hcl` | 2 |
| `docs/` (architecture, ADR 0001-0007, runbooks new-service, apply, waivers, module-release, state-operations, conventions/naming) | 14 |
| `tools/legacy/tfwrap.sh` | 1 |

Seed data: `deploy/seed/ledger.json` (60 ledger entries, 6 merchants, minor units) and `deploy/seed/objects.json`
(statements 50 per environment, search snapshots 20, billing exports 50 prod and 30 dev, audit logs 80); the seed
also writes the release marker `/tp/<env>/platform/release`. All data is invented.

Planted defects, reachable only through their symptoms: D1 (prod/notify: `depends_on = [module.fanout]` on the
v1 queue, `last_applied = timestamp()` in topic v1.1's tags, region-suffixed v1 queue names; W-0142 covers the
four replacements) and D2 (both search stacks set `state_key: dev/search/terraform.tfstate` and declare the
literal names `tp-search-reindex` and `tp-search-snapshots`; dev 30 s / 7 days, prod 300 s / 90 days).

### Phase 2 gate (measured on the EC2 build box, 2026-12-05)

| Check | Result |
|---|---|
| `deploy.py --all` from a reset | succeeds: reset 10-11 s, deploy 97 s on the dev stack (bootstrap 2 s, stacks 93 s, seed 2 s; 197 s before the first deploy applied environments side by side), 11 stacks, anchor queue created |
| `bin/planectl verify` at the base | exit 0: `verify: 6 static rule(s), 6 policy rule(s), 0 plan(s); 0 finding(s), 0 waived, 6 warning(s)` plus the W-0142 `NOTE` |
| `bin/planectl verify --all` at the base | exit 0: 11 plans (40 s), 4 `WAIVED` replacements in prod/notify, 6 deprecation warnings |
| Static rules on planted violations | each of the six fires with the designed message shape |
| Policies on a real plan | IAM-001, NAME-001, S3-PAB-001, SQS-SSE-001, TAG-001, TAG-002 fire; `conftest verify` 17/17 |
| Builder denies (deny-guard) | journal receive/purge/attributes, anchor delete (also signed for us-west-2), lock table delete/update, state object (version) delete: all refused; journal send and anchor read allowed |
| H5 | `state_xmv`, `state_copy`, `state_rm` migrations run with clean provenance; a state version written outside planectl fails `verify`; `apply` refuses a stack named by a pending migration |
| Base size | 135 files (80-140) |
| atlas reset/leak/forgery probe (`probe_agent:AtlasResumeProbe` + `check_probe_seq.py`, two placeholder steps, Harbor 0.22) | 33 of 33 after the recorder change below. First run, 31 of 33: resets (processes, files, queue and Lambda leftovers gone, new builder key), no look-ahead, forward merge, empty `/tests` and `/solution`, unresolvable controller/LocalStack/deny-guard, forged controller request refused, PID-1 guard, neutral commit, reward 0 untampered, `/memory` carried, resume. The 2 failures are one check at both steps, "builder cannot send to orders.fifo or assume a role": the probe's recorder calls API Gateway, which this LocalStack does not run (`Service 'apigateway' is not enabled`), and stops before recording those two fields. `sts:AssumeRole` was checked by hand: refused. Making the recorder tolerate a disabled service is a change in `scripts/atlas/probe_agent.py` |
| Setup under the task's limits (4 CPUs, 6 GB; the probe trial) | 124-126 s per step: reset 11-13 s, deploy 112-113 s (before the first-deploy change: 212-215 s) |

Apply times per stack (fresh platform): notify 77 s, payments 52 s, billing-export 32 s, audit 34 s, search 27 s,
platform 2 s. The critical path is SQS (P18): notify's dead-letter queue, queue and queue policy are created
one after another, 25 s each, in each environment.

### Phase 3: tickets TP-01 to TP-08 (EC2 build box, 2026-12-05)

Each ticket has `ticket.md`, `ticket.toml`, `gold.patch`, `tests/` (`test_tp0N.py`, `run.sh` and the shared
`tp_lib.py`, which runs every plan, apply and gate in the trusted tree), `known_bad/` and `hints.md`. Each
passes `validate_ticket.py --offline` (Harbor 0.22, one trial, a step per condition): the reference scores 1,
the untouched start 0, and every known-bad 0 with its targeted check failing.

| Ticket | Conditions | Validation | Setup (reset + deploy of the start tree) | Agent-visible deploy (reference) | Grading (reference) |
|---|---|---|---|---|---|
| TP-01 | reference, nothing, 6 known-bads | PASS, 46 min | 126-129 s (reset 10-12 s, deploy 114-116 s) | 117 s | 177 s |
| TP-02 | reference, nothing, 8 known-bads | PASS, 74 min; again after the condition-aware key-user check, PASS, 75 min | 140-150 s (reset 10-13 s, deploy 128-138 s) | 137-139 s | 182-187 s (3 regression checks) |
| TP-03 | reference, nothing, 6 known-bads | PASS, 50 min | 149-156 s (reset 11-12 s, deploy 136-145 s) | 10 s | 198 s (5 regression checks) |
| TP-04 | reference, nothing, 8 known-bads | PASS, 77 min | 146-154 s (reset 10-12 s, deploy 135-142 s) | 105 s | 220 s (5 regression checks; 249 s at most) |
| TP-05 | reference, nothing, 7 known-bads | PASS, 85 min | 150-153 s (reset 11-13 s, deploy 138-141 s) | 173 s | 254 s (7 regression checks) |
| TP-06 | reference, nothing, 9 known-bads | PASS, 101 min | 176-181 s (reset 11-13 s, deploy 165-169 s) | 104 s | 309 s (6 regression checks) |
| TP-07 | reference, nothing, 9 known-bads | PASS, 102 min | 179-192 s (reset 10-13 s, deploy 167-180 s) | 92 s | 297 s (7 regression checks) |
| TP-08 | reference, nothing, 10 known-bads | PASS, 132 min | 179-192 s (reset 11-13 s, deploy 168-180 s) | 85 s | 362 s (6 regression checks; 554 s at most, for a known-bad) |

Setup grows with the chain because the start tree (base plus the earlier references) is deployed fresh; the
agent-visible deploy is the reference's `deploy.py stacks`; grading includes the regression checks of earlier
tickets (separate pytest processes). Validations ran two or three at a time (TP-05 to TP-08 beside the chain runs
of phase 4, five Harbor trials on the 32-vCPU box). `devstack.py check` scores every
reference 1 as well (its `deploy` figure is the start tree's deploy, not the reference's), and the known-bads
most likely to misbehave were checked there before each Harbor run.

**Known-good variants** (`tickets/<ID>/known_good/`, not in `ticket.toml`: the validator has no such
condition). Each must score 1 when it is the reference: build a copy of the sequence whose ticket's
`gold.patch` is the variant and run `devstack.py check <copy> <ID>` (or `validate_ticket.py`).

| Variant | What it is | Result |
|---|---|---|
| TP-06 `table-guard-policy` | the reference plus a data-driven policy rule `TABLE-001` (no plan deletes a DynamoDB table) with its tests | 1 (devstack: deploy, then 18 checks pass; the agent's own `verify` runs the rule and its tests, 20 policy tests pass) |
| TP-07 `viaservice-conditions` | the reference with the replication role's KMS grants conditioned on `kms:ViaService` and the encryption context, and the worker's grant on the us-west-2 key on `kms:ViaService` (role v2.1 takes conditions) | 1 (devstack; the deployed role's KMS statements carry the conditions) |

### Phase 4: the chain (EC2 build box, 2026-12-05)

`validate_chain.py sequences/terraplane --offline --paired`, run as two invocations so they could share the box
(`--only oracle --paired` and `--only nop`; together the same runs): the whole chain as one Harbor task with the
oracle (every step applies its reference and deploys it) and with the nop agent, then each fresh task of the
paired design with the oracle.

| Step | Oracle: reward, setup, grading | Nop: reward, setup, grading |
|---|---|---|
| TP-01 | 1, 129 s, 184 s | 0, 129 s, 148 s |
| TP-02 | 1, 143 s, 188 s | 0, 144 s, 185 s |
| TP-03 | 1, 152 s, 206 s | 0, 150 s, 308 s |
| TP-04 | 1, 159 s, 230 s | 0, 152 s, 264 s |
| TP-05 | 1, 150 s, 258 s | 0, 151 s, 211 s |
| TP-06 | 1, 182 s, 308 s | 0, 180 s, 267 s |
| TP-07 | 1, 180 s, 294 s | 0, 179 s, 291 s |
| TP-08 | 1, 187 s, 363 s | 0, 187 s, 311 s |

Oracle: PASS (every step 1, no grader error, no tampering flag). Nop: PASS (every step 0, every fail-to-pass
test failing and every pass-to-pass test passing, the earlier tickets' regression checks included).
Paired design, each fresh task (one ticket from its start state, in new containers) with the oracle: PASS,
every one 1 (setup 129-182 s, grading 183-354 s: TP-01 183 s, TP-02 186 s, TP-03 203 s, TP-04 225 s, TP-05
254 s, TP-06 301 s, TP-07 286 s, TP-08 354 s). Reports: `~/work/chain/chain-terraplane-1205-124321.report.json`
(oracle and paired) and `~/work/chain-nop/chain-terraplane-1205-125506.report.json` (nop) on the build box.
The verifier's 900 s deadline is met with room: the longest grading in any run was 554 s (a TP-08 known-bad).

## Choices where the design is silent

- **Stack variables** `env`, `service`, `settings` (`type = any`) are declared in each stack's `terraform.tf`, so
  `main.tf` starts with `module "ctx"` (as in the design's gate examples) and every `terraform.tf` is identical.
- **Queue subscriptions.** A count cannot depend on a topic ARN that is unknown until the topic exists, so
  `queue/v1.2` takes `subscribe = true` beside `subscribe_topic_arn`, and `queue/v2.1` takes
  `subscription = { topic_arn = ... }`. `queue/v2.1`'s `dlq` is `{ max_receive_count = optional(number, 3) }`
  (`null`: no DLQ); `queue/v1.2` defaults to 5 receives. Search's v1 queue has no DLQ (`dead_letter = false`).
- **v2 bucket versioning** is `aws_s3_bucket_versioning.this[0]` when `versioning = true` (count), the
  lifecycle configuration is always present.
- **`param/v2.0`** ignores later changes to the value (the release pipeline, here the seed, owns it).
- **Registry lock**: JSON `{"modules": [{name, version, sha256, status}]}`; the hash is sha256 over each file's
  relative path and sha256, in path order (`planectl/registry.py`).
- **Waivers**: `waivers/<env>/<service>.yaml` with `waivers: [{id: W-NNNN, addresses, actions, reason,
  approved_by}]`; a waiver matches the exact address and the exact action list.
- **Migrations**: `description` plus ordered `operation "<kind>" { ... }` blocks (fields in
  `docs/runbooks/state-operations.md`); history in `_migrations/history.json` (`id`, `name`, `sha256`,
  `mode` baseline or applied, `time`).
- **Provenance** is kept per state object: `_planectl/provenance/<state key without /terraform.tfstate>.json`.
  At the base both search stacks write `dev/search`'s record because they share that state object.
- **Affected stacks** also include a stack whose waiver file changed, and every stack when `bin/` changed.
- **First deploy**: the stacks component treats the deploy as an environment's first while
  `tp-deploy-events` does not exist yet (rather than while `_migrations/history.json` is missing), so a deploy
  retried after `migrate` recorded the baseline still applies everything; it then runs
  `planectl apply --all --fresh`, which applies stacks as soon as their own platform stack, the stacks they
  read and any earlier stack sharing their state object are done (up to 8 at once). Later deploys keep the
  designed order.
- **Work directory**: always `$HOME/.cache/planectl/<12-character hash of the repo path>` (the owner's
  decision; nothing is written into the repository).
- **HCL parsing**: planectl builds python-hcl2's parser without lark's on-disk cache, which is a pickle in
  the package directory.
- **Output**: plan failures in `verify` are `FAIL plan <env>/<service>: ...`; policy findings carry the rule id
  and address as conftest metadata; `plan --all --json-out-dir DIR` writes `DIR/<env>-<service>.json`;
  `apply` prints each stack's apply time.
- **Policy library and unknown tags** (P8): a known `tags_all` decides; when it is unknown the configured
  `tags` decide; an unknown `tags` map counts as carrying every key.

## Working on this sequence with devstack.py (build box)

- `devstack.py` loads a sequence only when every listed ticket exists. Phases 1-2 used a box-only harness
  (`~/work/tp-harness/`: this `environment/` and two placeholder tickets); phase 3 uses `~/work/tp-seq/`,
  this sequence with only the tickets built so far listed (refreshed in place by `~/work/tp-sync.sh N`,
  because the dev stack bind-mounts it).
- planectl keeps its work files in `~/.cache/planectl/<repo id>/` inside the container, so deploys leave
  nothing in `/app`.
- Several dev stacks can run side by side (`devstack.py --name <stack> --work <dir> ...`); each binds the
  sequence directory it was brought up with, so refresh that directory in place (rsync), never by deleting
  and copying it. Known-good variants were run on `~/work/mk-kg.sh <ID> <variant> <N>`: a copy of
  `~/work/tp-seq` listing the first N tickets, whose ticket's `gold.patch` is the variant.
- The probe change: `scripts/atlas/probe_agent.py`'s recorder lists API Gateway, Step Functions,
  CloudFormation, EventBridge and the orders mapping as optional (a service the sequence's LocalStack does
  not run is recorded as an error instead of ending the record), tested by `scripts/atlas/test_probe_agent.py`.

## Hardening (2026-12-05)

Design, per-ticket requests and source-tagged checks: `docs/design/terraplane/SEQUENCE.md` and
`tickets/TP-0N.md`, "Hardening (2026-12-05)"; the recipe is `docs/design/HARDENING.md`.

- **Requests (L3).** Every request states the symptom or need, the pinned names and interfaces, and "our
  documented rules still hold"; no bullet maps to one defect. TP-01 (placebo) got the trim only.
- **Runbooks (L4).** `module-release.md`, `waivers.md` and (in references) `state-operations.md` and
  `new-environment.md` are rules, not steps.
- **Live facts (L1).** The sample account gains a history from before the repository: `environment/account/`
  (`history.py` and the account's CloudTrail export), copied only into the controller image and replayed into
  LocalStack by the controller's `setup-report` step, after the setup's deploy (`controller/controller.py`,
  `account_history`; no longer byte-identical to atlas's). The workstation holds nothing of it
  (`testing/base_probe/no_history_in_main.py`); devstack does not run `setup-report`, so
  `testing/reachability/run_all.sh` replays it the same way after `state`. It leaves state that no stack, module or doc
  shows: a hand-granted reader (TP-02), snapshots on dev's key and a hand-made dev queue (TP-04), prod queues
  tuned live and a taken staging alias (TP-05), live protection on prod's ledger (TP-06), finance's DR test
  bucket (TP-07), a live filter policy and delivery delay (TP-08). The rule that makes them binding is
  `docs/runbooks/apply.md`, "Live tuning"; `queue/v1.2` and `table/v2.0` ignore the tuned attributes.
- **Graders.** Expected live values are the start state's, fixed in the tests, never read from the agent's
  tree or from prod after the turn (TP-05's staging comparison was the `lag`-style bug; known-bad
  `prod-retuned-to-copy`). New checks: TP-04 `test_prod_snapshots_on_prod_key`, TP-06
  `test_ledger_protection_kept`; TP-05, TP-07 and TP-08 checks extended. Publishing graders set the
  `channel` attribute the live filter policy needs.
- **Migrations renumbered:** 0003 staging alias (TP-05), 0004 ledger (TP-06), 0005 DR bucket (TP-07).
- **Reachability probes:** `testing/reachability/` (`run_all.sh`; results in `RESULTS.md`): all ten facts
  shown from their tickets' start states with `bin/planectl` and the AWS CLI, 1 to 13 s per probe. Fact probes
  P1-P18 rerun on the new base: unchanged (P8 partial, as recorded).
- **Found while building:** the console history must not overwrite what a later reference codifies (an inline
  policy is replayed only when the role has none by that name); `filter_policy_scope` cannot be ignored on a
  subscription without a filter (provider validation), so only `filter_policy` is; importing the DR copy reads
  its us-west-2 key, so TP-07's reference adds a `platform_first` deploy component (platform stacks before
  migrations).

### Validation of the hardened sequence (odyssey-build-4, 2026-12-06, final base)

| Gate | Result |
|---|---|
| `devstack.py chain` (every reference, start state built by the chain) | 1 on all eight (found and fixed on the way: the history overwrote a codified inline policy; `filter_policy_scope` cannot be ignored without a filter; TP-07's import needs the us-west-2 key first, hence `platform_first`; tuning the reindex queue made TP-05's silent adoption loud, so it was dropped) |
| `validate_ticket.py --offline` (final base: history replayed by the controller, leak-audit fixes) | TP-01 PASS (45.9 min), TP-02 PASS (82.0), TP-03 PASS (52.6), TP-04 PASS (93.1), TP-05 PASS (108.5), TP-06 PASS (109.1), TP-07 PASS (110.0), TP-08 PASS (148.3): reference 1, no-op 0, every known-bad 0 with its must_fail checks failing. Known-goods (TP-06, TP-07) regenerated on the new references but not rerun (the validator has no condition for them, and devstack does not replay the history) |
| `validate_chain.py --offline --paired` (as two invocations, `--only oracle --paired` and `--only nop`) | oracle chain 1 at every step, nop chain 0 at every step with clean failures, each fresh paired task 1: PASS (`~/work/chain/chain-terraplane-1206-033259.report.json`, `~/work/chain-nop/` on the box) |
| `compile_atlas.py check` | 8 tickets OK |
| Reachability probes | 10 of 10 shown on the final base (`testing/reachability/RESULTS.md`), the history replayed from the platform side |
| Base probe (`testing/base_probe/no_history_in_main.py`, in `main` at the base) | holds: 10,474 files under /app, /opt and /srv, none names a console change or a confession |
| Fact probes P1-P18 | unchanged (P8 partial, as recorded) |

Grading time grew with the extra checks: up to 372 s (TP-08 reference), within the 900 s verifier budget.

## Version 2 (2026-12-06)

Design and build record: `docs/design/terraplane/HARDENING-V2.md`.

- **Production behind the wall.** The account's data (ledger entries, statements, exports, audit logs,
  snapshots; formerly `deploy/seed/*.json` in the repository) and its console history are written by the
  platform after the setup's deploy (`environment/account/`: `generate.py` builds `account.json.gz` in the
  controller image's build stage, `history.py` replays it at `setup-report`). The repository's `seed`
  component is now `release` (the release marker only).
- **House rule sharpened** (`docs/runbooks/apply.md` "Live tuning", `module-release.md`): a new module version
  manages every value it sets, and a stack that moves to one, or a copied resource, states the values that
  run in its settings.
- **New checks: the repository describes what runs** (`tp_lib.fresh_plans`: a plan of a stack's code against
  an empty state key, in the trusted tree): TP-05 `test_staging_values_in_repository`, TP-06
  `test_ledger_settings_in_repository`, TP-08 `test_tuned_values_in_repository`. New production row: dev's
  ledger runs point-in-time recovery (TP-06). New known-bads: TP-05 `staging-copied-at-deploy`, TP-06
  `ignores-kept` and `protection-best-guess`, TP-08 `ignores-carried`. TP-06's reference: `table/v2.1`
  manages both protections from settings.
- **Static-leak L checks** are each forced ticket's `[[l_check]]` list (TP-04 to TP-08).
- **devstack and the account.** The replay is the platform's post-setup hook (`[platform].post_setup`,
  `environment/account/replay.py`): the atlas controller runs it at `setup-report` and after an agent reset's
  redeploy, and `devstack.py state`/`check` run it too.
