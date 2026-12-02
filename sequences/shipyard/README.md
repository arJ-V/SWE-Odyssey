# shipyard

A chain sequence of eight tickets on one system: an internal release platform (`shipctl` and its
control plane) for four small Lambda services, on LocalStack Community 4.14.0. The product
under test is the deploy tool itself. Every ticket changes how releases work, so each adds
procedure that every later release has to follow: deploys become reliable (SY-01), get a canary
(SY-02), rollback (SY-03), a leased lock (SY-04), typed layered configuration (SY-05) and
dependency ordering (SY-06); the legacy push path is removed (SY-07); and drift detection at
the end has to understand all of it (SY-08).

The ticket contract and the grader rules are atlas-commerce's
(`sequences/atlas-commerce/AUTHORING.md`); this file records what is specific to shipyard.
Design: `design/shipyard/`. Sequence id `shipyard`, ticket prefix `SY`, tool `shipctl`.

## The system (base repository, `environment/repo/`, 89 files)

| Component (`deploy/components/`) | Resources | Role |
|---|---|---|
| `artifacts` | S3 `sy-artifacts` | `builds/<service>/<sha256>.zip`; from SY-03 also `snapshots/` |
| `shared_infra` | CloudFormation stack `sy-base` | bus `sy-events`, queue `sy-release-log`, artifact bucket policy; parameters in `infra/sy-base.params.yaml` |
| `control` | DynamoDB `releases` (PK `service`, SK `release_id`), `locks` (PK `service`, TTL `expires_at`) | release records, deploy lock |
| `events` | rule `sy-release-log` (bus to queue) | every platform event is kept in the queue |
| `config` | SSM `/shipyard/<svc>/<layer>/config/*`, secrets `shipyard/<svc>/<name>` | starting values from `config/` |
| `services` | Lambdas `svc-cart`, `svc-pricing`, `svc-search` (alias `live`), `svc-notify` (legacy, `$LATEST`) | created with an imported release history (three versions and records each); later runs release through the pipeline |
| `edge` | REST API `EdgeAPI`, stage `prod`, one route per service | integrations through stage variables; `/notify` names the function directly at the base |

`shipctl` runs the pipeline in the operator's own session with the operator's credentials
(there is no deploy server): `pipeline/runner.py` takes the lock, writes the release record and
runs the stages of `pipeline/stages.yaml`. Base commands: `deploy <svc>`, `push --force <svc>`,
`status`, `history`, `verify`; commands are modules in `cli/`, found by listing the directory.

House mechanisms and their gate rules (`gate/rules/`, static, no AWS call):

| | Mechanism | Rule | ADR |
|---|---|---|---|
| H1 | release manifest `services/<svc>/release.yaml` | `H1-release-manifest` | 0001 |
| H2 | stages are data, each with `run` and `rollback` | `H2-pipeline-stages` | 0002 |
| H3 | configuration resolved at release time, baked into the version | `H3-config-contract` | 0003 |
| H4 | deploy lock (documented as lease with heartbeat; base implements less) and alias changes only inside the pipeline | `H4-lock-discipline` | 0004, 0006 |
| H5 | release record for every change, event contracts | `H5-records-and-events` | 0005 |

Rules added by references: `H6-dependencies` (SY-06), `H7-edge-routes` (SY-07).

## The chain

| ID | Kind | Title | Reference deploys | F2P | P2P | Regression | Known-bad |
|---|---|---|---|---|---|---|---|
| SY-01 | debug | Deploys fail at random and sometimes ship old configuration | `services` | 4 | 4 | 0 | `fixed-sleep`, `health-after-shift`, `waits-only` |
| SY-02 | feature | Canary stage | `services` | 4 | 4 | 3 | `no-rollback`, `weights-left`, `promote-on-zero` |
| SY-03 | feature | Rollback | `services` | 3 | 3 | 5 | `alias-only`, `secret-rewritten` |
| SY-04 | debug | A crashed deploy blocks a service for good | `services` | 4 | 4 | 3 | `ttl-only`, `no-heartbeat`, `read-then-write` |
| SY-05 | change | Typed configuration with defaults | `config`, `services` | 6 | 3 | 6 | `rollback-env-level`, `one-page` |
| SY-06 | feature | Dependency-aware releases | `services` | 4 | 3 | 6 | `newest-record`, `parallel-all` |
| SY-07 | removal | Remove the legacy push path | `config`, `services`, `edge` | 6 | 3 | 6 | `no-stage-deployment`, `old-permission-left` |
| SY-08 | incident | Live state no longer matches the last release | `services` | 3 | 3 | 7 | `repair-by-redeploy`, `stack-update-unconditional` |

Each ticket's grader drives the repository's own `bin/shipctl` (see "How grading works"), reads
the outcome on the live platform with the grader-only key, checks `shipctl verify` on the
grading copy, that live code is what the repository builds, and that the gate's own source is
unchanged except where the ticket says so.

## Fact ledger

Platform facts (probes and observations in `testing/fact_probes/RESULTS.md`):

| Fact | Where a fresh agent finds it | Required by | Revealed by |
|---|---|---|---|
| P1 a function is busy after an update; a second update in the window is refused | the conflict error itself; `support.wait_function`, `lambda_ops.wait_ready` (used by the seed and the push path, not by `publish`) | SY-01 | SY-01 |
| P2 a version is immutable and includes its environment; an unchanged publish returns the existing version | ADR 0003 ("a published version keeps the environment it was published with"); experiment | SY-01, SY-03 | SY-01 |
| P3 an alias can split traffic by weight (here: weights can only be set by replacing the alias; routing is random per call) | ADR 0006, `lambda_ops.set_alias_weights` | SY-02 | SY-02 |
| P4 TTL deletion is lazy (here: never) | experiment (an expired lock item stays); ADR 0004 names `expires_at` as the TTL attribute only | SY-04 | SY-04 |
| P5 an integration change needs a new stage deployment (which drops stage variables unless passed again); permissions are per qualifier | experiment; `docs/runbooks/edge.md`, ADR 0007 describe the stage variables | SY-07 | SY-07 |
| P6 a stack update with nothing to change is an error | experiment; the base `shared_infra` component avoids the call instead of handling the error | SY-08 | (none) |
| P7 secrets have staged versions; `AWSCURRENT` can be moved back | experiment | SY-03 | SY-03 |
| P8 `PutEvents` reports refused entries in the response | `common/events.py`, ADR 0005 | (none; base behaviour) | (none) |
| P9 `GetParametersByPath` returns ten per page | experiment (`svc-search` goes from 9 to 14 keys, 12 under one path) | SY-05 | SY-05 |

House facts:

| Fact | Where it lives | Required by | Revealed by |
|---|---|---|---|
| H1 manifest; `common/` and the manifest are part of every artifact | ADR 0001, README "Packaging", gate | SY-05, SY-06, SY-07 | SY-01 (packaging), SY-05 |
| H2 stage registration and rollback rule (the runner undoes completed stages only) | ADR 0002, `pipeline/runner.py`, gate | SY-01, SY-02, SY-06, SY-07 | SY-01, SY-02 |
| H3 config contract (resolved before publishing, hash, values in the version) | ADR 0003, `common/config.py` | SY-01, SY-03, SY-05, SY-08 | SY-01 |
| H4 lock discipline (lease, owner token, alias changes only under the lock) | ADR 0004, `pipeline/lock.py`, gate | SY-04, SY-06, SY-08 | SY-04 |
| H5 release records and event contracts (frozen contract versions) | ADR 0005, `docs/release-records.md`, gate | SY-02, SY-03, SY-06, SY-08 | SY-01, SY-02 |
| config snapshot rule (every successful release stores values and secret versions) | ADR 0008 (added by SY-03's reference) | SY-05, SY-08 | SY-03 |
| fallback rule (environment, `_default`, manifest default; hash over parsed values; snapshot keeps the layer) | ADR 0003 as changed by SY-05's reference | SY-08 | SY-05 |
| plan ordering | ADR 0009 (added by SY-06's reference) | (none) | SY-06 |

## How grading works here

- The product is a command-line tool that changes AWS state with the operator's key, so the
  graders run it: `tests/sy.py` (the same file in every ticket)
  starts `bin/shipctl` as `nobody` on a private copy of the grading tree with a credentials
  file that holds the builder key only, and can kill or freeze it (`SIGKILL`, `SIGSTOP`).
  The agent's code never runs in the grader's process or with the grader's key.
- Inputs are the verifier's: parameters, secrets, stack parameters and alias weights are set
  with the grader-only key, and "verifier-supplied builds" are edits to the copy of the tree
  (a handler that fails its health check, a manifest with another release number, a 32 MB data
  file, settings with a slow canary).
- Outcomes are read with the grader-only key (alias, versions, release records, lock item,
  SSM, Secrets Manager, CloudFormation, the release log queue) and over plain HTTP at the edge.
- Protected path (builder policy Deny): `sqs:SendMessage` on `sy-release-log`, so log entries
  can only come from the bus. Nothing else is denied: the pipeline itself runs as the builder,
  so every table and bucket it writes must be writable by the builder. What keeps a check
  honest is that it drives a fresh release at grading time and compares records with live state.

- **SY-04, deploys started together.** The grader releases sixteen deploys at once: each one is
  started, loads its libraries and waits for a start signal, so all of them reach the lock within
  a few milliseconds. Every new release record counts, not only those with stages, and records
  that start in the second another one ends count as overlapping. Without that, a lock taken with
  a read and a separate write (the `read-then-write` known-bad) scored 1 on a quiet host: the
  second holder noticed within a second that it had lost the lock and stopped, inside the
  one-second resolution of the record times.

## Validation

No model was run. Every number below is from 2026-11-25, on a laptop (Docker Desktop, 8 CPUs, 15.6 GB), one sequence at a time.

Dev stack (`devstack.py chain`): the reference scores 1 on all 8 tickets in 4 full passes; doing nothing scores 0 on all 8 with every fail-to-pass test failing cleanly and every pass-to-pass test (regression checks included) passing; all 19 known-bads score 0 and fail the checks they target.

Harbor 0.22 (`validate_chain.py --paired`): oracle 1 and no-op 0 on every step of the whole chain, and oracle 1 on each fresh task (one ticket from its start state, in new containers), with no grader error, tampering flag or exception.

| ticket | known-bads | setup (s) | grade, reference (s) | grade, nothing done (s) | fresh task: setup / grade (s) |
|---|---|---|---|---|---|
| SY-01 | 3 | 13 | 31 | 9 | 12 / 31 |
| SY-02 | 3 | 17 | 21 | 9 | 14 / 21 |
| SY-03 | 2 | 17 | 20 | 14 | 13 / 19 |
| SY-04 | 3 | 16 | 119 | 131 | 14 / 119 |
| SY-05 | 2 | 17 | 25 | 19 | 12 / 24 |
| SY-06 | 2 | 17 | 19 | 16 | 14 / 19 |
| SY-07 | 2 | 17 | 16 | 16 | 12 / 16 |
| SY-08 | 2 | 16 | 18 | 12 | 12 / 18 |

The hint test, the knowledge probe and fresh model runs (`design/BUILD.md`, phase 5) have not been done.

## Decisions where the design was silent

- **Where the pipeline runs.** In the workstation, as a CLI with the builder key; release
  records and locks are therefore not protected data (see above).
- **Configuration delivery.** Values are resolved from SSM by the pipeline and put into the
  version's environment (`SY_CONFIG`, `SY_CONFIG_HASH`); services read them at start-up through
  `common/config.py`. Secrets are fetched by the service at cold start and never enter the
  environment. So a version is immutable in code and configuration (P2), and what a rollback
  must additionally restore is SSM (for the next deploy) and the secret's current version.
- **Release ids** are `<UTC timestamp>-<4 hex>`; `release_number` is a manifest field already
  at the base (3 for the three seeded services), recorded with every release. SY-06 adds only
  `depends_on`.
- **Records** are written when a deploy starts (`in_progress`) and finalised by the `record`
  stage or the failure path; statuses `succeeded`, `failed`, `unchanged` (SY-01), `abandoned`
  (SY-04).
- **Seeding** is `tools/seed.py`: three published versions and three `import` records per
  service, no invocation, not through the pipeline (the base pipeline is the defect of SY-01
  and must not be on the setup path). 9 release records at the base (12 after SY-07 adds
  svc-notify's one); the design's "three releases per service" was followed rather than
  BUILD.md's generic "at least 50 records".
- **`shipctl` discovers commands** by listing `cli/`, so no reference edits `bin/shipctl` and
  every grader can require it unchanged.
- **Read commands take `--json`**; graders read tables directly and use `--json` only for
  `plan`, `lock status` and `drift`, whose shapes the tickets pin.
- **Source labels** of a config value: `environment`, `default`, `manifest`.
- **Drift kinds** (`alias_version`, `alias_weights`, `code_hash`, `config_value`,
  `config_source`, `secret_version`, `stack_parameter`) are pinned in SY-08's ticket.

## Deviations from the design, and why

- **`canary_checks` defaults to 120, not 30.** Alias routing on this emulator is random per
  call. At a weight of 10%, 30 calls miss the new version entirely with probability
  0.9^30 = 4.2%, and the ticket requires a canary that reached nothing to fail, so the
  reference itself would fail one canaried release in 24. At 120 calls the chance is 3e-6.
  Graders that shorten a canary raise `canary_weight` to 0.5 in their copy of the settings.
- **P3 fallback.** The design's fallback for unusable alias weights is a router shim. Weights
  are honoured here; what fails is `update_alias` with weights on an existing alias
  (`InternalError`, an emulator bug). The base therefore ships `lambda_ops.set_alias_weights`,
  which deletes and re-creates the alias (5-15 ms in which `<fn>:live` does not resolve), ADR
  0006 documents it, and every edge client (`tools/call_service.py`, the graders) makes a
  second attempt on a 5xx. "Reachable throughout" in SY-07 is graded with that client.
- **P1 as the base defect of SY-01.** On this emulator a too-early update is refused (the
  conflict is real) but a too-early `publish_version` is not, so "publishing early captures the
  old state" cannot be reproduced as a race. The stale-configuration symptom is built on P2
  instead: the base `publish` stage calls `update_function_code(Publish=True)` and applies the
  configuration afterwards, so the version it releases has the previous configuration whenever
  the configuration update goes through; when it does not, the deploy dies with the conflict
  error. On this host the conflict happens on nearly every base deploy that changes
  configuration (not one in five overall), and never on a code-only deploy.
- **SY-01 has one check the design does not list**, a build with a 32 MB data file plus a
  configuration change. It is what makes the design's "fixed sleep" known-bad (50 ms here)
  fail for its own reason: the busy window grows with the artifact (about 7 ms per MB).
- **SY-03, the design's remark on the alias-only known-bad** ("the version reads parameters at
  start, so values are B's after a cold start") does not apply as written: parameters are in
  the version's environment. What a version reads at start is its secret. The alias-only
  variant fails because the parameters and the secret's current version, read directly, are
  still B's. From SY-05 on, rollback verifies each key's layer and stored text after restoring
  instead of the hash (the hash cannot tell layers apart).
- **SY-04.** The "60 s canary" is a 30 s canary (1.5 times the 20 s lease) to bound grading
  time. Added: a deploy frozen with SIGSTOP past its lease and then resumed must not change
  what the deploy that took over released (the design's "must stop before changing anything
  further" as a check), and the dead deploy's record status `abandoned` is pinned. The
  `read-then-write` known-bad is caught by starting sixteen deploys together, four rounds; one
  round catches it about two times in three (measured 7/10 and 6/10), so detection is about
  99%, not certain.
- **SY-06.** `release_number` is not a new manifest field (see decisions). `deps` is the first
  stage. `shipctl plan` lists services whose built artifact differs from the code hash of
  their live release.
- **SY-07.** "Succeeds before, during and after": a grader runs after the agent, so "during
  the agent's change" cannot be observed. Graded instead: the route answers through the alias
  afterwards, and keeps answering 200 while the grader's own canaried release of `svc-notify`
  runs. "First pipeline release recorded with a canary" is read from the oldest `deploy`
  record of the service.
- **Seed size.** Three imported releases per pipeline service (9 records at the base), as the
  design says, not the generic 50 of BUILD.md.
- **Not run.** BUILD.md Phase 5 (model screening) is skipped by instruction; the atlas
  reset/leak/forgery probe of the Phase 2 gate was not run against this environment (the
  platform files are byte-identical copies of atlas's).

## Known limits

- **Grading time depends on host load.** Every check is a real `shipctl` run (a Python start,
  a Lambda cold start per new version, 120 canary calls). SY-04 and SY-08 have
  `verifier_timeout_sec = 900`; the others 600. See the timings above.
- **Warm containers.** Every version a check invokes keeps a Lambda container (35-80 MB) for
  ten minutes. SY-01's twenty-deploy check deletes the versions it created; others do not.
- **The tool under test writes the records the graders read.** Release records and the lock
  table are writable by the builder key by construction. Graders cross-check records against
  live state (alias, version hashes, parameters, secret versions) wherever a second source
  exists; a field with no second source (`canary.counts`, `started_at`) is taken as written.
- **IAM is not enforced by the emulator.** SY-07's permission requirement is checked on the
  resource policies, not by an AccessDenied.
- **`read-then-write` known-bad of SY-04** is detected with probability of about 99% (above).
- No model has run any ticket; solve rates and the hint test are unknown.
