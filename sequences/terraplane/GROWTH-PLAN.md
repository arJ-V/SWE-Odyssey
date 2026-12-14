# terraplane growth plan (serial streams)

Target: `environment/repo` from 241k to about **1.15 M characters** of hand-written HCL, Rego, Python and
prose (design: `docs/design/terraplane/HARDENING-V2.md`, section 3.5). Built by **six stream agents run one
at a time**, in the order below, each about 150k, then one **integration pass**. Every stream logs to
`sequences/terraplane/GROWTH-LOG.md`.

## Ground rules for every stream

- **Real, interlocked, not filler** (D6). Every file is something a platform team would have: it is used,
  called, tested or cited. No generated padding, no lorem, no copies of a stack with names changed and
  nothing else different.
- **No confessions, no planted state.** Nothing may describe production: no file names a console change, a
  live value, a hand-made object or a CloudTrail actor. Forbidden strings (the base probe's needles and the
  L facts): `finance-reconciliation`, `statements-dr`, `dr-test`, `tp-staging-data`, `tp-dev-search-reindex`,
  `channel` (as a filter key), `1209600` next to "outbound", `DelaySeconds`/`delay_seconds = 15`,
  `point_in_time_recovery = true` or `deletion_protection_enabled = true` for any ledger table,
  `okafor`, `lindqvist`, `nakamura`, `achebe`, `varga`, `ferreira`, `acct-kestrel-outfitters`,
  `closing_balance_minor`. Postmortems describe *other* incidents only.
- **Do not touch what the tickets change** unless the stream says so: `stacks/{dev,prod}/{payments,notify,
  search,billing-export,platform}/`, `stacks/prod/audit/`, the v1 modules, `modules/{bucket,queue,topic,
  table,role,kms}/` existing versions, `waivers/`, `migrations/`, `planectl/backend.py`, `planectl/cli.py`
  (except the one registration hook of stream 3), `gate/rules/h4_state_layout.py`, `docs/runbooks/apply.md`,
  `docs/runbooks/module-release.md`, `docs/adr/0001-0007`, `tickets/`, `environment/account/`,
  `environment/platform/`, `testing/`. Golds must keep applying: after your change, every gold applies to its
  start state (`git apply --check`, script in the brief). If one cannot, stop and log it; do not edit golds.
- **New services use v2 modules only** (TP-08's scope stays two `main.tf` pairs) and live in dev and prod
  only (TP-05's staging scope stays payments, notify, search and platform).
- **Budgets** (ruling 8, measured by the integration pass, watched by every stream): at most **14 new
  stacks** in total (all streams), at most **6 new SQS queues** in total (P18: about 25 s each at create), the
  base deploy on devstack at most 160 s, TP-08's grading at most about 420 s. A stream that would exceed a
  budget stops and logs it.
- **Box:** odyssey-build-9, `~/SWE-Odyssey`. rsync `sequences/terraplane/` (and nothing else) before running
  anything. No model API calls, no git commits, no keys on disk, no self-matching `pgrep -f` wait loops.

## Streams, in build order

| # | Stream | Size | Owns (may create or edit) | Interlocks it plants | Done when |
|---|---|---|---|---|---|
| 1 | **Services I**: `checkout`, `pricing`, `identity`, `media` | 150k | `catalog/services.yaml` (new entries only, appended in one block at the end), `stacks/{dev,prod}/{checkout,pricing,identity,media}/`, `docs/services/{checkout,pricing,identity,media}.md`, `docs/runbooks/service-<name>.md` | TP-02: two new buckets (media, checkout receipts) and three roles that use them, on `bucket/v2.0` (TP-02's reference must move them to the data key; its grader's `ROLES` gains them in integration). TP-04: `identity` reads `pricing`'s outputs through `remote/v1.0` (`after`), a second cross-stack read the state-key guard must keep working | 8 stacks; deploy and `verify --all` clean at the base; every gold applies; log written |
| 2 | **Services II and ledger consumers**: `fraud`, `reconciliation`, `email` | 150k | catalog (append), `stacks/{dev,prod}/{fraud,reconciliation,email}/`, their docs and runbooks | TP-06: `fraud` and `reconciliation` read the ledger table's ARN and name from **payments' outputs** (`remote/v1.0`, `after: [payments]`): after TP-06 they must read ledger's (L5; integration adds a TP-06 check that both still grant their roles the table). TP-07: `reconciliation` reads prod's statements bucket (its role must keep read access across the DR change). `email` subscribes to notify's fan-out topic on `queue/v2.1` (TP-03, TP-08: a second subscriber the notify changes must not break) | 6 stacks (14 total); budgets held; every gold applies; log |
| 3 | **planectl commands** | 150k | `planectl/commands/` (new package: `env_diff.py`, `inventory.py`, `drift.py`, `graph.py`, `waivers_expiring.py`, `keys_report.py`), one registration line in `planectl/cli.py` (a loop over `planectl.commands`; coordinate the hunk so TP-04's and TP-05's golds still apply), `docs/runbooks/planectl-commands.md`, `tests/planectl/` (pytest, fixtures, no AWS) | TP-04: every command that resolves a state object goes through `backend.state_key(stack)` (so the guard covers it). TP-05: `env diff staging prod` reads the parity rule. `inventory` lists live objects per state key and objects in no state; `drift` compares live values with the plan for the Live tuning attributes. Both need the account (they make L facts *reachable*, not readable) | `bin/planectl --help` lists them; `pytest tests/planectl` green in the workstation; each command run once on devstack at the base; every gold applies; log |
| 4 | **Modules and policies** | 140k | new module versions `param/v2.1`, `fifo-queue/v1.0`, `bucket-notification/v1.0`, `ssm-tree/v1.0`, `lambda-function/v1.0`, `topic/v2.1` (each with `main.tf`, `variables.tf`, `outputs.tf`, published with `bin/planectl module publish`), `policies/` new rules (data-class tag, lifecycle required, DLQ for tier 1, PassRole, KMS rotation, SNS encryption, parameter naming) with `policies/tests/`, and the services of streams 1-2 moved onto the new versions where natural | Every new rule is data-driven (no environment or service named) and passes on every start state's plans (check TP-01 to TP-08 references on devstack: a rule that fails a reference is a ticket change, so it is not allowed). No new version uses `ignore_changes` (module-release.md) | `conftest verify` green; `verify --all` clean at the base and at TP-08's reference state (`devstack.py state TP-08 --gold`); every gold applies; log |
| 5 | **Docs** | 200k | `docs/adr/0010-0020`, `docs/runbooks/` (new files only), `docs/postmortems/` (six incidents of other kinds: a lock-table outage, a provider upgrade, a waiver that expired mid-release, a KMS key scheduled for deletion by mistake, a runaway Lambda, a catalog typo that blocked deploys), `docs/services/` for the base services, `docs/architecture.md` (new sections only, after the existing ones), a glossary | ADRs cite real files; runbooks are rules, not step lists (L4); no doc states a live value or a planted defect. ADR numbers 0008 and 0009 are the tickets' (TP-02, TP-05): do not use them | every doc's file references exist (`scripts/qa/check_evidence.py`-style check); forbidden-string scan clean; log |
| 6 | **Tools, tests and CI** | 200k | `tools/inventory/`, `tools/tagaudit/`, `tools/costreport/`, `tools/access-review/` (Python, each with tests and a README), `tests/gate/` (the static rules with fixtures), `.github/workflows/` (not run here), `Makefile`, `.pre-commit-config.yaml`, `CODEOWNERS` | `access-review` reads role policies from *state* (it misses grants made in the console, which is realistic; it must not print live data). `tagaudit` reads the catalog. Nothing here runs in a deploy | `pytest tests tools` green in the workstation; base probe holds; log |

Sizes are targets: 150k ± 25k per stream. Measure with
`find sequences/terraplane/environment/repo -type f | xargs cat | wc -c` before and after.

## Stream-agent brief (paste for each stream; fill in N and its row)

> You are growth stream **N** of terraplane (`sequences/terraplane/`), building real repository content to
> the plan in `sequences/terraplane/GROWTH-PLAN.md`. Read, before writing anything: the plan (all of it),
> `sequences/terraplane/GROWTH-LOG.md` (what earlier streams did, their hand-off notes),
> `docs/design/terraplane/HARDENING-V2.md` sections 2, 3.5 and 4, `docs/design/terraplane/SEQUENCE.md`
> ("Components at the base", "House mechanisms", "Conventions"), and the files your stream extends.
>
> Your row: **<paste the stream's row>**. Stay inside the paths you own; the ground rules bind.
>
> Work loop: write in `sequences/terraplane/environment/repo/`; after each coherent piece, rsync the sequence
> to odyssey-build-9 and check it there:
> 1. `uv run --python 3.12 python scripts/atlas/devstack.py --name gs<N> --work ~/work up sequences/terraplane`
>    (once), then `... state sequences/terraplane TP-01 --discard` (the base, deployed, with the account
>    replayed by the post-setup hook), then `... sh sequences/terraplane -- bin/planectl verify --all`;
> 2. golds still apply: for T in TP-01..TP-08, on a scratch git copy of the base, `git apply --check` T's
>    `gold.patch`, then apply it and go on to the next (a loop is in GROWTH-LOG.md's first entry);
> 3. your stream's own tests;
> 4. the forbidden-string scan (`rg -n -f <list>` over `environment/repo`).
> Never edit `tickets/`, golds, graders, `testing/`, `environment/account/` or `environment/platform/`.
> No commits, no model API calls, no keys on disk; wait with bounded loops, never `pgrep -f` loops.
>
> Log: append one entry to `sequences/terraplane/GROWTH-LOG.md`:
> `## Stream N: <name> (<date>)` with: what you built (files, characters added, `wc -c` before and after),
> stacks and queues added (running totals against the budgets), deploy time at the base and `verify --all`
> result, golds that still apply (all eight, or which fail and at which hunk), interlocks planted (file:line
> of each consumer a ticket must keep whole), anything left undone, and hand-off notes for the next stream.
> Then bring your devstack down and stop. Your final report: the log entry's summary in under 150 words.

## Integration pass (after stream 6; one agent, the builder)

1. **Golds and known-bads.** Rebase every gold, known-bad and known-good on the grown base (`git apply
   --3way`, then fix by hand; module-lock hashes recomputed with `bin/planectl module publish`). Extend the
   references for the interlocks: TP-02 moves the new buckets to the data keys and grants their users;
   TP-06 moves `fraud`'s and `reconciliation`'s reads to ledger's outputs; anything else the log lists.
2. **Graders.** TP-02's `ROLES`/`EXPECTED_BUCKETS` and seed lists; a TP-06 check that the ledger's consumers
   still reach the table (`fraud`, `reconciliation`: tagged R "nothing of payments' or its readers breaks" +
   E); TP-04's guard probe picks among more stacks (keep `plannable_from_anywhere`). New known-bads for the
   planted interlocks (TP-06 `consumers-left-on-payments`).
3. **Validation.** `compile_atlas.py check`; `validate_ticket --offline` for all eight (five at once,
   `ATLAS_HARBOR_SLOTS=5`); then `validate_chain --offline --paired` (as two invocations, `--only oracle
   --paired` and `--only nop`); TP-06 and TP-07 known-goods through devstack with the variant as the gold.
   Measure setup and grading time per ticket against the budgets.
4. **Reachability probes** (`testing/reachability/run_all.sh`) and the base probe in `main`.
5. **Re-probe** every forced ticket: `static_leak_probe.py prepare ... TP-04 TP-05 TP-06 TP-07 TP-08 --runs 3
   --out <scratch>/tp_static_leak_v2 --trees <scratch>/tp_static_leak_v2_trees` (a terraplane-only `--out`),
   probers by the coordinator (TP-06 is owed a re-probe anyway: probe 1 ran before the Live tuning rule covered moves to another service's stack; `testing/static_leak/RESULTS.md`), then publish each patch's new module versions
   (`testing/static_leak/publish_fix.py <out>/terraplane <trees> TP-04 ...`, recorded in RESULTS), `grade` on the box, `table`, and
   `testing/static_leak/RESULTS.md`. Relabel any leak.
6. **Hints** (`tickets/*/hints.md`) for the grown repository (new consumers named), `trace_metrics.yaml`
   touchpoints, `sequence.toml`, README, and the "v2 build" record in HARDENING-V2.md (sizes before and after,
   timings, labels).
