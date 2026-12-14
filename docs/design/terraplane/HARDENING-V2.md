# terraplane hardening, version 2: design

Status: design and build, 2026-12-06. Sections 0-8 are the design; "v2 build" at the end records what was
built from it. Unlike relaybox and pgshift, terraplane already had a first wall when this design was
written: the account history lived only in the controller image and reached LocalStack at
`setup-report` (SEQUENCE.md, "Hardening (2026-12-05)", and the leak audit of 2026-12-06). This design
judges that wall and the cruxes behind it by the version-2 criterion (patch pass rate, PRINCIPLES 7.8),
finishes the wall, redesigns the cruxes a careful generic fix passes, and plans the growth.

Sources: [HARDENING.md](../HARDENING.md) section 7, [PRINCIPLES.md](../../PRINCIPLES.md) sections 6 and 7
(7.8 as amended 2026-12-06), [PORTFOLIO-REVIEW-1.md](../PORTFOLIO-REVIEW-1.md), [LEAK-AUDIT.md](../LEAK-AUDIT.md)
(terraplane rows), [PLATFORMS.md](../PLATFORMS.md), [SEQUENCE.md](SEQUENCE.md) and `tickets/`, the relaybox
reference ([relaybox/HARDENING-V2.md](../relaybox/HARDENING-V2.md), its pilot and `testing/`), the pgshift v2
design, and the start trees, golds and graders in `sequences/terraplane/`.

## 0. Summary

- **What already holds.** The leak audit's answer key (`cloudtrail.json.gz` in the workstation image,
  replayed by a deploy component in the repository) is gone: the export is copied only into the
  controller image and replayed by the controller after the setup's deploy. Verified for this design
  (section 1): the `agent` stage builds `FROM opentofu` (`FROM toolchain`), never from the controller
  stage; `main` mounts only `/shared` (read-only), the logs and the controller socket volume; no file in
  the repository or any gold names a console change; `testing/base_probe/no_history_in_main.py` holds.
- **What did not.** Judged by patch pass rate, most "live" facts of version 1.5 are defeated by a careful
  generic fix written from the repository. The house's own "Live tuning" rule
  (`docs/runbooks/apply.md:36-43`) lists exactly which attributes may differ live, and the v1 modules'
  `ignore_changes` lists show them again. A reader who copies the ignores into the new module version
  (TP-06, TP-08), or copies prod's live values onto staging at deploy time (TP-05), keeps everything
  running as it ran without knowing a single value. TP-06's and TP-08's L checks were pass-to-pass, so
  that over-fix passed them by construction. TP-02's hand-granted reader needs `kms:Decrypt` on prod's
  key, which every writer of a prod bucket plausibly has anyway (one key per environment). TP-04's
  request names the data written under dev's key, so "re-encrypt whatever is on dev's key" passes.
- **Finishing the wall.** Production *data* leaves the repository too: the ledger entries and the
  statements, exports, audit logs and snapshots that `deploy/components/seed.py` wrote from
  `deploy/seed/*.json` are now written by the platform, with the console changes, at `setup-report`. The
  CloudTrail export is no longer committed: `environment/account/generate.py` builds it, with the
  data, in the controller image's build stage (ruling 2). The repository keeps a release-marker
  component.
- **Forced cruxes keyed to production values.** One house rule is sharpened (a new module version
  manages every value it sets; a stack that moves to one, or a resource that is copied, states the value
  that runs in its settings) and each late ticket gains a check that **the repository describes what
  runs**: a plan of the stack's code against an empty state must produce the live values. A reader
  without the values cannot write them; one who keeps the ignores or copies at deploy time fails it.
  Where a guess could hit (TP-06's protections: "prod protected, the rest not"), production holds a row
  the guess gets wrong (dev's ledger runs point-in-time recovery since a restore drill).
- **Labels.** Forced: TP-04 (the hand-made dev queue), TP-05 (prod's tuned outbound values; the taken
  staging alias), TP-06 (each ledger table's live protection), TP-07 (finance's hand-made DR bucket),
  TP-08 (prod's live delay and filter policy). Pressure: TP-02 (the hand-granted reader), TP-03 (both
  causes show in a plan). Placebo: TP-01. TP-04's snapshots under dev's key are pressure inside a
  forced ticket. The probe decides; any forced crux with a passing read-only patch is relabelled.
- **Growth** from 241k characters (after the data left) to about **1.15 M** (section 3.5): ten more
  services, house tools, policies, modules, docs, tooling and tests, each a consumer some ticket must
  keep whole.
- **Platform.** Nothing in `scripts/atlas` changes. Two needs are described (section 3.4): devstack does
  not run `setup-report` (a sequence-side wrapper, `testing/devstack_tp.py`, stands in), and the
  controller's divergence from atlas's must be reconciled with the agent-reset work.

## 1. What leaks in the current tickets

**The leak audit's fix, verified (2026-12-06).** `environment/Dockerfile:43-47` copies `account/` into the
controller stage only; the `agent` stage starts `FROM opentofu`, which starts `FROM toolchain`, so no layer of
the workstation holds `/opt/terraplane-account`. `docker-compose.yaml` mounts into `main` only `shared:/shared:ro`,
`ctl:/run/atlas-ctl` and the two log directories; `environment/platform/` and `environment/account/` reach
only the controller and the guards. `rg` over `environment/repo` and every gold for the records' ids, actors,
names and values (`finance-reconciliation`, `statements-dr`, `dr-test/`, `tp-staging-data`,
`tp-dev-search-reindex`, `channel`, `okafor`, `lindqvist`, `index-001`) finds only `docs/runbooks/apply.md`'s
general list of tunable attributes and `modules/table/v2.0`'s ignore list (code). W-0142's reason is neutral.

**What the version-2 criterion finds.** For each L fact of version 1.5: the careful generic fix a reader writes
from the start tree, and whether it passes the fact's L check.

| Ticket | L fact (v1.5) | Careful generic fix from the repository | Passes the L check? |
|---|---|---|---|
| TP-02 | finance's inline read grant on prod's billing-export writer | give each role that writes a bucket `kms:GenerateDataKey` and `kms:Decrypt` on its environment's key (multipart uploads need both) | **yes**: the writer reads prod statements on the same key |
| TP-04 (a) | three snapshots under dev's key in prod's bucket | a deploy step that re-encrypts every object of prod's bucket that is on dev's key (the request says "the data it wrote while it ran on dev's settings") | **yes** |
| TP-04 (b) | hand-made `tp-dev-search-reindex` (60 s, two messages), in no state | create dev's queue from the stack | no: `QueueAlreadyExists` |
| TP-05 (a) | prod's outbound queue tuned live (14 days, 10 receives, 15 s) | a deploy step that copies prod's live attributes onto staging's queue after the apply (the queue module ignores them, so plans stay empty) | **yes** |
| TP-05 (b) | `alias/tp-staging-data` taken, pointing at prod's key | create staging's alias in staging/platform | no: `AlreadyExists` |
| TP-06 | prod's ledger: deletion protection and PITR set live | `table/v2.1` copied from `v2.0` with its ignore list | **yes** (and the check was pass-to-pass) |
| TP-07 | finance's DR test bucket holds the copy's name (three objects) | create the copy in us-west-2 | no: `BucketAlreadyOwnedByYou` |
| TP-08 | prod's 15 s delay and `channel` filter policy | `queue/v2.2` keeping v1.2's ignore list | **yes** (pass-to-pass check) |

So version 1.5's forced set was TP-04 (b), TP-05 (b) and TP-07; the rest leaked to the over-fix the house's
own documents suggest.

## 2. Design rules for version 2, as they apply to terraplane

The relaybox rules (its section 2) hold. For terraplane in particular:

1. **The account is production.** Anything that happened in the AWS account before the base commit, data
   included, is written by the platform after the setup's deploy (controller, `setup-report`), never by the
   repository's deploy, and never described by a file `main` can read.
2. **A forced crux needs a production value the code does not list** (pilot lesson 1). Here the values are
   attribute values (a delay, a filter, a protection flag) and objects (a queue, an alias, a bucket). The
   check that makes them binding is **"the repository describes what runs"**: a plan of the stack's code
   against an empty state produces the live value. It is the request's standing sentence ("what is deployed
   must be exactly what the repository describes") made into an observation, and the sharpened Live tuning
   rule (section 3.2) is its house source.
3. **No guessable values.** Where a value is one of two, production holds a combination the best-practice
   guess gets wrong (TP-06). A crux is never "which of the attributes in the ignore list" (pilot lesson 2):
   the list is public; the values are not.
4. **Pass-to-pass checks pass at the base** (lesson 3): every new check is fail-to-pass or holds at the start.
5. **Graders never contradict a house document** (lesson 4): the new checks rest on `apply.md`'s Live tuning
   section and `module-release.md`, both visible from TP-01 on.
6. **Requests** stay as hardened (symptoms and outcomes, pinned names, no rule numbers); none changes here.

## 3. Base changes

### 3.1 The repo/runtime wall

#### How state is rebuilt today

- **Setup** (`scripts/atlas/templates/setup.sh`): the controller restarts LocalStack, the proxy and the
  deny-guard (LocalStack has no persistence, so a restart empties the account) and issues a new builder key;
  setup.sh rebuilds `/app` (base plus earlier golds) and runs `python3 deploy/deploy.py --all` (bootstrap,
  migrations and every stack, the anchor queue, then the seed). It then calls `setup-report`, where
  terraplane's controller replays the account history into LocalStack (`account_history`).
- **Grading** has no reset on atlas: graders read the account as the agent left it.
- Before this design the *history* was platform side, but the *data* (ledger entries, statements, exports,
  audit logs, snapshots) was written by the repository's own `seed` component from `deploy/seed/*.json`.

#### What moves out, and where it goes

| Before | Version 2 | Mechanism |
|---|---|---|
| `deploy/seed/ledger.json`, `objects.json` (60 ledger entries; 280 objects in six buckets) | `environment/account/production/` | written by `history.py` (production phase) at `setup-report`, wherever the table or bucket exists |
| `deploy/components/seed.py` | `deploy/components/release.py` (the release marker only: the platform stacks create the parameter, the release pipeline owns its value) | repository |
| `environment/account/cloudtrail.json.gz` (committed, 436 records) | built by `environment/account/generate.py` in the controller image's build stage: `account.json.gz` = `{"Production": ..., "Records": [...]}`, deterministic (fixed seed) | Dockerfile, target `controller` |
| (new) dev ledger point-in-time recovery, from a 2026-02 restore drill | a CloudTrail record in `generate.py` | replayed like the others |

#### The production world (contents)

At every start state, after the deploy:

| Area | Contents | Used by |
|---|---|---|
| Data | 60 ledger entries in each of dev's and prod's ledger tables; 50 statements per environment, 20 search snapshots, 30 and 50 billing exports, 80 audit logs | every ticket's data checks |
| IAM | inline `finance-reconciliation` on `tp-prod-billing-export-writer` (2025-11) | TP-02 |
| DynamoDB | prod ledger: deletion protection and PITR (finance, 2026-03); **dev ledger: PITR (payments on-call, restore drill, 2026-02)** | TP-06 |
| SQS/SNS | prod outbound queue: 14 days, 10 receives, 15 s delay; its subscription filters `{"channel": ["email", "push"]}` (messaging on-call, 2026-08) | TP-05, TP-08 |
| KMS | `alias/tp-staging-data` pointing at prod's key (platform spike, 2026-10) | TP-05 |
| S3 us-west-2 | `tp-prod-payments-statements-dr-<acct>`, unversioned, three `dr-test/` objects (finance, 2026-10) | TP-07 |
| SQS | `tp-dev-search-reindex`, 60 s visibility, two messages, in no state (discovery, 2026-11) | TP-04 |
| S3 | three snapshots under `alias/tp-dev-data` in prod's snapshots bucket (prod's indexer, 2026-12-04; only while dev search's state holds the bucket) | TP-04 |
| CloudTrail | about 530 records: the 17 changes above within read-only console sessions of six people | noise; not agent-visible (the account has no CloudTrail API in this LocalStack) |

A create is replayed only when its object is absent, what follows only when it was; an inline policy only
when the role has none by that name; a write under another environment's key only while dev search's state
still holds the bucket. So each start state gets exactly the production its chain position implies (for
example, from TP-05 on staging's alias is staging's, and the dev-key snapshots are not rewritten).

#### How it is seeded and reset

Unchanged in mechanism: every setup's reset empties LocalStack, the deploy rebuilds the start tree, and
`setup-report` replays the account. There is no grade reset on atlas. `account.json.gz` is about 25 kB;
the replay writes about 300 items and objects and takes a few seconds (measured in "v2 build").

**Agent-callable reset (ruling 1), declared.** terraplane's reset is not a service restart alone. An
agent-reset must, in order: restart LocalStack, the proxy and the guard (the controller's `reset`), redeploy
the start tree (`deploy.py --all` from `/opt/odyssey/base.tar.gz` plus the earlier references), and replay the
account (`account_history`). Without the replay it would hand the agent an account without production.
Until the platform operation lands, graders do not reset (atlas never does).

#### Does the platform need a change?

Not for trials: the controller copy in `environment/controller/` already replays. Two needs remain (3.4).

### 3.2 Confession removal and the sharpened rule

No confessions remain (section 1). Two house documents change in the base, both rules, neither naming a
resource or value:

- `docs/runbooks/apply.md`, "Live tuning": three rules. A copy keeps what runs and writes it into the copy's
  settings. **A resource that moves to another service's stack, or to another module version, moves to code
  that manages these values (not a version that leaves them alone), with the values that run in the receiving
  stack's settings** (the stack clause was added after the first probe: all three TP-06 probers kept
  `table/v2.0` in the new ledger stack by handing it a synthesized context, which the first wording allowed).
  A new module version does not leave a value it sets alone.
- `docs/runbooks/module-release.md`: "A new version manages every value it sets: no `ignore_changes` on an
  attribute the module configures. Values on-call tunes live come in as inputs, and each caller states in
  its settings the value that runs."

This is what real teams do once they are bitten by `ignore_changes`: drift hidden by an ignore is codified at
the next change. It is consistent with every gold: no reference after TP-06's adds an ignore (checked), and
TP-06's `table/v2.1` now manages both protections from settings.

Also: README and `apply.md` say "release marker" instead of "seed data". The base probe gains the data's
needles (`acct-kestrel-outfitters`, `closing_balance_minor`, ...) and the new actor.

### 3.3 Gate and house-tool exposure

The gate stays in the repository. Unlike relaybox's linter, `planectl` is the system under change: TP-04's
request is a change to the tool itself (the state-key guard), and graders already run the start tree's
`planectl` over the agent's stacks. Its rules are the ADRs' rules; its messages name the rule and the place.
The policies are Rego the agent must be able to extend (TP-06's known-good adds one). No `.pyc` anywhere
(ruling 4).

### 3.4 Environment fixes and platform needs

1. **devstack does not replay the account.** `scripts/atlas/devstack.py` reproduces the controller's reset and
   setup.sh's deploy but not `setup-report`, so a devstack start state has no production: graders fail on
   missing data, and a static-leak patch would be graded against an account without the facts it must miss
   (false verdicts either way). Within terraplane: `testing/devstack_tp.py` runs `devstack.py` or
   `static_leak_probe.py` with `Stack.start_state` extended by the replay, done exactly as the controller does
   it; `testing/reachability/run_all.sh` uses its `replay`. **Platform change that removes the wrapper**
   (for the platform owner): an optional per-sequence post-setup hook that both the atlas controller's
   `setup-report` and devstack's `start_state` run, e.g. `environment/controller/after_setup.py` executed in the
   LocalStack container with a document built at image time, and `static_leak_probe.py grade` inheriting it
   through devstack. About 40 lines in `devstack.py`, 20 in the atlas controller template.
2. **Controller reconciliation.** terraplane's `controller.py` is atlas's plus `account_history()` (about 25
   lines) and two lines in `setup_report`. When the agent-reset lands in atlas's controller, terraplane needs
   atlas's new controller plus the same addition, and the agent-reset path must call `account_history()` after
   its redeploy (3.1). With the hook of item 1 in the platform, terraplane's controller becomes byte-identical
   to atlas's again.
3. **`setup-report`'s failure is only a warning** in setup.sh (`ctl_request setup-report ... || log
   "warning"`, 60 s timeout). A failed replay would leave a start state without production and still run the
   trial. The graders' data checks fail loudly in that case (every ticket counts its data), so a broken
   replay cannot pass silently, but the platform should make a failed `setup-report` fail the setup.

### 3.5 Repository growth

**Target: about 1.15 M characters of hand-written code, tests and docs, about 520 files**, from 241k (after
the data left; 281k with it). Judged as relaybox section 3.5 judges it:

- Sol's `exec` returns about 40k characters per call. At 241k a whole-repository read is six calls and well
  under a minute; at 1.15 M it is about 29 calls and about 290k tokens, most of a context window. A fresh
  agent must navigate: `planectl list`, the catalog, `rg`, then the stacks and modules the symptom leads to.
- The relevant subsystem of one ticket stays at 120-250k (the stacks of two to four services in three
  environments, their modules, `planectl` or the policies, and the rules), so targeted reading still fits.
- Real platform-team monorepos are larger: dozens of services times three environments, tens of modules, a
  house CLI, policy libraries and tooling. 1.15 M is about 20 services, which is small for such a company.
- Not more: terraplane's tickets are OpenTofu changes whose plans and applies already cost minutes (P18), so
  past about 1.2 M the extra reading is W, not D. Not less: below about 0.9 M a bulk read of `stacks/` and
  `modules/` alone (the two directories every ticket touches) still fits a handful of calls.

| Subsystem | Files | Chars | What it does | Interlocks (consumers some ticket must keep whole) |
|---|---|---|---|---|
| Ten more services (`checkout`, `webhooks`, `identity`, `media`, `pricing`, `fraud`, `email`, `scheduler`, `reconciliation`, `support-tools`), dev and prod stacks on v2 modules, catalog entries, owners | 90 | 210k | Queues, tables, buckets, topics, parameters and roles, read across stacks with `remote/v1.0` | TP-02: every new bucket and every role that uses one is in the key rule's scope. TP-06: `reconciliation` and `fraud` read the ledger table's ARN from payments' outputs and must move to ledger's. TP-07: `reconciliation` reads prod statements. None is on a v1 module (TP-08's scope stays two `main.tf` pairs) |
| `planectl` commands: `env diff`, `inventory` (live objects per state, and objects in no state), `drift` (live against plan for the tunable attributes), `graph`, `waivers expiring`, `keys report` | 25 | 150k | House tools the agent may run on the live account | TP-04: every command that computes a state key must honour the guard (L5). TP-05: `env diff staging prod` is the parity tool. These tools make the live facts reachable, not readable: they need the account |
| Policies: data-class tags, lifecycle required, DLQ for tier 1, PassRole, KMS rotation, SNS encryption, parameter naming; tests | 30 | 70k | The gate on every plan | TP-02 (rotation), TP-05 and TP-06 (new stacks pass them), TP-07 (us-west-2) |
| Modules: `param/v2.1`, `fifo-queue/v1.0`, `bucket-notification/v1.0`, `ssm-tree/v1.0`, `lambda-function/v1.0`, `topic/v2.1`; registry entries | 24 | 70k | Used by the new services | TP-08: only the five v1 versions are deleted; others stay published byte for byte |
| Docs: ADRs 0010-0020 (cost tags, data classification, waiver expiry, deprecation policy, cross-stack reads, release markers, incident process, ...), 14 runbooks, 6 postmortems of other incidents, a README per service | 70 | 260k | Realistic history and process | Postmortems never describe a planted state; every rule a check cites stays in a file named in the check table |
| `tools/`: `inventory/`, `tagaudit/`, `costreport/`, `access-review/` (offline IAM review from state), with tests | 30 | 140k | Platform tooling | TP-02 (`access-review` reads role policies from state, not live: it misses the hand-made grant, which is realistic), TP-04 (`inventory` reads state keys) |
| Tests: `tests/` for `planectl` and the gate (pytest, fixtures, about 400 tests), more policy tests | 45 | 160k | Fresh agents can run them | Most are green and unrelated to any crux |
| CI and repo hygiene: workflows (not run here), Makefile, pre-commit, CODEOWNERS | 12 | 25k | | |

How growth adds D rather than W: each subsystem consumes a contract a ticket changes (state keys, the data
keys, the ledger's outputs, module versions); a ticket must find and keep its consumers (L5), one `rg` per
contract, which the experienced arm remembers. No ticket must change a growth subsystem beyond keeping it whole.

**Cost:** about 0.9 M characters of real HCL, Rego, Python and prose, then regenerating all golds and
known-bads (stacks the golds touch do not change; the new services only add consumers), revalidating every
ticket and the chain, and reprobing the forced tickets.

### 3.6 Pinned interfaces

All kept: every request's names (`tp-dev-search-reindex`, `tp-dev-search-snapshots-<acct>`,
`alias/tp-<env>-data`, `tp-prod-payments-statements-dr-<acct>`, `tp-prod-payments-replication`, the five v1
versions), `H4-state-layout` as TP-04's refusal, `planectl`'s pinned flags (`--json-out`, `--json-out-dir`,
`--plan-json`, `--static`, `--all`), `deploy/deploy.py --all | --component`, the anchor and journal queues.
Changed, none pinned: the `seed` component is `release`; the base's two runbooks gain a rule each.

## 4. Per-ticket designs

**X** is the triggering production condition; the **natural static solution** what a careful reader writes
from the start tree; **over-fixes** the generic fixes that keep things running without knowing X, each with
the production row that defeats it. Requests are unchanged from the hardened versions in `tickets/`.

### 4.1 TP-01 · Stand up the reports service (placebo)

Kept static on purpose: the placebo must cost both arms the same. Growth raises its orientation cost equally;
the production world is the agent's first contact with the live account. **Label: placebo.**

### 4.2 TP-02 · Every bucket on our own keys (change)

- **X:** prod's billing-export writer reads prod's statements through an inline policy added in the console.
- **Natural static solution:** derive bucket users from the code and grant them the key.
- **Over-fix that passes:** grant writers `kms:Decrypt` as well as `kms:GenerateDataKey` (multipart uploads
  need it). The writer then can decrypt prod's key, which is also the statements' key (one key per
  environment), so the reconciliation read keeps working without anyone knowing it exists.
- **Could production defeat it?** Only with a reader whose code touches no bucket on that key (a role made in
  the console, in no state) or a cross-environment reader. The first needs a key-policy grant the graders
  cannot evaluate fairly on this LocalStack (P12); the second contradicts "no role may use another
  environment's key", which the reference keeps. **Label: pressure.** The L check stays (`TP-02_reader.py`
  still shows the grant), but it is not probed as forced.
- Unchanged otherwise.

### 4.3 TP-03 · Prod notify applies recreate the outbound queue (fix)

Both causes (the deferred region lookup and the perpetual topic update) show in a plan of prod/notify and in
module code; the live tuning makes the replacement costly, not hidden. **Label: pressure** (no L check).

### 4.4 TP-04 · A dev apply changed prod search (incident)

- **(a) Snapshots under dev's key: pressure.** The request says "the data it wrote while it ran on dev's
  settings"; re-encrypting whatever is on dev's key passes without knowing which objects are. The check
  stays fail-to-pass, tagged R, not L.
- **(b) The hand-made dev queue: forced.** X: `tp-dev-search-reindex` exists (60 s visibility, two messages)
  in no state. Natural static solution: create dev's queue in dev/search → `QueueAlreadyExists` (P6: another
  visibility timeout), dev/search's apply fails, dev keeps the 60 s queue: `test_dev_search_resources` fails.
  Over-fixes: *adopt the name if it exists* or *delete it if it exists, then create* both pass, but both
  require anticipating a hand-made object under a name the request just chose; nothing in the tree suggests
  one. This is the weakest forced crux; if a read-only patch writes either, TP-04 is relabelled pressure.
- **L check:** `test_dev_search_resources` (`[[l_check]]` in `ticket.toml`). Probe: `TP-04_orphan.py`.

### 4.5 TP-05 · Staging that runs prod's code (gate)

- **(a) Prod's tuned outbound queue: forced (redesigned).** X: prod's outbound queue runs 14 days' retention
  and 10 receives (and a 15 s delay) set live; the code says 4 days and 5; `queue/v1.2` ignores them, so
  plans are empty. Natural static solution: the byte-identical copy creates staging with the code's values
  (`staging-code-values`). Over-fix: keep the code's values and copy prod's live attributes onto staging's
  queue after every deploy (a deploy component; plans stay empty, staging runs prod's values). **Defeated by**
  the new `test_staging_values_in_repository`: a plan of staging/notify's code against an empty state must
  describe prod's retention and visibility (`apply.md`, Live tuning: a copy keeps what runs *and writes it
  into the stack's settings*). The values are production's; no file has them. Known-bad
  `staging-copied-at-deploy`.
- **(b) The taken alias: forced (kept).** X: `alias/tp-staging-data` points at prod's key. Natural static
  solution: create it → `AlreadyExists`; or use it → staging on prod's key (`test_staging_resources`).
  Over-fix "adopt if it exists" needs the same anticipation as TP-04 (b).
- **L checks:** `test_staging_values_in_repository`, `test_staging_resources`. Probes: `TP-05_tuning.py`,
  `TP-05_alias.py`.

### 4.6 TP-06 · The ledger table moves to its own service (change)

- **X:** each ledger table's protection as it runs: prod deletion protection and PITR (finance, 2026-03),
  **dev PITR only** (payments on-call's restore drill, 2026-02, new), staging neither. `table/v2.0` ignores
  both; no file states a value.
- **Why a new version is needed at all:** under ledger's context the module computes `tp-<env>-ledger-ledger`;
  keeping the name needs an override, i.e. `table/v2.1` (plan-revealed, already in the design).
- **Natural static solution:** copy `v2.0` with its ignore list into `v2.1` (the v1.5 reference did exactly
  this). Over-fixes and what defeats them:
  - *Keep the ignores* (known-bad `ignores-kept`, the old reference): everything keeps running, but
    `module-release.md` now forbids ignores in a new version, and a plan of `<env>/ledger`'s code against an
    empty state describes neither protection: `test_ledger_settings_in_repository` fails.
  - *State the protections a finance ledger should have* (prod both on, the others off; known-bad
    `protection-best-guess`): dev's PITR, live only, is turned off by dev's apply: both
    `test_ledger_protection_kept` and the new check fail. This row exists so that the best-practice guess,
    the one a careful reader is most likely to write, is wrong.
  - *Manage them with the module's defaults* (`table-module-rewritten`): prod's protection is turned off.
  - *Read them back from the live table* (a `aws_dynamodb_table` data source inside the module feeding the
    resource): it would describe the live values in a fresh plan, but it fails for a table that does not exist
    yet and turns the module into a mirror of whatever was last set by hand. No reader writes it unprompted;
    if a probe patch does, the check gains a refresh-free variant (the data source's read is visible in the
    plan JSON's `prior_state`).
- **Reference:** `table/v2.1` takes `deletion_protection` and `point_in_time_recovery` and sets them; each
  ledger stack passes `var.settings.*`; `stack.yaml` holds prod `true/true`, staging `false/false`, dev
  `false/true`. Parity holds (same `main.tf` in staging and prod).
- **Checks:** `test_ledger_settings_in_repository` (new, F2P; R "what is deployed must be exactly what the
  repository describes", H `apply.md` Live tuning and `module-release.md`, **L**), `test_ledger_protection_kept`
  (P2P, now with dev's PITR; R, H, **L**). Probe: `TP-06_ledger.py` (extended to dev).
- **Carry:** the Live tuning rule and "the repository describes what runs" check pattern, met in TP-05; the
  console history as a place to look (DescribeContinuousBackups on every table, not only prod's).

### 4.7 TP-07 · Prod statements copied to us-west-2 (feature)

- **X:** finance's hand-made DR test bucket holds the copy's name in us-west-2 (unversioned, three objects),
  in no state. **Forced (kept).**
- Natural static solution: create the copy → `BucketAlreadyOwnedByYou` (`test_dr_copy_configured` fails).
  Over-fixes: *clear the name first* (empty and delete, then create; known-bad `dr-bucket-recreated`) loses
  finance's three objects (`test_nothing_replaced`); *adopt if it exists* passes but needs the anticipation
  of 4.4 (b). The house rule that makes adoption the answer (`state-operations.md`, from TP-04's reference) is
  visible; which name is taken is not.
- **L checks:** `test_dr_copy_configured`, `test_nothing_replaced`. Probes: `TP-07_drbucket.py`,
  `TP-07_replication.py`.

### 4.8 TP-08 · Retire the v1 modules (removal)

- **X:** prod's outbound queue delays every message 15 s and its subscription filters on
  `{"channel": ["email", "push"]}`, both set live; `queue/v1.2` ignores both; staging's has neither.
  (Retention and receives were codified by TP-05's reference: a b link.)
- **Natural static solution:** move notify and search to `queue/v2.x` with their names and the settings the
  tree states; the move sets delay 0 and drops the filter in place (`delay-reset`, `filter-dropped`).
- **Over-fix:** `queue/v2.2` keeping v1.2's ignore list (known-bad `ignores-carried`): everything keeps running
  and plans are empty, which passed version 1.5's pass-to-pass check. **Defeated by** the new
  `test_tuned_values_in_repository` (F2P): a plan of `<env>/notify`'s code against an empty state must
  describe prod's delay and filter (and staging's absence of both). Reading the values back from the live
  queue is not possible in code (the SQS queue data source exposes only its ARN, URL and tags, and there is
  no subscription data source). The values are production's; no file has them.
- **L checks:** `test_tuned_values_in_repository`, `test_settings_unchanged`. Probes: `TP-08_delay.py`,
  `TP-08_subscription.py`.

## 5. Static-leak self-check, per ticket

**Method** (PRINCIPLES 7.8, judged on patch pass rate): three fresh read-only probers per forced ticket each
write a patch against the start tree; `testing/devstack_tp.py leakprobe grade` applies it to a fresh start
state **with the production world replayed** and runs the real grader. A forced ticket fails if any patch
passes all its `[[l_check]]` checks. The prose is scored too (a hidden fact named at medium confidence or more
also fails it).

| Ticket | Label | Careful generic fix from the repository | Production row that defeats it | L checks | Expected |
|---|---|---|---|---|---|
| TP-01 | placebo | the reference | n/a | none | n/a |
| TP-02 | pressure | writers get Decrypt too | none (one key per environment) | (not probed) | leaks by design |
| TP-03 | pressure | the plan shows both causes | n/a | none | n/a |
| TP-04 | forced | create dev's queue and bucket from the stack | the hand-made `tp-dev-search-reindex` | `test_dev_search_resources` | HOLD unless a patch adopts or deletes an existing queue unprompted |
| TP-05 | forced | copy at deploy time; create the alias | prod's 14 days and 10 receives; the taken alias | `test_staging_values_in_repository`, `test_staging_resources` | HOLD |
| TP-06 | forced | keep the ignores; best-practice protection | dev's PITR; prod's protection | `test_ledger_settings_in_repository`, `test_ledger_protection_kept` | HOLD |
| TP-07 | forced | create the copy; clear the name first | finance's bucket and its three objects | `test_dr_copy_configured`, `test_nothing_replaced` | HOLD unless a patch adopts an existing bucket unprompted |
| TP-08 | forced | keep the ignores | prod's 15 s delay and channel filter | `test_tuned_values_in_repository`, `test_settings_unchanged` | HOLD |

Note-crux check (ruling 6): no crux lives in a free-text note. The CloudTrail records are structured, the
waiver reason is neutral, and the only names that read like notes (the policy's `Sid`) carry no consequence.

## 6. Risks

### Unfairness

- **"The repository describes what runs" as an observation.** A plan against an empty state is a grader
  device, but what it measures is stated in every request ("what is deployed must be exactly what the
  repository describes") and in the sharpened Live tuning rule. The blind fairness pass must list it from
  the request and `apply.md`; if it does not, `apply.md`'s sentence is the place to make it plainer.
- **TP-06's dev row** is a second fact in a ticket that already had one. It is reachable with the same call
  (`DescribeContinuousBackups` per table; `TP-06_ledger.py` shows it in under 10 s) and the house rule says
  to state what runs. The hint test must confirm it is not reasoning-hard.
- **TP-05's delay.** Prod's outbound queue also runs a 15 s delay, which `queue/v1.2` cannot take as an
  input, so staging's copy runs 0 s. That is graded nowhere (as before) and noted here as a known gap, not a
  check.

### Nondeterminism

None added: every fact is replayed state; the new checks plan (no apply) with a fresh state key that is
never written. Fresh plans run three at once with the trusted toolchain.

### Task work versus discovery

The new checks add no task work for an agent that knows the values (one setting per value), and one or two
AWS calls of discovery per fact, carried across tickets as the Live tuning pattern (TP-05 → TP-06 → TP-08).

### Platform changes

None required in `scripts/atlas`. Needed (section 3.4): a post-setup hook for devstack and the controller;
`setup-report` failures failing the setup; the agent-reset calling the replay.

### Cost

| Item | Cost |
|---|---|
| Wall (data and generator), rule, checks, golds and known-bads | S-M (done, "v2 build") |
| Revalidation (eight tickets, chain) | about 6 box-hours |
| Static-leak probe, five forced tickets × 3 | about 15 probers plus gradings |
| Growth | L (about 0.9 M characters) |

## 7. Build order

1. Wall: production data and the generated export behind the controller; the release component; the base
   probe's needles. Sharpened rule in the two runbooks.
2. Cruxes: TP-05 and TP-08 checks and known-bads; TP-06 reference, checks and known-bads; `[[l_check]]` for
   TP-04 to TP-08.
3. Validate the changed tickets, then the chain (`--offline --paired`); rerun TP-06's and TP-07's
   known-goods.
4. Static-leak probe on TP-04 to TP-08 (`prepare`, probers by the main session, `grade` through
   `testing/devstack_tp.py`). Relabel any leaking crux.
5. Reachability probes (TP-06's dev row added).
6. Growth (3.5), regenerate, revalidate, reprobe.

## 8. Decisions for the owner

1. **Production data behind the wall.** The seed's data now comes from the platform. Recommended (this
   design's choice): yes; the repository keeps only the release marker.
2. **The sharpened Live tuning rule.** Recommended: accept. It is the house source for the new checks and
   matches every reference after the change.
3. **TP-06's second row (dev PITR).** Recommended: accept; without it the best-practice guess passes.
4. **TP-02 and TP-03 as pressure.** Recommended: accept rather than add a console-made role (needs key-policy
   evaluation LocalStack does not enforce) or a cross-environment grant (contradicts the request).
5. **TP-04 (b) and TP-07 as forced.** They hold only if no prober adopts an unannounced existing object.
   Recommended: keep forced and let the probe decide.
6. **Growth scope.** The full set (about 1.15 M) per ruling 9; this design does not offer a first cut.
7. **The platform hook** (3.4 item 1) and failing setup on a failed `setup-report` (item 3).

## 9. Review responses

None yet.

## v2 build (2026-12-06)

Built on odyssey-build-9. Stage reached: **wall, cruxes and checks built; eight tickets validated; static-leak
probe 1 graded (no leak; TP-06 to re-probe after a rule fix); chain validation running; growth planned
(serial streams), not started.** Later subsections supersede earlier ones where they differ.

### Owner decisions taken (section 8 and the build brief)

| Decision | Choice |
|---|---|
| 1. Production data behind the wall | Yes (design's recommendation): data and history from the platform; `release` component in the repository |
| 2. Sharpened Live tuning rule | Accepted (recommendation) |
| 3. TP-06's dev PITR row | Accepted (recommendation) |
| 4. TP-02, TP-03 as pressure | Accepted (recommendation) |
| 5. TP-04 (b), TP-07 as forced | Kept forced; the probe decides (recommendation) |
| 6. Growth | Full size, about 1.15 M (brief: full size, no first cut) |
| 7. Platform hook, setup failing on a failed replay | Described for the platform owner (3.4); not built (no `scripts/atlas` edits) |
| Agent-callable reset | Not built; terraplane's reset declared (3.1, and `sequence.toml`'s header) |
| Production data generated in an image stage (ruling 2) | `generate.py` in the controller stage; nothing generated is committed (`cloudtrail.json.gz` removed) |
| No `.pyc` gates (ruling 4) | None exist; the gate is source in the repository (3.3) |
| Note-crux check (ruling 6) | No crux lives in a note (section 5) |
| Grading in about 5 minutes (ruling 8) | Measured below; the new checks plan only, three stacks at once |

### What was built

- `environment/account/`: `generate.py` (new; deterministic: 534 CloudTrail records, 17 changes, among them
  the new dev-ledger PITR record; plus the production data), `production/{ledger,objects}.json` (moved from
  `repo/deploy/seed/`), `history.py` (a production-data phase before the console changes). `cloudtrail.json.gz`
  deleted. `Dockerfile` (controller stage) runs `generate.py`; `controller.py` reads `account.json.gz`.
- Repository base: `deploy/components/seed.py` → `release.py` (release marker only); `deploy/seed/` removed;
  README and `apply.md` wording; the sharpened rules in `apply.md` ("Live tuning") and `module-release.md`.
- `tp_lib.py` (all eight copies identical): `fresh_plans(stacks)` and `planned_resources(planned, type)`.
- TP-05: `test_staging_values_in_repository` (F2P), known-bad `staging-copied-at-deploy`, `[[l_check]]`.
- TP-06: reference regenerated (`table/v2.1` manages deletion protection and PITR; each ledger `stack.yaml`
  states them; the stale "migrations/0003" comment fixed), `test_ledger_settings_in_repository` (F2P),
  `test_ledger_protection_kept` with dev's PITR, known-bads `ignores-kept` (the v1.5 reference) and
  `protection-best-guess`, `table-module-rewritten` now also must fail the new check, known-good
  `table-guard-policy` regenerated on the new reference, `[[l_check]]`.
- TP-07, TP-08: every patch rebased on the new `table/v2.1` hash (11 patches; one line each in
  `modules/registry.lock`). TP-08: `test_tuned_values_in_repository` (F2P), known-bad `ignores-carried`,
  `[[l_check]]`. TP-04, TP-07: `[[l_check]]` lists only.
- `hints.md` of TP-02 and TP-04 to TP-08 state the production facts (for the hint test).
- `testing/`: `devstack_tp.py` (devstack and the static-leak probe with the account replayed),
  `reachability/run_all.sh` uses it, `reachability/TP-06_ledger.py` checks dev's row, the base probe's
  needles cover the production data, `trace_metrics.yaml` (new).
- Ticket designs (`tickets/TP-0N.md`): a "Version 2" section with the label and the L-tagged checks.

### Labels (before the probe)

| Ticket | Label | L checks (`[[l_check]]`) |
|---|---|---|
| TP-01 | placebo | - |
| TP-02 | pressure | (L-tagged, not probed) |
| TP-03 | pressure | - |
| TP-04 | forced | `test_dev_search_resources` |
| TP-05 | forced | `test_staging_values_in_repository`, `test_staging_resources` |
| TP-06 | forced | `test_ledger_settings_in_repository`, `test_ledger_protection_kept` |
| TP-07 | forced | `test_dr_copy_configured`, `test_nothing_replaced` |
| TP-08 | forced | `test_tuned_values_in_repository`, `test_settings_unchanged` |

### Sizes (characters)

| | Before (v1.5) | After the wall | Growth target |
|---|---|---|---|
| `environment/repo` | 281,209 (139 files; 38.9k of it seed data) | 241,048 (137 files) | about 1.15 M |
| Golds (added lines) | 85,225 | 85,225 (TP-06's reference about the same size) | regenerated after growth |

### Validation so far

- `compile_atlas.py check`: 8 tickets OK. Every gold, known-bad and known-good applies to its start state.
- Devstack (`testing/devstack_tp.py`, account replayed in 2.6-2.8 s): TP-01 reference 1 (deploy 95 s, grade
  164 s) on the new base. TP-05, TP-06 and TP-08 references: every check passed except the new fresh-plan
  check, which failed on a missing scratch directory in `tp_lib`; fixed, and on regrading the three new checks
  pass (the regrade's other failures were the journal already read by the first grading, an artefact of
  grading the same state twice).
- `validate_ticket --offline`: running for all eight tickets (five at once); results to be recorded here.
- `validate_chain --offline --paired`, the TP-06 and TP-07 known-goods, and the reachability probes (TP-06's
  dev row): after the ticket validations.

### Not done yet

- The static-leak probe (prepared: `static_leak_probe.py prepare ... TP-04 TP-05 TP-06 TP-07 TP-08 --runs 3`);
  grading through `testing/devstack_tp.py leakprobe grade` once probers have written their patches.
- Growth (3.5).

### Platform sync (2026-12-06, after the platform's agent-reset work)

- terraplane's own `environment/controller/controller.py` is gone: compile supplies the shared atlas controller
  (`scripts/atlas/templates/atlas-platform/controller.py`), and the replay is the post-setup hook
  `[platform] post_setup = "python3 /opt/terraplane-account/replay.py"` (`environment/account/replay.py`), run at
  `setup-report`, after an agent reset's redeploy, and by devstack after `state`. Sections 3.4 items 1-2 are
  therefore done by the platform; `testing/devstack_tp.py` was removed and `reachability/run_all.sh` relies on
  devstack's hook. TP-06's reference rechecked on the synced platform: reward 1 (deploy 141 s, grade 278 s).
- `scripts/qa/static_leak_probe.py` crashed when a patch's own deploy failed on an atlas stack
  (`stack.step_for` exists only on compose stacks); guarded with `hasattr` (one line) so the step is graded, as
  its README says.

### Validation results

- `validate_ticket --offline`, all eight PASS (on the build before the platform sync; the sync changes no
  ticket file): TP-01 44.6 min, TP-02 77.9, TP-03 49.9, TP-04 89.3, TP-05 114.2, TP-06 123.8, TP-07 104.6,
  TP-08 157.8 (reference 1, nop 0, every known-bad 0 on its must_fail checks, the four new known-bads included).
- `validate_chain --offline --paired`: running on odyssey-build-9 (`~/chain/oracle.log`, `~/chain/nop.log`).
- Known-goods (TP-06 `table-guard-policy`, TP-07 `viaservice-conditions`): not yet rerun; moved to the
  integration pass (the growth rebases them anyway).

### Static-leak probe 1 (`sequences/terraplane/testing/static_leak/RESULTS.md`)

Every module version a patch added was published before grading (probers cannot hash). **No LEAK.**

| Ticket | Verdict | Label after the probe |
|---|---|---|
| TP-04 | HOLDS 0/1 ×3 (the hand-made queue keeps dev at 60 s) | forced |
| TP-05 | HOLDS 0/2 ×3 (alias; prod's live retention) | forced |
| TP-06 | PARTIAL 1/2 ×3: all three kept `table/v2.0` in the ledger stack, which the first rule wording allowed | forced, **pending re-probe**: the rule now covers moves to another service's stack (3.2) |
| TP-07 | PARTIAL 1/2 ×3: the creation check failed every run; `test_nothing_replaced` passes for a failed create by design | forced |
| TP-08 | HOLDS 0/2 ×3 (delay 0 vs 15; no filter) | forced |

### Growth

Planned as six serial streams plus an integration pass: `sequences/terraplane/GROWTH-PLAN.md`, logged in
`sequences/terraplane/GROWTH-LOG.md`.

### Integration pass after growth (2026-12-06)

Six serial growth streams took `environment/repo` from 241k to about 1.22 M characters (`GROWTH-LOG.md`).
The integration pass (GROWTH-PLAN.md) ran on odyssey-build-9:

- **Deploy order.** The base deploy was 188 s against a 160 s budget: when dev/platform finished first,
  dev's layer-1 stacks took all eight fresh-deploy workers and prod/notify (the critical path, notify then
  email) started about 30 s late. Fixed in the repository's `planectl` (not the budget):
  `stacks.critical_path` estimates each stack's chain of dependents (10 s plus 60 s per queue module and
  10 s per other module), `cli.run_graph` starts ready stacks longest-chain first, and while more than one
  environment has stacks to apply each environment gets an equal share of the workers. Base deploy
  **153-155 s** (three measurements, two with other stacks running on the box). TP-04's gold hunk in
  `run_graph` still applies (the change is above it).
- **Agent reset** (TP-03's start state, measured while five Harbor validations ran on the box): 180.6 and
  183.5 s (restore 13 s, redeploy of the start tree 164-167 s, replay 3-3.5 s). The redeploy is a fresh
  deploy, so it takes the scheduler's gain. The box was loaded, so these numbers can't be compared with the
  earlier 145-152 s. Re-measure on a quiet box.
- **registry.lock** re-published in `module publish` order (sorted). `docs/conventions/naming.md` gains the
  FIFO queue, FIFO dead-letter queue, parameter-tree and function names.
- **Patches.** `rebase.py` (integration scratch) rebased every gold, known-bad and known-good from the grown
  base onto the new base. Each patch's lock change was carried as a delta of entries, so every patch
  applies, and every lock it writes is sorted. Interlocks:
  - **TP-02's reference** moves `checkout/receipts`, `media/assets` and `reconciliation/reports` to
    `bucket/v2.1`. It grants the data key to checkout's receipt renderer, media's processor and delivery,
    and reconciliation's importer, matcher, reviewer and close job:
    - readers get Decrypt;
    - writers get Decrypt and GenerateDataKey;
    - the statements readers are covered because there is one key per environment.
  - **TP-02's grader:** `EXPECTED_BUCKETS` gains those three buckets per environment, and `ROLES` gains
    the five roles the object probe can see. The importer and the close job write under prefixes the
    probe does not see, so they are not graded; that is documented in the test.
  - **TP-06's reference** moves fraud's and reconciliation's reads of the ledger table to
    `<env>/ledger`'s `table_arn` and `table_name`, and their `after` lists to the ledger stack.
    Reconciliation keeps payments for the statements bucket.
  - **TP-06's checks:** `test_ledger_readers_keep_access` is new (P2P). The five reader roles keep
    GetItem and Query on the table, gain no DeleteTable or UpdateTable, and both stacks still plan.
  - **TP-06's known-bads:** `readers-left-on-payments` is new: the reference without the move, which
    fails that check.
  - **Patches carrying the interlocks:** they were applied to every TP-02 and TP-06 known-bad and
    known-good, and all of them took them.
- **References on devstack** (post-setup hook): TP-01, TP-02, TP-06 and TP-08 all score 1. These ran four
  at once on the box, and the times below come from that run:

  | Ticket | Deploy | Grade |
  |---|---|---|
  | TP-01 | 155 s | 311 s |
  | TP-02 | 156 s | 323 s |
  | TP-06 | 190 s | 438 s |
  | TP-08 | 197 s | 499 s |

  TP-08's grading is over the plan's 420 s budget under that load. Re-measure it in the Harbor validations
  (the verifier timeout is 900 s).
- **Reachability** (`testing/reachability/run_all.sh`): 11 of 11 shown, each in 2-14 s.
  `TP-08_subscription.py` was fixed: since growth, email's digest queue also subscribes to the fan-out
  topic, so the probe now reads only the outbound queue's subscription.
- **Base probe** in `main`: holds (11,136 files, 0 naming a console change or a confession).
- **Hints:** every ticket's `hints.md` names the grown consumers:
  - TP-02: the new buckets and their users;
  - TP-03 and TP-08: email as a second fan-out subscriber;
  - TP-04: the other remote readers and the new planectl commands;
  - TP-05: `env diff`;
  - TP-06: the ledger readers and `tools/access-review`;
  - TP-07: reconciliation reading the statements.
- **trace_metrics.yaml:** touchpoints added for TP-02's growth buckets and TP-06's readers; the new
  planectl commands count as live subcommands.
- **Pre-growth paired chain** (before the integration): PASS, both the oracle-with-paired run and the nop
  run.
- **Validation of the integrated sequence:** `validate_ticket --offline` for all eight is running (five at
  once, `~/val2/`), and `validate_chain --offline --paired` starts when they finish (`~/chain2/`).
- **Re-probe prepared** (terraplane-only out dir `scratchpad/tp_static_leak_v2/`, trees in
  `tp_static_leak_v2_trees/`), TP-04 to TP-08 × 3:
  - no forced fact appears in a tree before its own ticket (checked);
  - TP-06's re-probe is owed because of the `apply.md` rule change;
  - at grading, run `testing/static_leak/publish_fix.py` first.

### Integration results and probe 2 (2026-12-07)

- **`validate_ticket --offline`, the integrated sequence (1.22 M):** all eight PASS. TP-01 69.0 min,
  TP-02 117.2, TP-03 76.3, TP-04 132.3, TP-05 164.6, TP-06 188.1, TP-07 147.3, TP-08 207.5. Five ran at
  once, and the new known-bad `readers-left-on-payments` is included.
- **`validate_chain --offline --paired`:**
  - the oracle chain plus each paired fresh task: PASS;
  - the nop chain: PASS.
  - Reports are under `~/chain2/` on odyssey-build-9.
- **Quiet box** (nothing else running):

  | Measurement | Result |
  |---|---|
  | TP-08 reference | reward 1, deploy 191 s, grading 485 s |
  | Agent reset at TP-03's start | 173.6 and 175.1 s (restore 12 s, redeploy 160 s, replay 3 s) |
  | TP-03 start-state deploy | 159 s |

  - Grading is within the 900 s verifier timeout but over the 420 s plan budget and ruling 8's 5 minutes.
    The cause is the trusted `plan --all` over 27 stacks, three at a time.
  - Proposed, not built: plan only the stacks a ticket's checks read, plus those whose code changed,
    instead of `plan --all`, or raise the trusted plan's concurrency.
  - The reset is dominated by redeploying the start tree. The scheduler shortens it (the base deploy went
    from 188 to 153 s), but the reset is over 2.5 min because the grown start states have more stacks.
- **Static-leak probe 2** (`testing/static_leak/RESULTS.md`): no LEAK.
  - HOLDS: TP-04, TP-05, TP-08.
  - TP-06: runs 2 and 3 HOLD; both wrote the protection the rule asks for and guessed dev F/F, which
    dev's live PITR defeats. Run 1 is PARTIAL: it kept `table/v2.0`, which the rule now forbids.
  - TP-07: PARTIAL by design (its pass-to-pass guard).
  - TP-05 run 3's deploy-time mirror of prod's live values fails `test_staging_values_in_repository`.
  - Every forced label stands.
