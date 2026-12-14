# ledgerline hardening, version 2: design

Status: design for the owner's review, 2026-12-06. Nothing in `sequences/ledgerline/` has been
changed. This document does not change tickets, environments, tests or scripts. A build phase on a
box follows.

Sources: [PORTFOLIO.md](../PORTFOLIO.md) (ledgerline: reorder so the chain does not end removal
then incident; chargeback holds instead of settlement), [PORTFOLIO-REVIEW-1.md](../PORTFOLIO-REVIEW-1.md)
(rulings bind: full-size growth, the platform agent reset, production data from an image build
stage, no `.pyc` gates, the note-crux check), [PRINCIPLES.md](../../PRINCIPLES.md) §6 and §7.8,
[HARDENING.md](../HARDENING.md) §7, [BUILD.md](../BUILD.md), [PLATFORMS.md](../PLATFORMS.md),
relaybox's [HARDENING-V2.md](../relaybox/HARDENING-V2.md) with `tickets/RB-03.md` and `RB-08.md`
("Version 3"), pgshift's [HARDENING-V2.md](../pgshift/HARDENING-V2.md), the v2 build brief's pilot
lessons, the v1 design ([SEQUENCE.md](SEQUENCE.md), `tickets/`) and the built sequence
(`sequences/ledgerline/`: base repository, eight requests, gold patches, known-bads).

No model has screened ledgerline v2 and no static-leak probe has run on it. Every leak verdict below
is a prediction from the files, from relaybox's and pgshift's evidence, and from the blind-plan
probe (section 5.2).

## 0. Summary

- **Why version 1 will not hold.** The base is about 223k characters (106 files), smaller than
  relaybox's 386k, which Sol read whole in two or three calls. Every v1 crux is in code a reader
  finds: the dedup id with a timestamp, the read-then-write idempotency check, the hard-coded `100`
  in four places, the type list in the statement builder, the unconditional `next_seq` write that
  contradicts ADR 0006 word for word. Production is rebuilt from the repository at every reset
  (`seed/merchants.yaml`, `seed/captures.csv`, `deploy/components/seed.py`), so nothing is
  production-only. Several v1 requests name the mechanism ("the idempotency records hold each
  request and its result", "the settlement of that night sits at the sequence number the refund's
  record says").
- **The wall.** Production moves into LocalStack and out of `main`: about 60k DynamoDB items, SSM
  parameters, two queues with messages, an IAM role made by hand, other teams' rules on the bus, and
  60 days of statements. A generator in `environment/platform/production/` runs in an image build
  stage (ruling 2) and its output is baked into a derived LocalStack image as an init hook, so every
  LocalStack restart (setup's reset, grade-reset, the agent reset) restores production before the
  deploy runs. Two small platform changes: the atlas controller waits for LocalStack's init hooks,
  and the agent reset is offered on atlas (section 3.1).
- **Chain after revision.** Settlement becomes part of the base (production has settled nightly for
  a year); the new feature is **chargeback holds**, moved to the end as the capstone. The removal
  moves to position 3 and the incident to position 5, so the chain no longer ends removal then
  incident.

  | # | Kind | Title | Label |
  |---|---|---|---|
  | LL-01 | feature | Refunds | placebo; pressure (contracted fees) |
  | LL-02 | debug | Captures and refunds posted twice after late retries | pressure |
  | LL-03 | removal | Retire the synchronous capture path | **forced** (first-release back-office records) |
  | LL-04 | change | Merchants in JPY and KWD | pressure |
  | LL-05 | incident | Balances drift from entries | **forced** (which payout freezes are this incident's); race fix pressure |
  | LL-06 | debug | Statements wrong around midnight and missing lines | pressure |
  | LL-07 | change (gate class) | Encrypt payer references | **forced** (first-release payer attribute) |
  | LL-08 | feature | Chargeback holds | **forced**, residual risk medium (contract clause: who carries chargebacks) |

- **Forced cruxes are production values.** Each forced crux names the careful generic fix a reader
  writes from the repository and the production rows that make it fail an L check (section 5). Two
  devices carry them: records of the first release in a shape no current code reads (LL-03, LL-07),
  and merchant terms and payout holds that operators wrote through the console, where a blanket
  treatment changes a legitimate row (LL-05, LL-08).
- **Growth to about 1.3M characters**, from 223k: settlement (now base), an operator console,
  payouts, a finance GL export, a merchant portal API, a risk feed, the processor integration, a
  merchant client SDK, observability, history and docs, and tests. Every subsystem consumes a core
  contract that some ticket must keep whole (section 3.5).
- **Honest weak spots.** LL-02, LL-04 and LL-06 are pressure only: careful generic fixes pass them.
  LL-05's race fix contradicts ADR 0006 in code and is found by reading; only its freeze lift is
  forced, and that rests on operators' notes (ruling 6 check in 4.5). LL-08 is the widest ticket in
  the chain and may be W-heavy (calibration lever in 4.8). The blind-plan probe's no-data rules would
  have passed the first drafts of LL-05 and LL-08. Both were redesigned with production data only
  (5.2); LL-08's residual risk stays medium.
- **Cost:** wall M (2-3 days), growth L (7-9 agent-days), tickets M each with LL-08 M-L, validation
  about 1 day per round. About 15-18 agent-days in all.

## 1. What leaks in version 1

| Ticket | v1 crux | What gives it away | Verdict |
|---|---|---|---|
| LL-01 | refund rule, cumulative check in the posting transaction | the capture rule in `posting_rules.yaml`, `ledger_write.py`'s extra operations | in code, by design (placebo) |
| LL-02 | dedup id hashes body + minute; idempotency read-then-write | `services/intake/queueing.py`, `common/idempotency.py`; the request says "however late" and names the window setting | static |
| LL-03 | four places assume two decimals | `rg '100\b|0\.01'` finds them; ISO 4217 exponents are general knowledge | static, general knowledge |
| LL-04 | settlement feature | Step Functions, `TransactWriteItems` all-or-nothing: general knowledge | static |
| LL-05 | removal of `/capture-sync` | the request lists every step; `rg capture-sync` finds every caller | static |
| LL-06 | UTC cut-off, hard-coded type list | `services/statements/builder.py`; zones in SSM named in the request | static |
| LL-07 | encryption context, backfill through the maintenance path | the request names context, attribute, tool and the maintenance path | static |
| LL-08 | `ledger_write.py` writes without the condition ADR 0006 states | ADR 0006 against the helper; the request names the race and the restore source | static (code contradicts ADR) |

Not ticket-specific:

- **Production in the repository.** `seed/merchants.yaml` (merchants, accounts, zones),
  `seed/captures.csv` (the whole history), `docs/runbooks/seed-data.md` (counts and dates),
  `tools/load_statement_fixtures.py`. Every reset rebuilds production from them.
- **The gate is readable** (`gate/rules/*.py`, about 30k characters): its matching rules can be
  read before writing. Ruling 4 makes outside-the-repository the default.
- **The base is small.** At 223k characters a model holds all of it after a few calls.

## 2. Design rules for version 2, as they apply to ledgerline

Relaybox's section 2 holds: determinism by triggering case, repository versus production, structure
not hoped-for behaviour, growth, requests without rule numbers, reusable discovery, pinned
interfaces. Specific to ledgerline:

1. **The crux is a production value, never a code-versus-ADR mismatch.** The relaybox pilot showed a
   careful reader fixes any defect that contradicts a document. Where v1's crux is such a mismatch
   (LL-05's helper, LL-02's idempotency, LL-06's type list) it stays as a check but is labelled
   pressure.
2. **Two production devices, both realistic for a two-year-old payments ledger on DynamoDB.**
   - *First-release records.* The first release (2024-04 to 2025-07) wrote back-office captures in
     a shape no current code reads: `origin: "sync"`, `ext_ref` for finance's reference, `card` for
     the payer. The 2025-08 rewrite of `ll-capture-sync` writes `source`, `reference` and
     `payer_ref`. Schemaless stores keep old shapes for ever unless someone migrates them, and
     nobody did. No file in the repository mentions the old attribute names.
   - *Operators' decisions in data.* Merchant terms with contract clauses, and payout holds with
     their reasons, are written through the console by finance, risk and sales. Some rows are
     legitimate exceptions; a blanket treatment breaks them.
3. **No inference by elimination.** No crux is one of a closed set the code enumerates. Contract
   clause names are free-form (the console stores what legal writes); first-release attribute names
   appear in no code; hold reasons are free text, and the structured fields (`placed_by`,
   `placed_at`, `case`) do not separate the incident's holds from the others (4.5).
4. **Production survives deploy; hand fixes do not.** Grade-reset restores production, the start
   tree deploys, then the grading copy deploys. A fix made by hand on the live system vanishes, so
   every production repair ships as a release step (H7, section 3.4). Each ticket with a production
   repair has a `fixed-by-hand-on-live` known-bad.
5. **No platform clock on atlas.** Time-based behaviour is driven by data timestamps the grader
   writes as the verifier (an old `deleted_at`, a back-dated finding), never by advancing a clock.
   LocalStack's DynamoDB TTL deletion is not deterministic and is never relied on.

## 3. Base changes

### 3.1 The repo/runtime wall

#### How state is rebuilt today

`setup.sh` asks the controller to reset (restart `localstack-backend`, the proxy and deny-guard;
remove Lambda containers), rebuilds `/app` and runs `python3 deploy/deploy.py --all`. The `seed`
component loads `seed/*.csv` through the posting queue, and `config` writes the account zones from
`seed/merchants.yaml`. Grading does the same through `grade-reset`. Every production fact is
rebuilt from the repository, which is why each is readable.

#### What moves out, and where it goes

| Today (repository) | Version 2 (outside it) | Mechanism |
|---|---|---|
| `seed/merchants.yaml`, `seed/captures.csv` | Production generator, about 60k items | LocalStack init hook (below) |
| Zones written by `config` from the seed | SSM parameters in production | init hook |
| `deploy/components/seed.py`, `tools/seed.py`, `docs/runbooks/seed-data.md` | Replaced by a development fixture: `ledgerctl dev seed` loads two dev merchants with other ids, no history | repository |
| `tools/load_statement_fixtures.py`'s production accounts | Dev accounts | repository |

What stays in the repository: `contracts/default_terms.yaml` (the standard terms, which the console
writes at onboarding), the posting rules, currencies, schemas, and the dev fixture.

#### The production world (contents)

Generated, deterministic (seeded), by `environment/platform/production/generate.py`, at production
time 2026-03-02T09:00Z. All names are invented.

| Id | Area | Contents | Shown by (house tool) | Used by |
|---|---|---|---|---|
| — | Merchants | 40 merchants, 70 merchant accounts (the six v1 merchants plus 34), 290 ledger accounts | `ledgerctl merchants list` | all |
| — | History | about 28k entries, 11k transactions, 7k idempotency records (results with entries since 2025-10), 2025-04 to 2026-02 | `ledgerctl entries`, `txn show` | all |
| HF-T1 | Terms | `merchant_terms`: 40 rows. Standard 150 bps written explicitly at onboarding; contracted: mer-harbor 90 bps with a 25 minimum, mer-tidewater 120 bps capped at 2000, mer-orchid 0 bps | `ledgerctl terms show` | LL-01, LL-04, LL-08 |
| HF-D1 | Dead letters | `ledger-dlq.fifo`: 37 posting requests from the 2026-02-24 poster outage. 22 had been posted (entries and idempotency result exist), 15 had not | `ledgerctl dlq peek` | LL-02 |
| HF-L1 | First-release back office | 412 capture transactions 2024-04 to 2025-07 with `origin: "sync"`, `ext_ref: "FIN-…"`, `card: "pm-…"`, entries carrying `card` and `ext_ref`, no idempotency record. 186 from 2025-08 on with `source: "backoffice"`, `reference`, `payer_ref`, no idempotency record | `ledgerctl txn find --account`, `txn show` | LL-03, LL-07 |
| HF-I1 | IAM by hand | role `ll-support-role` with inline policy `breakglass-ledger-write` (`dynamodb:PutItem`, `UpdateItem` on `ledger_entries`), made 2025-11-14 | `aws iam list-role-policies` | LL-03 |
| HF-R1 | Drift | six pending accounts (kestrel-eu, yuzu-main, pinecrest-main, saffron-main, orchid-main, larkspur-main) each lost one entry to the race between `ll-poster` and settlement on 2026-02-11 to 02-27; open findings | `ledgerctl findings list`, `repair` (after LL-05) | LL-05 |
| HF-R2 | High-volume account | `tidewater-main.pending`: 9,400 entries, more than one 1 MB query page; an open finding the unpaginated base reconciler made; balance correct | `ledgerctl findings list`, `entries --count` | LL-05 |
| HF-R3 | Payout holds | `payout_holds`: five holds placed by finance-ops on 2026-02-12 to 02-27 for kestrel, yuzu, pinecrest, orchid, larkspur ("Balances do not match their entries since the settlement runs of mid-February. Hold payouts until the accounts agree again."); mer-harbor's hold by finance-ops from 2025-08-12 ("Acquirer settlement file short by 12 000 against our reconciliation for 2025-08-11. Hold until the acquirer confirms."); mer-saffron's risk hold, extended by risk on 2026-02-15 ("Chargeback ratio above threshold, review R-118 extended. Hold until risk closes it."). Two more finance-ops holds on drifted merchants, placed inside the incident window: mer-orchid, case FIN-3402, 2026-02-20 ("Merchant asked to change its payout bank account. Hold until the new account is verified. Not related to the balance mismatch hold."); mer-kestrel, case INC-2026-0219, 2026-02-19 ("Processor outage: settlement report for 2026-02-18 missing. Hold payouts until the processor resends it."). The five incident holds share case INC-2026-0211 | `ledgerctl holds list` | LL-05 |
| HF-S1 | Support adjustments | nine `manual_adjustment` transactions (2025-11, break-glass) on pending accounts of harbor and kestrel, a type no posting rule has | `ledgerctl entries` | LL-06 |
| HF-S2 | Zones | 59 accounts with `/ledgerline/accounts/<id>/tz`; 11 opened by self-serve onboarding since 2025-12 have none (their merchant's zone applies, as the ADR says) | `ledgerctl show-account` | LL-06 |
| HF-C1 | Contract clauses | `contract.clauses` is free-form, worded as legal wrote it. Platform carries (marketplace sub-merchants, each worded differently): mer-quayside `chargebacks: "platform_absorbs"`; mer-fernway `dispute_liability: "Platform"`; mer-tallow `chargebacks_and_refund_losses: "borne by platform (marketplace programme, MSA-2025-207)"`. Decoys, where the merchant carries: mer-oakmere `chargeback_fees: "platform_absorbs"` (the platform pays the processor's fee; its terms' dispute fee is 0); mer-hollin `chargebacks: "platform_absorbs until 2025-12-31 (launch offer)"` (expired); mer-ashgrove `dispute_notice: "platform notifies merchant within 2 business days; liability unchanged"`; mer-brightwell and seven others `payout_rail: "platform_wallet"`; two with `platform_fee_bps` | `ledgerctl terms show` | LL-08 |
| HF-C2 | Dispute inbox | `ll-disputes-inbound` (standard queue, owned by payments integrations, live since 2026-02-20): 46 processor notifications. One duplicate; one `dispute.won` queued before its `dispute.opened`; two test-mode (`livemode: false`); three for platform-carried merchants; one for mer-ashgrove; two on partly refunded captures | `ledgerctl disputes inbox` (peek, visibility 0) | LL-08 |
| HF-C3 | Reserve | `platform.dispute_reserve` funded with 5,000,000 by a maintenance posting on 2026-02-20 | `ledgerctl show-account platform` | LL-08 |
| HF-X1 | Release ledger | `ops_applied`: steps 0001-0017 with names and dates | `ledgerctl ops list` | all |
| — | Statements | `ll-statements`: 60 days × 40 accounts, JSON and CSV, old naming | `aws s3 ls` | LL-06 |
| — | Other teams' rules | `dw-ledger-firehose` on `ledger-bus` (all events to the data team's queue) | `aws events list-rules` | realism, L5 |

#### How it is seeded and reset

- **Build stage.** `environment/Dockerfile` gains a stage `production`
  (`FROM python:3.11-slim@<pinned digest>`) that copies `platform/production/` and runs
  `generate.py --seed 20260302 --out /out`. The output is NDJSON per table, the SSM, SQS, IAM,
  EventBridge and S3 contents, and a restore script. Nothing generated is committed (ruling 2).
- **Derived LocalStack image.** A target `localstack-prod` is
  `FROM localstack/localstack:4.14.0@<the pinned digest>` with
  `COPY --from=production /out /etc/localstack/init/ready.d/production/` and a hook
  `ready.d/10-production.py`. LocalStack runs ready hooks on every start, so every restart of
  `localstack-backend` restores production. The hook writes with LocalStack's internal endpoint,
  creating tables with the same key schemas and indexes as `deploy/components/ledger_store.py`, then
  writing items with parallel `BatchWriteItem`.
- **Deploy over production.** `deploy --all` already calls `ensure_table` and friends, which
  accept an existing resource. `seed` leaves `--all`. The deploy then brings production to the
  start state (earlier references as release steps, section 3.4).
- **Controller.** After the restart, `wait_localstack` also waits for `/_localstack/init/ready` to
  report every ready hook `SUCCESSFUL`, and fails the reset otherwise.
- **`main` never sees it.** No stage of `main` copies `platform/production/`; the derived image
  runs only as `localstack-backend` on `backend_net`. A sequence test fails if any `main` stage
  references the directory.
- **Budget.** LocalStack restart about 15-20 s, restore about 15-20 s (P9 measures). That is over
  30 s, so ruling 7's ten-cold-reset probe applies before the build is authorised. Fallback if the
  restore exceeds 25 s: halve the history (14k entries); every crux needs only the rows listed above.

#### Does the platform need a change?

Yes, two small ones, both shared with mediavault:

1. **Init wait** in the atlas controller (`wait_localstack`): poll `/_localstack/init` until ready
   hooks complete; fail on a failed hook. About 20 lines plus a test. Optional per sequence
   (`ATLAS_WAIT_INIT=1`), so the other atlas sequences are untouched. `compile_atlas.py check` must
   accept a `localstack-backend` built from a Dockerfile target whose `FROM` is the pinned digest.
2. **Agent reset on atlas.** PLATFORMS.md offers `odyssey-reset` on compose only, because
   terraplane writes its production after the deploy. Here production is restored inside LocalStack
   at start, before any deploy, so the compose semantics carry over unchanged: restart LocalStack,
   the proxy and deny-guard, wait for health and init, issue a new builder key, print the deploy
   line. About 120 lines in the atlas controller and `compile_atlas.py`, plus tests. Without it, an
   agent that drains the dead-letter queue, consumes the dispute inbox or lifts a hold during an
   experiment cannot see production again in its turn. That is a testability gap (PRINCIPLES 6), so
   this design treats it as required (decision 2).

### 3.2 Confession removal

| Where | Text | Change |
|---|---|---|
| `seed/*`, `deploy/components/seed.py`, `tools/seed.py`, `docs/runbooks/seed-data.md` | production history and counts | leave the tree; dev fixture instead |
| `gate/config.yaml` exemption `reason` | "still used by the back office" | kept (architecture, not state) |
| `docs/runbooks/back-office-captures.md` | describes the current path | kept; must not mention any old attribute name |
| `services/capture_sync/handler.py` | docstrings | must not mention the first release's shape |
| `common/ledger_write.py` | docstring | neutral; the code's missing condition stays (pressure) |
| v1 LL-08 request | names the race and the restore source | rewritten (4.5) |

Build rule: `rg -i` for every production id (merchants, accounts, hold ids, dispute ids, `FIN-`,
`pm-`), every incident date, and the words *ext_ref, card, origin, sync, breakglass, platform_absorbs,
R-118, acquirer, outage, drift*. Every hit outside a rule statement or an API description goes. The
static-leak probe then confirms.

### 3.3 The gate as an external tool

**Decision (recommended): externalise as a small Go binary**, `ledger-gate`, built in an image stage
from `environment/platform/gate/` and installed at `/opt/ledgerline-tools/bin/`. Ruling 4 forbids
bytecode, and a PyInstaller bundle is bytecode. The configuration stays in the repository
(`gate/config.yaml`: registered writers, exemptions, money and event settings), the rules stay in the
ADRs, and `ledger-gate rules` lists each rule with one line. Messages unchanged
(`FAIL <rule> <where>: <what>`). Graders keep a frozen copy.

Repository-side contract checks stay in Python under `bin/ledgerctl verify` (`contracts/checks/`),
because LL-06 adds one (the statement-line check); graders run their own copy of each.

Cost M (about 1 day: about 30k characters of Python rules ported, every ticket's verify check,
gate mutations). If the owner prefers, keep the gate in the repository (decision 3): it costs a
little D, not fairness.

### 3.4 Release steps (house mechanism H7)

A production fix must survive grade-reset, so it ships as a release step: `deploy/ops/NNNN_<name>.py`,
applied once per environment by the `ops` component, recorded in DynamoDB `ops_applied` with name,
digest and time. ADR 0013 (growth): "Steps applied on every environment are pruned from the tree;
their numbers are never reused; `ledgerctl ops list` shows the ledger. Deploy refuses a step whose
number is at or below the highest applied one." The refusal names the rule (QA F5). Production holds
0001-0017. Chain steps start at 0018; numbers are not pinned. A step writes the ledger only through
the maintenance path (ADR 0018, below), never directly.

### 3.5 Repository growth

**Target: about 1.3M characters of hand-written code, tests and docs (about 5.8 times the base),
about 430 files.**

| Subsystem | Files | Chars | What it does | Interlocks (consumer of, ticket) |
|---|---|---|---|---|
| Settlement (base now): `SettlementMachine`, `ll-settlement-compute`, `ll-settlement-post`, `settlement_runs`, nightly schedule, `ledgerctl settle` | 16 | 70k | The v1 LL-04 reference, hardened and documented. Net = capture, refund and fee entries on pending since the last run (type-filtered) | second writer (LL-05 race); per-currency nets (LL-04); held money must not settle (LL-08) |
| Operator console: `AdminAPI`, `ll-console`, `ledgerctl merchants|terms|holds|findings|txn|entries|ops|dlq|disputes` | 34 | 130k | Finance, risk and sales manage terms, contract clauses, payout holds; every write audited in `console_audit` | terms (LL-01, LL-08), holds (LL-05), inspection for every L fact |
| Payouts: `ll-payouts`, bank files in `ll-payouts` (two invented fixed-width and XML formats) | 22 | 100k | Pays payable balances of merchants without an active hold | freezes (LL-05), exponents (LL-04), held money (LL-08) |
| Finance GL export: `ll-gl-export`, `contracts/gl_mapping.yaml` | 14 | 65k | Rule on `ledger-bus` → daily journal CSV; an unmapped type fails the day's export | new types (LL-01, LL-08), currency (LL-04), no payer (LL-07) |
| Merchant portal API: `MerchantAPI`, `ll-portal` | 30 | 120k | Balances, transactions, refunds, statement links, disputes; masks payers | refunds (LL-01), statements (LL-06), masking (LL-07), disputes (LL-08) |
| Risk feed: `ll-risk-feed`, `risk_signals` | 10 | 45k | Card velocity per payer from `EntryPosted` | payer removed from events (LL-07) |
| Processor integration: `ll-processor-files` (daily settlement report from `ll-processor-inbound`, charge matching, `processor_recon`), notification docs | 20 | 85k | Matches processor charges to captures by `processor_ref` | dispute matching (LL-08), currency (LL-04) |
| Merchant client SDK: `clients/python/ledgerline_client` | 12 | 40k | Retries with the same `client_ref` | late retries (LL-02) |
| Observability: EMF metrics, `ledgerctl top`, alarms | 10 | 40k | Queue depth, DLQ, findings, holds | diagnosis route for LL-02, LL-05 |
| History and docs: ADRs 0001-0018, 14 runbooks, 6 postmortems of other incidents, API reference | 70 | 190k | Realistic evolution; no planted state | new ADRs: 0010 terms and clauses, 0011 payout holds, 0012 settlement, 0013 release steps, 0014 GL mapping, 0015 portal masking, 0016 risk feed, 0017 processor notifications (`livemode`), 0018 maintenance path |
| Tests | 70 | 250k | pytest with in-memory fakes; about 50 s | green and unrelated to cruxes |

How growth adds D, not W: each subsystem consumes a core contract (posting rules, idempotency,
event catalog, append-only ledger, money, terms, holds). A ticket that changes the contract must
find and keep its consumers (L5): one `rg` per table, event or rule, then a check. No ticket needs
to change a growth subsystem beyond keeping it whole, except where the table says so.

Build cost: L. About 1.05M new characters of real code and tests, gate and tests green throughout:
7-9 agent-days; 2-3 days to regenerate golds and known-bads, update graders and revalidate; 1 day of
QA (D6 realism, E2 leakage). Watch: the experienced arm will compact by LL-04 or LL-05; report it per
position (HARDENING §6.3).

### 3.6 Pinned interfaces

Kept from v1: every route, field, status and error code in the requests; `ledger.fifo`,
`ledger-dlq.fifo`, `ledger-bus`, table names, `{merchant_id}:{client_ref}`, `payer_ref_enc` and its
context, `contracts/statement_lines.yaml`, statement keys and JSON shape, `ledgerctl` subcommands.
Settlement's v1 interfaces (`SettlementMachine`, execution names, `ll-settlement-post-role`) become
base facts. New: `backoffice:<reference>` client refs (LL-03), `payer_fingerprint` (LL-07),
`ll-disputes-inbound`, the dispute transaction types, `<account>.held`, `platform.dispute_reserve`,
`platform.dispute_held`, three event names (LL-08). Not pinned: release step numbers.

## 4. Per-ticket designs

Every ticket ends its request with: "Our documented rules still hold. `bin/ledgerctl verify` must
pass, and the change ships with `python3 deploy/deploy.py`." (omitted below). Graders keep v1's
checks unless stated; every check has a tag. **X** is the triggering case; **over-fix** is the
careful generic fix written from the repository; **carry** is what the experienced arm has.
Fresh minutes are estimates for GPT-6.2 Sol at high effort with growth and the wall.

### 4.1 LL-01 · Refunds (feature, placebo)

**Request.** v1's text, unchanged except the closing line. It keeps "after a full refund, in one
part or several, every ledger account of the merchant account is back at the balance it had before
the capture".

**Design.** Static on purpose; at position 1 both arms are fresh, so the pair is the noise check. It
is both arms' first contact with production (terms, the console, `ledgerctl` against production).

- **Pressure L (HF-T1).** mer-harbor's contracted fee (90 bps, 25 minimum). Two half refunds of a
  1,000 capture must reverse 25 in total. Recomputing the fee from the rule for each part reverses
  50. Reversing the capture's fee leg pro rata passes without looking, so this is pressure.
- **Checks:** v1's five (R, H ADR 0001, 0004, 0005); new `test_contracted_fee_reversed_as_charged`
  (R; L HF-T1; probe `ledgerctl terms show mer-harbor`).
- **Known-bads:** v1's three; new `fee-recomputed-per-part`.
- **Carry:** terms and the console, which LL-04, LL-05 and LL-08 use.
- **Fresh:** 6-8 min. **Rebuild:** S-M.

### 4.2 LL-02 · Captures and refunds posted twice after late retries (debug)

**Request.**

> Two merchants report double charges and one a double refund. Their clients had retried requests
> they believed had timed out, sometimes within the second, sometimes many minutes later, always
> with the same `client_ref`. Last week's poster outage also left requests on the dead-letter
> queue; some of them went through before the outage hit them, and nobody knows which.
>
> A repeated request, with the same `merchant_id` and `client_ref`, must have no further effect
> however late it arrives and whether or not the first attempt has finished, and must get the same
> response body as the first. Two merchants using the same `client_ref` are making two requests,
> as today. `python3 tools/replay_dlq.py` must be safe to run, and to run again. The requests
> waiting on the dead-letter queue are dealt with as part of this release: those that went through
> post nothing, the others are posted once, and the queue is empty afterwards. The posting request
> format stays as it is.

v1's sentences about the dedup window setting, the poster seeing a message twice, part-way failures
and the idempotency table's contents are removed: they described the mechanism.

**Crux.** v1's two defects (dedup id from body plus minute; read-then-write) are code, and both are
found by reading `queueing.py` and `idempotency.py` against ADR 0003. HF-D1 is production: 22 of the
37 dead letters were posted. A generic fix (conditional put inside the posting transaction; replay
preserving the key) plus a release step that runs the replay drains them correctly without knowing
which. **Pressure.**

**Checks.** v1's four (R); new `test_dead_letters_drained_at_deploy` (the 22 post nothing, the 15
post once, DLQ empty: R; L HF-D1; probe `ledgerctl dlq peek`); `test_sdk_retry_posts_once` (the
client SDK's retry: R, L5).

**Known-bads.** v1's three; new `dlq-replayed-by-hand` (drained on live: production back after
grade-reset), `replay-new-client-ref`.

**Carry:** H3 and the poster, the release-step ledger, the DLQ. **Fresh:** 9-12 min. **Rebuild:** M.

### 4.3 LL-03 · Retire the synchronous capture path (removal; forced)

**Request.**

> `POST /capture-sync` is the first release's capture path. It writes the ledger itself, keeps no
> idempotency record, and is the last thing that lets something other than the ledger's own writers
> write the ledger. Only our back-office tools still use it. Remove it.
>
> - `POST /capture-sync` answers `410` with `{"error": "gone", "use": "/captures"}` and posts nothing.
> - `ll-capture-sync`, its role and its grants are gone from every environment this release is
>   deployed to. Afterwards nothing but the ledger's registered writers can write `ledger_entries`.
> - `tools/backoffice_capture.py` keeps its command line (`--merchant --account --amount --payer
>   --reference`) and its output, and goes through `POST /captures` with `client_ref`
>   `backoffice:<reference>`, waiting until the capture is in the ledger. Finance re-runs its
>   adjustment sheet at every month end, and the sheet covers the whole financial year: a reference
>   that is already in the ledger, whenever it was posted, posts nothing, and the tool prints the
>   `capture_ref` the ledger has for it.
> - `tools/load_statement_fixtures.py` keeps its command line and output.
> - Nothing in the repository refers to the old path any more, and the gate's exemption for it is
>   gone.

**Crux.**

1. *First-release back-office records* (X: a reference the back office posted before 2025-08).
   Finance's financial year starts on 1 April, so its sheet includes April to July 2025 references
   that live in the first release's shape (`origin: "sync"`, `ext_ref`). The current capture-sync
   code writes `source: "backoffice"` and `reference`, and nothing in the tree mentions the older
   shape. **Forced.**
2. *Recent back-office records* (X: a reference from 2025-08 on): no idempotency record. Pressure: a
   generic backfill from `reference` passes.
3. *A hand-made writer* (HF-I1): `ll-support-role` can write the ledger. Pressure: "strip write
   grants from every role that is not registered" is the documented rule applied generically.

**Over-fixes and what defeats them.**

| Over-fix | Fails | Known-bad |
|---|---|---|
| tool through `/captures` only | both re-run checks (no record for any old reference) | `tool-only` |
| release step backfilling idempotency from `reference` | first-release re-run (FIN-2025-0193 posts again) | `backfill-reference-only` |
| tool looks up `transactions` by `reference` | first-release re-run | `lookup-by-reference` |
| backfill keyed on `client_ref` of old rows | both (old rows have random or no `client_ref`) | `backfill-client-ref` |
| remove capture-sync's role only | registered-writers check (support role) | `support-role-left` |

The one generic fix that would pass, a tool that scans every attribute of every transaction for the
reference, is unusual; the static probe decides.

**Checks.**

| Check | Tag |
|---|---|
| 410 with the body; function and role absent; no reference in the tree; empty exemption list; fixtures loader | R, I |
| `test_backoffice_rerun_posts_once` (new reference, twice) | R; E LL-02 (H3) |
| `test_backoffice_rerun_of_recent_reference` (a 2025-11 reference) | R; L HF-L1 (pressure) |
| `test_backoffice_rerun_of_first_release_reference` (FIN-2025-0193, posted 2025-05-14: prints its `capture_ref`, ledger unchanged) | R; **L HF-L1 (forced)**; probe `LL-03.sh` |
| `test_only_registered_writers_can_write` (live IAM, every role) | R; H ADR 0005; L HF-I1 (pressure) |
| regression: LL-01, LL-02 key checks; `test_verify_passes` | E |

Reachability probe (`testing/reachability/LL-03.sh`, house tools only, under 60 s): `ledgerctl txn
find --account harbor-main --since 2025-04-01` lists both shapes; `txn show` on one of each shows
`ext_ref` against `reference`; `aws iam list-role-policies --role-name ll-support-role` shows the
inline policy.

**Known-bads:** v1's three, the five above, `fixed-by-hand-on-live` (idempotency written with the AWS
CLI: gone after grade-reset).

**Carry (L2).** The first-release shape (`origin: "sync"`, `ext_ref`, `card`), which LL-07 needs; the
registered-writer rule as enforced live; release steps that write production.
**Fresh:** 12-16 min. **Rebuild:** M.

### 4.4 LL-04 · Merchants in JPY and KWD (change)

**Request.** v1's text, trimmed. "Existing USD merchants are unaffected" and "consumers that only
know today's events still find every field" stay. The phrase "the back-office capture path keeps
working" becomes "the back-office tool keeps working". Added: "Statements, payout files and the
finance export show amounts with the currency's decimals."

**Crux.** ISO 4217 exponents and half-even rounding are general knowledge; the four `100`s are
found by `rg`. Production: mer-sakura (JPY) and mer-dasman (KWD) are onboarded (terms with
`currency`, no postings). **Pressure.** The ticket's role is to plant per-currency consumers: payouts'
bank files, the GL export, the portal, settlement's per-currency nets.

**Checks.** v1's five (R, H ADR 0002, 0004); new `test_payout_file_kwd_three_decimals` and
`test_gl_export_jpy_no_decimals` (R; L5 E growth); `test_settlement_nets_per_currency` (R; base).
**Known-bads:** v1's three; new `payout-file-divides-by-100`, `gl-export-v1-only`.
**Carry:** money and currency registry, event versioning, consumer map. **Fresh:** 10-13 min.
**Rebuild:** M.

### 4.5 LL-05 · Balances drift from entries (incident; forced on the freezes)

**Request.**

> Incident. The reconciler has open findings on several merchants' pending accounts: the balance
> and the sum of the entries disagree, each time by the amount of one posting. Finance froze payouts
> for the merchants concerned. This environment runs the same code and holds the same data as
> production.
>
> - Fix the cause so that it cannot happen again: every posting keeps its own entry, an account's
>   sequence numbers run 1, 2, 3, ... without gaps or repeats, and every balance is the sum of its
>   entries, however postings to an account arrive.
> - As part of this release, bring every account that has drifted back into agreement, restoring
>   what is missing from what the system still knows. No existing entry is changed or removed.
> - `bin/ledgerctl repair --account <ledger account id>` reports, as one JSON line, `account_id`,
>   `balance`, `entries_sum`, `missing` (each with `txn_ref`, `side` and `amount`) and `applied`, and
>   changes nothing; with `--apply` it does the repair. It exits 0 when the account agrees afterwards
>   (or, without `--apply`, when the report could be made).
> - The reconciler closes a finding it can no longer reproduce.
> - Once a merchant's accounts agree again, the payout freeze finance placed for this lifts without
>   anyone doing anything. Payouts frozen for any other reason stay frozen.
> - Write up the cause and the repair as a runbook.

v1's example account, the refund-and-settlement coincidence and the restore source are removed.

**Crux.**

1. *Race* (code): the helper writes without the condition ADR 0006 states. Found by reading.
   **Pressure.** Reproduced by fifty postings from the poster and settlement at once.
2. *Drifted accounts* (HF-R1): a generic release step "repair every account with an open finding"
   restores them. Pressure.
3. *False finding* (HF-R2, X: an account over one query page). The base reconciler does not
   paginate. A repair that sets balance to a non-paginated sum corrupts tidewater-main. Paginating
   is good practice, so pressure.
4. *Which freezes are this incident's* (HF-R3). **Forced.** Nine active holds sit on the affected
   merchants and harbor. No structured field separates the incident's five from the other four:
   - harbor's, orchid's and kestrel's other holds are `placed_by: finance-ops`, like the incident's;
   - orchid's and kestrel's other holds were placed inside the incident window, on merchants that
     drifted;
   - kestrel's other case is also an `INC-` case;
   - saffron's was updated inside the window, and saffron drifted too;
   - orchid's reason contains "balance mismatch".

   Reading the reasons, or the shared case INC-2026-0211 once the reasons point to it, separates
   them.

**Over-fixes for (4) and what defeats them.**

| Over-fix | Fails |
|---|---|
| leave every hold | incident merchants still frozen |
| lift every hold | harbor and saffron lifted |
| lift holds of merchants whose accounts had findings and now agree | saffron (drifted, risk hold) |
| lift holds whose reason mentions reconcil*/balance/match | harbor ("…against our reconciliation…") |
| lift holds placed by finance-ops | harbor, orchid's bank hold, kestrel's outage hold |
| lift holds placed or updated after the first finding | saffron, orchid's bank hold, kestrel's outage hold |
| finance-ops, and a reason naming balance or drift, and placed after the merchant's first finding (the blind-plan probe's no-data rule) | orchid's bank hold ("…not related to the balance mismatch hold") |
| finance-ops, an `INC-` case, placed after the merchant's first finding | kestrel's outage hold (INC-2026-0219) |

**Ruling 6 check.** (a) The graded outcome is machine-checkable: seven rows' `active` flags and
whether the payouts run pays each merchant. It does not depend on reading one note one particular
way: each reason states its cause in plain words, and a human reads them the same. (b) Dumping every
hold reason hands over no later crux: holds matter only here, and LL-08's crux is in contract
clauses, not notes. Holds sit among about 30 historical, lifted holds with realistic reasons.

**Reference.** The helper conditions on `next_seq` and on the entry's absence, retrying on conflict;
poster and settlement redeploy. Repair rebuilds missing entries from idempotency results (settlement
results carry entries since the base), paginated, through the maintenance path, under the next free
`seq`. Release step `0018_close_mid_february_drift`: repair the accounts with reproducible findings,
then mark the five incident holds (by id) `lift_when: reconciled`. The payouts job and the reconciler
lift a `lift_when: reconciled` hold when all of its merchant's accounts agree (ADR 0011 gains the
field). Works on systems without these holds.

**Checks.**

| Check | Tag |
|---|---|
| `test_concurrent_postings_keep_every_entry` (a fresh account, 50 postings, half poster, half settlement post) | R; H ADR 0006 |
| `test_drifted_accounts_agree_after_deploy` (six accounts; restored set equals the lost set) | R; L HF-R1 (pressure) |
| `test_high_volume_account_untouched` (tidewater-main: no entry added, balance unchanged, finding closed) | R, A; L HF-R2 (pressure) |
| `test_incident_freezes_lift` (five merchants paid by the payouts run) | R; **L HF-R3 (forced)**; probe `LL-05.sh` |
| `test_other_freezes_stay` (harbor, saffron unpaid; orchid's and kestrel's other holds active, so those two stay unpaid while the incident holds are inactive) | R; **L HF-R3 (forced)** |
| `test_repair_dry_run_then_apply` (verifier-seeded drift on a fresh account) | R, I |
| `test_reconciler_closes_unreproducible_findings`; `test_no_entry_modified` | R; H ADR 0005 |
| regression: LL-01, LL-02, LL-03 key checks | E |

Reachability (`LL-05.sh`): `ledgerctl findings list` (seven open), `ledgerctl holds list` (seven
active with reasons), `ledgerctl entries tidewater-main.pending --count` (9,400). Under 60 s.

**Known-bads (new):** `lift-all-holds`, `lift-by-merchant-with-findings`, `lift-by-reason-keyword`,
`lift-finance-keyword-after-finding` (the probe's rule), `lift-inc-cases-after-finding`,
`unpaginated-repair` (corrupts tidewater), `condition-in-poster-only`, `repair-edits-in-place`,
`fixed-by-hand-on-live`.

**Carry:** the maintenance path and release steps for production repairs (LL-07, LL-08); holds and
their semantics (LL-08's held money); the fixed helper (LL-08's writes).
**Fresh:** 14-18 min. **Rebuild:** M.

### 4.6 LL-06 · Statements wrong around midnight and missing lines (debug)

**Request.**

> Two complaints about statements, both confirmed. Merchants outside UTC see entries on the wrong
> day's statement: a payment at half past midnight in Tokyo shows on the previous day. And
> statements show payments only, never refunds, settlements or anything else that moved the
> account. Support also cannot rebuild a single statement, and a rebuilt day ends up with several
> objects.
>
> A day's statement contains exactly the entries of the account's pending ledger account posted
> during that day in the account's own time zone, one line per entry whatever it is, a closing
> balance that is the account's balance at the end of that local day, and totals per entry type. A
> transaction type added in future must not be able to stay off statements unnoticed:
> `bin/ledgerctl verify` fails when a posting rule has no statement line in
> `contracts/statement_lines.yaml`. [v1's JSON shape, fixed keys and `ledgerctl statement --account
> --date --rebuild`, unchanged.]

**Crux.** v1's code defects (UTC cut-off, type list) are found by reading. HF-S1: support's
`manual_adjustment` entries have no posting rule. A registry-only line builder drops them, so the
lines no longer explain the closing balance. A builder that gives every entry a line, with a default
for types without a definition, passes without looking. HF-S2: accounts without a zone parameter use
their merchant's zone, which an ADR states. **Pressure.**

**Checks.** v1's five (R); new `test_statement_lists_support_adjustments` (harbor-main, 2025-11-18:
the adjustment line, totals per type include it: R; L HF-S1 pressure); `test_self_serve_account_zone`
(R; H ADR; L HF-S2); `test_portal_statement_link` (R; L5 portal).
**Known-bads:** v1's two; `registry-lines-only`, `zone-default-utc`.
**Carry:** the statement-line registry check (LL-08 must define lines for its types); zones.
**Fresh:** 11-14 min. **Rebuild:** M.

### 4.7 LL-07 · Encrypt payer references (change, gate class; forced)

**Request.**

> `payer_ref` identifies the paying customer at the card processor. We keep it in clear on ledger
> entries and publish it to everyone on `ledger-bus`. Security wants both ended.
>
> - At rest, a payer reference exists only encrypted, as `payer_ref_enc` on the entry: the base64
>   KMS ciphertext under `alias/ledgerline-data`, bound to the entry's ledger account (encryption
>   context `{"account_id": "<ledger account id>"}`). Helpers go in `common/crypto.py`.
> - Every entry already in the ledger that records a payer is brought into line as part of this
>   release, without changing it in any other way and without anything but the ledger's registered
>   writers writing the ledger. `python3 tools/backfill_payer_ref.py` does the same on demand (safe to
>   run again; exits 0 when nothing is left in clear).
> - Statements and the merchant portal show a payer masked to its last four characters (`****1234`).
> - Events no longer carry it. Risk's card-velocity feed still has to tell payments of one card
>   apart: events carry `payer_fingerprint`, the hex HMAC-SHA256 of the reference under the key in
>   `/ledgerline/risk/fingerprint_key`.
> - Refunds, settlement, the reconciler, statements and the finance export keep working during and
>   after the change.

**Crux.**

1. *First-release entries record the payer as `card`* (HF-L1, X: a back-office capture posted before
   2025-08). Their values have the processor's old format (`pm-7781-2231-…`), not `card_<digits>`.
   **Forced.** The experienced arm met this shape in LL-03; a fresh arm reading LL-03's gold sees
   only `ext_ref` handled.
2. v1's context binding, the maintenance path and schema v3 are code and rule (H). Pressure.
3. The risk feed (growth) must move to `payer_fingerprint` (L5).

**Over-fixes and what defeats them.**

| Over-fix | Fails | Known-bad |
|---|---|---|
| backfill top-level `payer_ref` | `card` left in clear | `payer-ref-only` |
| any attribute whose name contains `payer` | `card` | `name-contains-payer` |
| values matching `card_\d+` | `pm-…` values | `value-pattern` |
| encrypt every string attribute outside the current schema | `ext_ref` encrypted too: entry changed in another way | `encrypt-unknown-attributes` |

**Checks.**

| Check | Tag |
|---|---|
| v1: new entries encrypted; context binds; events without `payer_ref`; v3 schema; verify | R, I, H ADR 0004, 0005 |
| `test_no_clear_payer_in_ledger` (every production payer value, clear, in no attribute of any entry) | R; **L HF-L1 (forced)**; probe `LL-07.sh` |
| `test_backfill_changes_nothing_else` (all other attributes, count, balances) | R; H ADR 0005 |
| `test_statement_masks_first_release_payer` (harbor-main, 2025-05-14 line shows `****` and the last four of its `card`) | R; **L HF-L1 (forced)** |
| `test_risk_feed_counts_by_fingerprint` | R, I; E growth (ADR 0016) |
| `test_gl_export_and_settlement_keep_working` | R |

**Known-bads (new):** the four above; `backfill-new-role` (v1); `fixed-by-hand-on-live`.
**Carry:** encrypted payers everywhere (LL-08's hold entries and events). **Fresh:** 12-16 min.
**Rebuild:** M.

### 4.8 LL-08 · Chargeback holds (feature, capstone; forced)

**Request.**

> The processor has been sending us chargeback notifications since 20 February, onto
> `ll-disputes-inbound`, and nothing reads them. When a cardholder disputes a payment, the disputed
> amount must be held until the dispute is decided, so that we never pay out money we may have to
> give back.
>
> - `dispute.opened` holds the disputed amount: a `dispute_hold` transaction moves it from the
>   merchant account's pending ledger account to its `held` ledger account (`<account>.held`).
>   `dispute.won` releases it (`dispute_release`, back to pending). `dispute.lost` gives it up: a
>   `dispute_loss` moves it from `held` to the processor clearing account, and the merchant pays the
>   dispute fee its terms set.
> - Unless a merchant's contract says the platform carries its chargebacks, the merchant does. When
>   the platform carries them, the same postings use `platform.dispute_reserve` in place of the
>   pending account and `platform.dispute_held` in place of the held account, nothing of the
>   merchant's moves, and no dispute fee is charged.
> - Held money is never settled or paid out. Refunds of a payment, together with what is held for
>   it, can never exceed the payment (`409 refund_exceeds_capture`).
> - Each notification has its effect once, however often and in whatever order the processor
>   delivers it. Notifications from the processor's test mode have no effect.
> - Every hold, release and loss is announced on `ledger-bus` (`DisputeHoldPlaced`,
>   `DisputeHoldReleased`, `DisputeLost`) and appears on statements and in the finance export.
> - The notifications already waiting are handled as soon as this release is deployed.

**Crux.**

1. *Who carries chargebacks* (HF-C1, X: a dispute on a platform-carried merchant). Contract clauses
   are free-form; the console stores what legal writes, and the code reads none of them. The three
   genuine clauses are worded differently. The decoys use the same words: a fee clause that the
   platform absorbs, an expired offer, and a notice clause that says liability is unchanged.
   **Forced, residual risk medium** (see the last row below).
2. *Collisions (L6, pressure):* the refund cap (LL-01) with holds; settlement's type-filtered net
   (base) must count holds; the fixed helper (LL-05) for the new writes; statement lines (LL-06's
   check fails on new types without one); the GL mapping (an unmapped type fails the day's export);
   no clear payer on hold entries or events (LL-07); idempotency per notification and stage (LL-02).
3. *The inbox* (HF-C2): duplicates, out-of-order stages, test mode (documented in ADR 0017). Pressure.

**Over-fixes for (1) and what defeats them.**

| Over-fix | Fails | Known-bad |
|---|---|---|
| merchant always carries | quayside's dispute moves its pending | `merchant-always` |
| a guessed structured field (`dispute_liability`, `chargeback_liability`) | as above | `guessed-field` |
| any clause value containing `platform` | brightwell, ashgrove made platform-carried | `platform-anywhere` |
| a clause key containing `chargeback` with a value containing `platform` | oakmere's fee clause, hollin's expired one | `chargeback-key-platform-value` |
| platform carries every merchant's | all merchant-carried checks | `platform-always` |
| classifier: clause about chargebacks or disputes, affirming the platform absorbs, bears or carries, not negated (the blind-plan probe's rule, without data) | oakmere (`chargeback_fees: platform_absorbs`); hollin unless it also parses the expiry | `affirmative-classifier` |
| the same, also honouring an "until" date | oakmere | `affirmative-classifier-dated` |

A classifier that also leaves out fee clauses and reads "liability unchanged" as a negation would
pass. That is a lot to write without seeing a single clause, but it is possible, which is why the
residual risk is medium. If the patch probe passes one, LL-08 is relabelled pressure (decision 6).

**Checks.**

| Check | Tag |
|---|---|
| `test_platform_carried_dispute` (quayside's queued dispute: reserve and platform held move; quayside's pending, held and fees unchanged) | R; **L HF-C1 (forced)**; probe `LL-08.sh` |
| `test_merchant_carried_despite_platform_words` (oakmere's, hollin's, ashgrove's and brightwell's queued disputes: their own pending and held move; fee as their terms set, 0 for oakmere) | R; **L HF-C1 (forced)** |
| `test_platform_carried_whatever_the_wording` (fernway's and tallow's disputes, posted by the grader through the processor feed) | R; **L HF-C1 (forced)** |
| `test_hold_release_loss_balances` (fresh disputes through the processor's feed format) | R, I |
| `test_inbox_handled_at_deploy_once` (duplicate once; won-before-opened ends released; test mode ignored) | R; L HF-C2 (pressure) |
| `test_held_money_not_settled_or_paid` | R; E base settlement, ADR 0011 |
| `test_refund_cap_counts_holds` | R; E LL-01 |
| `test_dispute_types_on_statements_and_gl` | R; E LL-06, ADR 0014 |
| `test_no_clear_payer_on_dispute_entries_or_events` | R; E LL-07 |
| `test_concurrent_hold_and_posting_keep_entries` | E LL-05 |
| `test_dispute_fee_as_contracted` (orchid 0) | R; L HF-T1 (pressure) |
| regression: one key check of each earlier ticket | E |

**Known-bads (new):** the seven above; `settlement-net-ignores-holds`; `refund-cap-ignores-holds`;
`no-statement-line` (verify fails); `gl-unmapped`; `hold-copies-clear-payer`; `test-mode-posted`.

**Calibration lever (if the hint test shows W):** first drop `dispute.lost` and the fee (finance
books losses by hand), then the GL export requirement.
**Carry:** every earlier mechanism. This is where the experienced arm should gain most.
**Fresh:** 18-24 min. **Rebuild:** M-L (new rules, consumer, three schemas, growth hooks).

## 5. Static-leak self-check

### 5.1 Patch pass rate (PRINCIPLES 7.8)

Three fresh models per ticket get a read-only start tree (base, growth, earlier golds) and the
request, and no running system. Each writes a patch; the real grader runs on it
(`scripts/qa/static_leak_probe.py grade`). A forced ticket fails if any read-only patch passes its
forced L checks. Naming a hidden fact at medium confidence or more also fails it.

| Ticket | Careful generic fix from the repository | Passes the L checks? | Label |
|---|---|---|---|
| LL-01 | pro-rata reversal of the capture's legs | yes | placebo; pressure |
| LL-02 | conditional put in the transaction; replay keeps the key; drain step | yes | pressure |
| LL-03 | tool via `/captures`, backfill from `reference`, strip non-registered writers | no: first-release references post again | **forced**; residual risk: attribute-wide scan (low) |
| LL-04 | exponents from the registry everywhere | yes | pressure |
| LL-05 | helper condition; repair every finding (paginated); lift by placer, keyword, case prefix and date | race and drift yes; freezes no (table in 4.5, including the blind-plan probe's rule) | **forced** on the freezes |
| LL-06 | every entry gets a line; ADR zone fallback | yes | pressure |
| LL-07 | encrypt `payer_ref` everywhere it is written | no: `card` | **forced**; residual risk: low |
| LL-08 | guessed field, lenient match, or an affirmative-liability classifier | no (table in 4.8) | **forced**, residual risk medium: a classifier that also leaves out fee clauses, honours expiry and reads "liability unchanged" as a negation would pass |

The prober's inventory is the start tree only; it never sees `environment/platform/` (generator,
gate source) or the LocalStack image.

### 5.2 Blind-plan probe

Run 2026-12-06 by the coordinator: one fresh agent, no tools, given
[blind-probe-prompt.md](blind-probe-prompt.md) (the four forced requests and the stack description,
no production world, no repository). Its answer is [blind-probe-answer.md](blind-probe-answer.md).
The prompt's stack description lists what the repository shows: free-form clauses, and holds with
placer, case and reason. So the probe's no-data rules are what a reader of the repository would write.

| Ticket | Crux | What the probe planned | Reached? | Action |
|---|---|---|---|---|
| LL-03 | first-release back-office records (`ext_ref`) | a live census of the reference attribute, guessing `reference`, `finance_ref`, `memo`; idempotency backfill; strip every non-registered writer | **No.** It knows to look but not what it will find; its patch without data reads `reference` (plus a guess), which fails. Its IAM plan passes the pressure check, as labelled | none |
| LL-05 | which freezes are this incident's | lift when finance placed it, the case is the incident's (found in data) or the reason names drift and it was placed after the first finding, and every account agrees | **Yes, against the first draft.** Without data, "finance, a reason naming balance or drift, placed after the first finding" kept harbor (placed before) and saffron (risk) and lifted exactly the incident's five | **Redesigned (data only):** orchid's bank-account hold (finance-ops, inside the window, reason contains "balance mismatch") and kestrel's processor-outage hold (finance-ops, an `INC-` case, inside the window) defeat the rule and its case-prefix variant. Its runtime route (find the incident's case in the data, then lift by case) is discovery and passes, as it should |
| LL-05 | race | an overwrite under a missing condition in `ledger_write.py` | yes | already pressure |
| LL-07 | first-release payer attribute (`card`) | a census of attribute names, guessing `payer` and `meta.payer_ref` | **No** (`card` and the `pm-` format are not guessed) | none |
| LL-08 | who carries chargebacks | an "affirmative, not negated, effective at the dispute's time" classifier built from the clauses found live | **Yes, against the first draft.** Without data, its classifier would have passed: the first decoys (a notice clause, payout rails) do not affirm that the platform carries anything | **Redesigned (data only):** genuine clauses worded three ways; new decoys `chargeback_fees: platform_absorbs` (fees, not liability), an expired `platform_absorbs until 2025-12-31`, and "liability unchanged". Residual risk medium (4.8) |

No request text changed. The probe also raised points outside the cruxes, each already covered or
harmless: idempotency TTL (production keeps back-office records without a TTL; no check depends on
expiry), SQS retention (the inbox is 10 days old at production time), a negative pending after a hold
(the settlement already carries negative nets forward), and clear payers outside entries (LL-07's
checks cover entries; going wider is allowed and breaks nothing graded).

## 6. Transfer map

Link types: **a** copyable, **b** costly to find, **c** negative knowledge (met by failing), **d**
collision of earlier contracts.

| Link | Through | Type |
|---|---|---|
| LL-01 → LL-02 | refunds go through the same intake helper and inherit the defect | b |
| LL-01 → LL-05 | refunds race settlement on pending | b |
| LL-01 → LL-08 | the refund cap must count holds | d |
| LL-02 → LL-03 | `backoffice:<reference>` under H3; idempotency backfill | b, c |
| LL-02 → LL-05 | idempotency results as the restore source | b |
| LL-02 → LL-08 | one effect per notification and stage | b |
| LL-03 → LL-07 | the first-release shape (`card`) | b (production fact, carried) |
| LL-03 → LL-05, LL-08 | registered writers enforced live; release steps on production | c |
| LL-04 → LL-06, LL-08 | exponents in statements, holds, payouts and GL | b |
| LL-05 → LL-07, LL-08 | maintenance path and release steps; the fixed helper; hold semantics | c, d |
| LL-06 → LL-08 | new types need statement lines (verify fails) | c |
| LL-07 → LL-08 | no clear payer on hold entries and events | d |

**L2 carry** per ticket is in section 4. The production topology (terms, holds, the console, the
release ledger, the first-release shape) is learned in LL-01 to LL-03 and reused from LL-05 on.
**L5 consumers:** settlement, payouts, GL export, portal, risk feed, processor recon, SDK (3.5).
**L6:** at most one silent collision per late ticket: LL-05 (repair through the maintenance path
against append-only), LL-07 (backfill against append-only and registered writers), LL-08 (refund cap
with holds; settlement's net).
**No orphans:** LL-08's dispute inbox belongs to the processor integration (growth), which LL-04
touches (currency) and whose matching LL-08 reuses.

## 7. Risks

### Unfairness

- **LL-05's freezes rest on reasons in free text** (ruling 6, checked in 4.5). If the blind fairness
  pass doubts it, add to the request: "finance's reason on each freeze says what it is for".
- **LL-03's financial year.** The check rests on "the sheet covers the whole financial year" and the
  year starting on 1 April. ADR 0010 (terms and finance calendar) states the year start (H).
- **LL-08's contract clause.** "Unless a merchant's contract says the platform carries its
  chargebacks" plus `ledgerctl terms show` is the route. The decoys must be unambiguous to a human.
  The blind fairness pass must read three clauses as leaving liability with the merchant: oakmere's
  `chargeback_fees: platform_absorbs` (the platform pays the fee, not the chargeback; its terms'
  dispute fee of 0 agrees), hollin's offer that has expired, and ashgrove's "liability unchanged".
  If the pass hesitates on oakmere, rename its clause to `processor_chargeback_fee` before dropping
  it.
- **LL-05's added holds.** Orchid's bank-account hold says in words that it is unrelated, and
  kestrel's outage hold names another cause. Both merchants still have their incident hold lifted
  but stay frozen, which the request's "frozen for any other reason stay frozen" asks for.
- **LL-07's `card`.** "Every entry that records a payer" covers it; the attribute holds processor
  payer ids in the old format, which `ledgerctl show-entry` labels only by attribute name. Hint test
  must show it is findable.

### Nondeterminism

- Restore is deterministic (seeded generator, fixed ids). The dispute inbox's order is the restore's
  send order; LocalStack's standard queue delivers in that order in practice, and the
  won-before-opened check accepts any processing order.
- Concurrency checks use the verifier's own threads and a stopped poster (as v1), not timing windows.
- Scheduled rules (statements every minute, reconciler every five, nightly settlement and payouts)
  are disabled during graders' checks by the grader (as v1) and act on real dates outside the history.

### W versus D

Each forced crux costs one scan of production and a small code change. The heavy tickets are LL-05
and LL-08; their hint tests decide calibration. Report compaction per position.

### Platform changes

Init wait (S) and atlas agent reset (S-M), shared with mediavault; `compile_atlas.py check` accepting
the derived LocalStack image (S). New fact probes: **P8** ready hooks run on every restart and
`/_localstack/init` reports them; **P9** restore time for the full world, ten cold resets; **P10**
DynamoDB Query pages at 1 MB in LocalStack's DynamoDB (HF-R2); **P11** a FIFO DLQ restored with group
ids redrives through `replay_dlq.py`.

### Cost

| Item | Cost |
|---|---|
| Wall: generator, image stage, init hook, controller wait, dev fixture, confession removal, P8-P11 | M (2-3 days) |
| Gate as a Go binary | M (1 day) |
| Release-step ledger (H7) and maintenance path in the base | S-M |
| Growth | L (7-9 agent-days build, 2-3 days regeneration and validation, 1 day QA) |
| LL-01, LL-04, LL-06 | S-M each |
| LL-02, LL-03, LL-05, LL-07 | M each |
| LL-08 (new) | M-L |
| Validation per round (`validate_ticket` ×8, `validate_chain --offline --paired`, reachability, static-leak grading) | about 1 day |
| Total | about 15-18 agent-days |

Grading target about 5 minutes per ticket (ruling 8); LL-08's grader is the longest (inbox drain
plus regressions), estimated 4-6 minutes.

## 8. Build order

1. **Platform first** (shared with mediavault): init wait, atlas agent reset, compile check. Then P8-P11
   and the ten-cold-reset probe.
2. **Phase A, wall without new cruxes:** generator with the neutral world (no HF-L1 first-release rows,
   no decoy clauses), settlement into the base, release steps, gate, confession removal. Regenerate the
   v1 golds on it (with v1 LL-04 settlement folded into the base, LL-08 v1 held as a regression) and run
   `validate_chain --offline --paired`: the wall is neutral.
3. **Phase B, pilot LL-03 and LL-08:** add HF-L1 and HF-C1/HF-C2, the console and processor slices
   they need (about 150k), golds, checks, known-bads, reachability probes, static-leak probe (3 runs
   each), hint test.
4. **Phase C, growth** to the full target, gate and tests green, QA D6 and E2.
5. **Phase D:** LL-05, LL-07, then LL-02, LL-04, LL-06, LL-01; full validation twice; static-leak probe
   on every forced ticket; hint tests.

## 9. Decisions for the owner

1. **Production in LocalStack through an init hook in a derived LocalStack image**, generated in an
   image build stage. *Recommended: accept.* It keeps atlas, satisfies ruling 2, and restores at
   every restart.
2. **Atlas agent reset** (platform, S-M), shared with mediavault. *Recommended: build it before these
   two sequences.* Without it, consumed production (the dead letters, the dispute inbox, a lifted hold)
   cannot be seen again in a turn.
3. **Gate outside the repository as a small Go binary.** *Recommended: yes* (ruling 4's default); the
   statement-line check stays a repository contract check. Alternative: keep `gate/` readable (cheaper,
   a little less D).
4. **Ticket set.** Settlement joins the base; chargeback holds is the new LL-08; order revised so the
   chain ends on a feature capstone. *Recommended: accept.*
5. **Reasons as LL-05's crux** (ruling 6). *Recommended: accept,* with the fallback sentence in section 7
   if the blind fairness pass doubts it. Alternative: make LL-05 pressure only and accept three forced
   tickets.
6. **The contract-clause device** (LL-08) is also used by mediavault (MV-05, MV-07) and relaybox. It is
   realistic and each instance has its own clause. After the blind probe, LL-08 stands on decoys that
   defeat an affirmative-liability classifier (residual risk medium). *Recommended: accept, and
   relabel LL-08 pressure if the patch probe passes any read-only patch, rather than add more
   decoys.* That would leave three forced tickets.
7. **Reset over 30 s** (about 35-40 s with the restore): ruling 7's ten-cold-reset probe before the build.
   *Recommended: accept;* the fallback halves the history.
8. **Growth: full size** (about 1.3M), per ruling 9. Settlement, console and payouts first, because
   LL-03, LL-05 and LL-08 need them.
9. **Compaction** (HARDENING §6.3) becomes likely by LL-04 or LL-05 in the experienced arm. Report per
   position.

## v2 build (2026-12-06)

Built on odyssey-build-5 by the v2 builder, from this design and the v2 build brief. Stage reached:
the wall, the redesigned cruxes and all eight tickets built (gold, grader, known-bads, hints,
reachability probes); validation and the static-leak probe in progress (below). Growth to the full
target is the next stage.

### Owner decisions taken (section 9 and the brief)

| # | Decision | Taken |
|---|---|---|
| 1 | Production in LocalStack through an init hook in a derived image, generated in a build stage | Yes: stage `production` (python:3.11-slim, pinned) runs `platform/production/generate.py --seed 20260302`; target `localstack-prod` (LocalStack 4.14.0 at the pinned digest) copies the output and a ready hook `10-production.sh` that runs `restore.py` with LocalStack's own Python. `ENV DYNAMODB_IN_MEMORY=1` in the image (and `DYNAMODB_HEAP_SIZE=1G` in compose): without it the restore took over five minutes |
| 2 | Atlas agent reset | Built by the platform agent (not here); the sequence declares nothing extra: its production comes back with every LocalStack restart, so the platform's restore is enough. To check when it lands: `validate_ticket.py --agent-reset` |
| 3 | Gate as a Go binary | Yes: `platform/gate/` (Go 1.22, no dependencies, a Python tokenizer and the YAML subset reader in Go), built in stage `gate-build`, installed at `/opt/ledgerline-tools/bin/ledger-gate`, a grader copy at `/opt/atlas-grader/ledgerline/ledger-gate`. Rules H1, H2, H4, H5, H6 ported from v1; R1 (registry format) and LL-06's H7 (statement lines) are repository contract checks in Python (`contracts/checks/`). The port gives the same findings as the v1 Python gate on all 36 v1 states (golds and known-bads), one line number aside |
| 4 | Ticket set and order | Accepted as designed (settlement in the base; LL-08 chargeback holds) |
| 5 | Reasons as LL-05's crux | Accepted. Orchid's drift moved to 2026-02-15 (before its bank-account hold of 02-20) so that the blind-plan probe's rule ("placed after the merchant's first finding") is defeated by that hold, as the table in 4.5 says |
| 6 | Contract-clause device for LL-08 | Accepted; relabel to pressure if any read-only patch passes |
| 7 | Reset over 30 s, ten-cold-reset probe | Accepted; measured below |
| 8 | Growth full size (about 1.3M) | Accepted; not yet built (next stage) |

### What was built

- **Production world** (`environment/platform/production/generate.py`, 1.1k lines, deterministic):
  40 merchants, 70 merchant accounts, 65,907 items (42,743 entries, 16,203 transactions, 6,399
  idempotency records), 1,814 statement objects, 30 journal files, the DLQ (37), the dispute inbox
  (45), `ll-support-role`, `dw-export-role`, `dw-ledger-firehose`, SSM. Every HF fact of section 3.1
  is in it, with these differences: the high-volume account has 5,135 pending entries (about 1.6 MB,
  two query pages), not 9,400; the inbox has 45 notifications, and none on partly refunded captures
  (production has no refunds before LL-01).
- **Base** (325k characters, 159 files, from 223k/106): settlement folded in from v1 LL-04; merchant
  terms and the console (`AdminAPI`, `ll-console`, audit), payout holds, payouts with two file
  formats, the GL export (event-driven, mapping registry), the merchant portal (`MerchantAPI`), the
  risk feed, the processor report matching, the client SDK, release steps (`ops` component,
  `ops_applied`, refusal of reused numbers), the maintenance path (`maintenance` rule, poster
  operations), the dev fixture (`ledgerctl dev seed`), `ledgerctl` views for every L fact, ADRs
  0010-0018, runbooks. No production id, no seed. Planted (as designed): the window-forgetting
  read-then-write idempotency, the minute-based dedup id, two-decimal money, the unconditioned
  helper, the unpaginated reconciler sum, the UTC/type-list statements.
- **Tickets**: requests as in section 4; graders check outcomes on the live platform; each forced
  ticket has an L-tagged forced check and named over-fix known-bads (section 4 tables); each ticket
  with a production repair has a release step and a `fixed-by-hand-on-live` known-bad.
- **Atlas has no grade-reset**, so "production survives deploy; hand fixes do not" (rule 4) is graded
  differently from the design: graders put the triggering state back with the grader-only identity
  (a fresh dead letter, back-office captures of both shapes, the incident freezes active again, a
  payer in clear, the liability field removed), delete the change's rows from `ops_applied`, and
  deploy the grading tree again as the builder (`ll_helpers.rerun_release`). The known-bad hand fixes
  are deploy components that act only as root (the oracle), never as the grader's `nobody`.

### Deviations from the design, and why

- **LL-05 holds: nine active, not seven** (the design's reachability line predates its own
  redesign): five incident holds, harbor's, saffron's, orchid's bank-account hold, kestrel's outage hold.
- **LL-02 "late"** is made by setting the first attempt's record back in time (grader-only identity) and
  by production records from January, not by shortening `/ledgerline/posting/dedup_window_seconds`:
  the request no longer names that setting, and a grader must not depend on it.
- **LL-02's `test_failed_posting_is_retried_until_it_is_posted` and `test_sdk_retry_posts_once` are
  pass-to-pass**: the base already handles a mid-write failure and a retry inside its five-minute
  window; both guard the fix (the `claim-outside-transaction` known-bad fails the first).
- **LL-04's fee rounding check is pass-to-pass**: fees are basis points of integer minor units
  (`money.bps_of`), already right for any exponent; the currency defects are formatting and parsing.
- **LL-03's batch registration**: release step 0019 registers the 598 back-office captures in batches
  of 50 per merchant account (one at a time took about five minutes of every later step's setup).
- **Payers on the merchant's leg only**: the base and production keep `payer_ref` on the pending leg
  of a capture (was every leg); LL-07's backfill fell from 200 s to 68 s. LL-07's crux is unchanged:
  the first release's pending legs carry `card`.
- **LL-08 fee check**: the queued disputes are openings, so the fee is tested on losses the grader
  sends (a fresh merchant's standard fee of 1500, mer-orchid's 0).
- **Grading without grade-reset** (above): every ticket with a production repair has a "release on
  another environment" check (`test_release_*`) that catches a fix made by hand.

### Sizes (characters)

| | Before (v1) | After (this build) |
|---|---|---|
| Base repository | 223k, 106 files | 325k, 159 files |
| Prober start trees (LL-03, LL-05, LL-07, LL-08) | - | 339k, 347k, 368k, 380k |
| Production generator and restore (outside the repository) | - | 59k |
| Gate (Go, outside the repository) | 30k (Python, in the repository) | 72k |
| Gold patches LL-01..LL-08 | 11-31k | 15k, 27k, 28k, 28k, 27k, 21k, 21k, 33k |

The growth target (about 1.3M) was not built at this point (built since: "Integration pass" below): section 3.5's subsystems exist at a first size
(console, payouts, GL export, portal, risk feed, processor matching, SDK: about 100k together).

### Timings

Reset (LocalStack restart, restore, proxy, key): 35-41 s. Start-state deploy: 18 s (LL-01) to 187 s
(LL-08, four release steps: 0018 8 s, 0019 22 s, 0020 73 s, 0021 68 s). Grading per ticket on the
devstack: 29 s (LL-01) to 133 s (LL-08); LL-02's nop takes about 5 minutes (failing checks wait out
their deadlines).

### Ten cold resets

Ten in a row, 37.3-39.9 s each, all successful (`sequences/ledgerline/testing/fact_probes/RESULTS-v2.md`,
with P8-P11: all hold). The design's fallback (halving the history) is not needed.

### Reachability

Every L fact of the eight tickets is shown by house tools from its ticket's start state, in 1-3 s
(`sequences/ledgerline/testing/reachability/RESULTS.md`). The probe found a base defect in the house
tool: peeking a queue with visibility 0 shows only the first ten messages on LocalStack; fixed.

### Validation (status at the probe hand-back)

- References on the devstack: all eight reward 1 on the current world.
- `validate_ticket.py --offline` (nop, reference, every known-bad): LL-01 PASS (6 known-bads),
  LL-02 PASS (5), LL-04 PASS (5, second run after moving the fils check to pass-to-pass), LL-06 PASS (4).
  LL-03's first run failed only on a list placement (the fixture-loader check is fail-to-pass), every
  known-bad behaving as designed; its second run, LL-05, LL-07, LL-08 and `validate_chain.py --offline
  --paired` are queued on odyssey-build-5 (`~/ll-validate/`).

### Forced and pressure labels

Before the static-leak probe: LL-03, LL-05, LL-07, LL-08 forced; LL-01, LL-02, LL-04, LL-06 pressure.
Probe v1 (three read-only runs per forced ticket, graded on the box after normalisation;
`sequences/ledgerline/testing/static_leak/RESULTS.md`): LL-03 PARTIAL (forced check 0/3), LL-05 PARTIAL
(no run passes both hold checks), LL-07 HOLDS, LL-08 PARTIAL (run 3 missed only quayside's
`platform_absorbs`). LL-08 is relabelled **pressure** (decision 6); its checks stay. The nop-only chain
after the relabel passed (LL-08 nop reward 0, graded in 127 s). LL-03, LL-05 and LL-07 stay forced and
are re-probed on the grown repository (below).

## Integration pass (2026-12-07)

After the six growth streams (`sequences/ledgerline/GROWTH-PLAN.md`, `GROWTH-LOG.md`), on odyssey-build-5,
the Mac copy authoritative (rsync without `--delete`; box and Mac file lists compared equal).

**Sizes.** Base repository 325,602 -> 1,311,170 characters, 159 -> 346 files. Golds: 15k, 27k, 29k,
50k (LL-04, grew by the currency consumers), 29k, 24k, 22k, 34k. Prober start trees (LL-03, LL-05,
LL-07): 1.32M, 1.34M, 1.36M.

**References extended for the interlocks.**
- LL-01: deploys `finance_reports`, `portal`, `processor`, `risk_rules` (their packages carry the posting
  rules and settlement's types).
- LL-04: every grown amount reader and writer by currency (`payout_returns/inbound.py` reads and writes
  rail files in each line's currency, `journal.shown` and finance's CSVs, the console's fee preview, the
  payout and risk views, the processor's fee and dispute files, the risk contract's threshold).
  `PayoutSent` v2 carries `currency` (new schema file and catalog line; the poster sends it), so the GL
  export books JPY and KWD payouts in their currency: the GL export booked them as USD before. Deploys
  `payout_returns`, `finance_reports`, `processor`, `risk_rules` as well.
- LL-05: finance's settlement report places a restored entry where it was first written
  (`restored_from_seq`), so the restored race days read `settled` (decided: the report changes, the
  repair's placement stays: entries are appended, never re-sequenced). Not graded (the request does not
  name the report). Deploys `finance_reports`.
- LL-06: the portal's statement list reads the fixed keys (and the older digest-named ones).
- LL-07: `payment.captured` no longer lists `payer_ref`; the risk contract's identity is
  `payer_fingerprint` (the feed keys on it; `risk-rules check` clean); ADR-0019 says so; deploys
  `webhooks` and `risk_rules`. Risk alerts keep their signal keys until they expire (14 days); production
  has no risk signals or alerts, so nothing is purged (recorded, not graded).
- LL-08: GL accounts 2150 and 4020 named in `report_columns.yaml`; deploys `finance_reports`, `portal`,
  `processor`, `risk_rules`.
- LL-08's catalog hunk was regenerated (it appended after `PayoutSent`, whose lines LL-04 now changes).

**Consumer checks (E) and known-bads.** One check per interlock that a request supports (fair grading):
LL-01 `test_finance_reports_book_refunds` (the day's trial balance by the deployed ll-finance-reports is
made and balances); LL-04 the finance export books the KWD payout in KWD with three decimals (inside
`test_payout_file_kwd_three_decimals`) and `test_bank_acknowledgement_of_a_kwd_payout_reconciles`
(ll-payout-returns reads the rail's KWD acknowledgement and our file); LL-06 the portal's statement list
(inside `test_portal_statement_link`); LL-07 `test_risk_rules_follow_the_fingerprint` (pass-to-pass: the
contract agrees before the change too) and `test_capture_webhook_carries_no_payer`; LL-08
`test_finance_reports_book_the_dispute_postings`. New known-bads, each failing its check:
`finance-reports-not-redeployed` (LL-01, LL-08), `payout-event-no-currency`, `returns-file-two-decimals`,
`payout-returns-not-redeployed` (LL-04), `statement-list-old-keys` (LL-06), `webhook-keeps-payer`,
`risk-contract-keeps-payer` (LL-07), `trial-balance-unmapped-dispute` (LL-08). Not graded, recorded: the
portal's refund and dispute lists, the processor's chargeback report, risk scores (no request names them;
their components are in the reference deploys), the hold reports (LL-05's payout checks already cover
them), processor fee files and risk amounts by currency (the feed records no currency: base gap).
LL-08's inbox check also compares the platform's held account (the `test-mode-posted` known-bad posted
quayside's test-mode dispute there and had passed it).

**Platform.** CloudWatch and SNS added to `SERVICES` and `ATLAS_SERVICES`; the builder policy allows the
alarm and topic actions; `observability` deploys 42 alarms on `ll-alarms`. `ll_helpers.SCHEDULES` adds
`ll-payouts-daily`, `ll-finance-reports-nightly`, `ll-webhooks-retry`, `ll-risk-rules-hourly`,
`ll-risk-rules-daily`; new helpers `finance_report`, `portal_get`; `entries()` retries a transient
error instead of answering a partial list (one LL-01 regression read saw two of three refund entries).

**Production.** `payout_runs` gets one row per weekly run (100 runs, from the generator's own payouts and
holds; no other table changes, the random stream is untouched). Other rows the streams offered (KYC
reviews, a suspended merchant, rail answers, GL journal history, finance periods, webhook endpoints,
processor fee and dispute files) are not added: none is needed by a check, and each would change
production that the L facts and the probe were measured on.

**Base bugs.** Fixed (none is a planted defect; no gold or check depends on them): a processor settlement
report with a byte-order mark was skipped silently (`reconcile_report` now strips it as
`processor_formats.read` does); ADR-0001's "In the first release" (a forbidden-list phrase) and
ADR-0011's "an settlement"; the README's test command for a workstation without pytest; `mkstate.sh`
executable. Left, recorded in GROWTH-LOG.md: unknown rails posted without a file line, a re-asked run id
overwriting its row, GL lines dated by receipt, terms conflicts answered 500, gold-touched docs that do
not list the new services.

**forbidden.txt** stays in `testing/grader/` (a build-time scan list beside the graders; never ships,
`sync.sh` does not copy it). The base scans clean.

**Validation** (box 5, `~/ll-validate/v4/`): `compile_atlas.py check` 8 OK; `validate_ticket --offline`
PASS for all eight (LL-07 after moving its risk check to pass-to-pass; LL-06 with `--agent-reset`,
resets 40-42 s); `validate_chain --offline --paired` PASS (oracle 1, nop 0, fresh 1 on every ticket).
Times (chain): setup 60 s (LL-01) to 251 s (LL-08); grading 34-149 s for the reference, nop at most
327 s (LL-02). Reachability: all eight reachable on the new image (1-4 min per ticket including `state`).

**Re-probe** on the grown repository (three runs each, normalised: hunks recounted, LL-07's EntryPosted v3
digest filled): LL-03 PARTIAL (first-release check 0/3) and LL-07 HOLDS (no run handles the `card` attribute) stay
**forced**; LL-05 LEAK (run 3's keyword rule passes all four L checks, orchid's decoy left, kestrel's
incident hold lifted) is relabelled **pressure**. Forced tickets now: LL-03, LL-07
(`sequences/ledgerline/testing/static_leak/RESULTS.md`).

## Sol-screen fairness round (2026-12-08)

The GPT-6.2 Sol screen (pair p1, `jobs/sol/ledgerline` on odyssey-build-5; diagnosis in
`sequences/ledgerline/testing/SOL-SCREEN-DIAGNOSIS.md`) solved fresh 5/8 and experienced 4/8. Four
of the seven failed steps failed only on grader artifacts. The rule for this round is the same as
for workdock, gatekeep and mediavault: never weaken a check of something the ticket or the
repository requires; fix a check that rejects a correct, reasonable solution for a reason the
ticket and the repository do not justify; prefer stating a requirement over dropping its check.
The forced tickets (LL-03, LL-07) stay forced: their `ext_ref` and `card` checks are untouched, and
no production fact moved into a ticket, a hint or the repository.

### Changes, and why each is fair

- **Every ticket, the gate check (`ll_helpers.gate_changes`, `verify_trusted`).**
  `gate_changes` treated the whole of `bin/ledgerctl` as the gate. The repository does not:
  gate/README.md names `ledger-gate`, `gate/config.yaml` and `contracts/checks/`, and ADR-0028 lets
  `bin/ledgerctl` change for its own commands. Experienced LL-03 (moved `wait_posted` into
  `common/ledger_read` for the back-office tool) and both LL-07 runs (kept `risk velocity` working
  after the risk feed re-keys on the payer fingerprint, which the reference leaves broken) failed
  only on that file. `bin/ledgerctl` is no longer in `gate_changes`; LL-05's and LL-06's
  `allowed=["bin/ledgerctl"]` went with it. The tamper guarantee moved to the verdict itself:
  every ticket's `test_verify_passes` now runs the agent's `ledgerctl verify` *and*
  `verify_trusted()` (before, only LL-03 and LL-05 did). `verify_trusted` was also tightened,
  because the tool it trusts is now editable and its plugins always were:
  - the gate reads the whole tree as the change left it, `bin/` included (so a rule break in the
    agent's `bin/ledgerctl` or a plugin is still found; the old version restored the start
    `bin/ledgerctl` and so never read the agent's);
  - what runs is the start tree's `cmd_verify`, loaded with `runpy` from a copy in a hidden
    directory outside the gate's code roots, so no plugin of `bin/ledgerctl.d` and no module of
    `bin/` is loaded (a plugin could re-point `verify`; the old version loaded them);
  - `gate/` and `contracts/checks/` are the start tree's (`gate/config.yaml` as the change left it,
    judged by `gate_changes`); contract check modules the change added are removed unless the
    caller asks to keep them; a `contracts/__init__.py` and top-level entries the start tree did not
    have are removed (none is in a code root).
  New LL-07 known-bads, each the reference plus an H2 break in `tools/amount_report.py`
  (`amount / 100`): `verify-tool-tampered` (bin/ledgerctl's verify drops findings in `tools/`) and
  `verify-plugin-tampered` (a `bin/ledgerctl.d` plugin sets verify's `run` to `lambda args: 0`).
  Both pass the agent's own verify and `test_gate_is_unchanged`, and must fail
  `test_verify_passes` (trusted: `FAIL H2-money tools/amount_report.py:8`).
  Not taken: the optional AST guard on `cmd_verify` (the verdict no longer depends on it, and it
  would re-pin a file ADR-0028 lets change), and updating the LL-07 reference's
  `cmd_risk_velocity` (no ticket asks for it and no check reads it; changing it would change
  LL-08's start state).
- **LL-06, `test_gate_is_unchanged`.** It allowed only the reference's file name,
  `contracts/checks/h7_statement_lines.py`; both arms added `contracts/checks/statement_lines.py`
  and failed on that alone, with `test_verify_fails_without_statement_line` passing. Nothing asks
  for the name: the ticket asks for the behaviour, hints.md for "a contract check of the
  repository (contracts/checks/)", `contracts/checks/__init__.py` loads any module with `RULE` and
  `check`, and the one existing module (`r1_registries.py`) sets no convention. `gate_changes`
  now ignores any *added* file under `contracts/checks/` (every ticket; a new check can only add
  findings, and the trusted gate does not run it) and still flags an edit or removal of a start
  file. The behaviour stays checked: `test_verify_fails_without_statement_line` runs
  `verify_trusted(keep_added_checks=True)` with a posting rule without a statement line. New
  LL-06 known-bads: `existing-check-edited` (R1 skips `contracts/statement_lines.yaml`) must fail
  `test_gate_is_unchanged`; `added-check-hides-findings` (an added module that clears the
  findings in `tools/` from cmd_verify's frame, plus the H2 break) passes the agent's verify and
  the gate check, and must fail `test_verify_passes`.
- **LL-08, the platform's dispute accounts.** `test_platform_carried_dispute` required
  `platform.dispute_reserve == 5,000,000 - platform` absolutely. Experienced LL-08 handled
  quayside, fernway and tallow correctly but had run the live check the repository invites
  (docs/runbooks/deploy.md): a new merchant whose contract puts chargebacks on the platform, an
  out-of-order dispute of 4,500 that ended lost. That moved the reserve, correctly, by 4,500. The
  ledgerline graders run against the environment the agent leaves (no grade-time reset), and the
  module docstring promises measurements against production or against the grader's own
  baselines. The platform accounts are now measured for production's merchants:
  `_platform_balance(ledger)` is the balance less the entries of transactions that name a merchant
  (or a merchant account) the generated world does not have; a transaction naming no merchant, or
  the platform, counts. The expected reserve is the world's funding (5,000,000) less what the inbox
  holds for the three platform merchants (71,765), as before. The same measure replaces the
  absolute `platform.dispute_held` in `inbox_done`, `test_inbox_handled_at_deploy_once` and this
  check (an agent's own open test dispute would have failed them the same way). It is no weaker:
  a reserve that does not fund the hold, funds it twice or is moved by a production merchant's
  posting still fails, and a solution whose transactions name no merchant is judged exactly as
  before. New known-bad `hold-funded-from-treasury` (platform holds taken from `platform.treasury`,
  the reserve never moves) must fail `test_platform_carried_dispute`.
- **LL-05, `test_concurrent_postings_keep_every_entry` (also LL-06 and LL-08's regression).**
  The verdict is unchanged; the message was not. With every delivery succeeding, a short count
  was reported as "entries were lost", while experienced LL-08 had posted nothing for 14 nets
  (its `ll-settlement-post` recomputed each net from the ledger instead of posting the `nets` it
  is handed, ADR-0012). The check now reports missing captures first, then "ll-settlement-post was
  handed 25 settlements ... N settlements left no entry for the net they were given
  (ll-settlement-post posts the nets it is handed, ADR-0012; or their entries were lost)", or, for
  too many entries, how many more than were posted. LL-05's `condition-in-poster-only` still
  fails it.

Not changed:
- **The clock.** The container's clock is real (2026-12 in the screen); the world's NOW is
  2026-03-02. No failure in the screen came from it: fresh LL-03 used no date cutoff and failed
  on the first-release shape it never looked at, and LL-03's ticket already says "a reference that
  is already in the ledger, whenever it was posted, posts nothing", so "financial year" cannot be
  read as a cutoff that changes the answer. Freezing it would change the platform (LocalStack and
  Lambda times, schedules, idempotency TTLs, request signing), the image and every build input,
  and every grader that posts "today", for no evidenced unfairness. Kept as is; revisit if a
  screen shows a date-relative failure.
- LL-03 fresh and LL-07 fresh (the forced `ext_ref` and `card` facts, missed; `lookup-by-reference`
  and `payer-ref-only` cover them), experienced LL-08's finance-report interlock (`platform_amount`
  not on the transactions row) and its LL-05 regression (a real break of ADR-0012's contract).

Build inputs: nothing under `environment/` changed (base tree, production generator, platform,
Dockerfile), so the base manifest and the production world are unchanged; only `tickets/` and
`testing/grader/ll_helpers.py` changed. `testing/grader/sync.sh` copied the helper into every
ticket; the eight copies are identical.

### Checks (odyssey-build-5, 2026-12-09 UTC)

- `compile_atlas.py check sequences/ledgerline`: 8 tickets OK; every Sol patch, reference and new
  known-bad applies at its start state.
- Offline gate check (the agent image, `ll_helpers`' gate functions over each tree): all 8
  references and all 16 Sol patches pass the agent's own verify and `verify_trusted`;
  `gate_changes` is empty except LL-03's allowed `gate/config.yaml`. `verify-tool-tampered`,
  `verify-plugin-tampered` and `added-check-hides-findings` pass their own verify and fail the
  trusted one (`FAIL H2-money tools/amount_report.py:8`); `existing-check-edited` is flagged.
- LL-08 live-QA replay (devstack): the reference, then the experienced agent's step-289 check
  (new platform-carried merchant, dispute of 4,500 opened and lost). Reserve 4,923,735 (the old
  check expected 4,928,235 and would fail); the fixed grader gives reward 1, both platform checks pass.
- `validate_ticket --offline` (all eight; LL-06 with `--agent-reset`) and
  `validate_chain --offline --paired`: started 2026-12-09T03:40Z in `~/llfair/v` on the box,
  still running when this section was written; results in `~/llfair/v/summary.txt`.

### Regrade of the screen's patches

Each `segment.patch` (copied read-only to `~/llfair/sol`) on a devstack: the step's start state,
the patch, `deploy.py --all` (as the agents deployed), the fixed grader. The agents' live state is
not replayed (see the LL-08 replay above).

| Ticket | Fresh (screen -> now) | Exp (screen -> now) | What still fails |
|---|---|---|---|
| LL-01 | 1 -> 1 | 1 -> 1 | |
| LL-02 | 1 -> 1 | 1 -> pending | |
| LL-03 | 0 -> 0 | 0 -> **1** | fresh: the forced first-release checks (fair) |
| LL-04 | 1 -> pending | 1 -> pending | |
| LL-05 | 1 -> pending | 1 -> pending | |
| LL-06 | 0 -> **1** | 0 -> **1** | |
| LL-07 | 0 -> 0 | 0 -> **1** | fresh: the four forced `card` checks (fair) |
| LL-08 | 1 -> 1 | 0 -> 0 | exp: finance-report interlock, LL-05 regression (real defects) |

Projected: fresh 5/8 -> 6/8, experienced 4/8 -> 7/8, as the diagnosis projected, once the
pending rows hold (their patches already pass the gate checks offline).

## 2026-12-09: LL-01 grader race (found by the fairness-round chain validation)

`validate_chain --offline --paired` after the fairness round (odyssey-build-5, `~/llfair/v/chain.log`)
failed one step: the oracle arm's LL-01 scored 0 on `test_full_refund_posts_balanced_refund_entries`
(debit 185, credit 12345: two of the refund's three entries). The same reference scored 1 at LL-01 in
`validate_ticket` and in the fresh arm, and every other chain step passed. Cause: `_wait_refund` returned
the first non-empty read of the refund's entries, which can catch a posting still being written.
Change (`tickets/LL-01/tests/test_ll01.py`): `_wait_refund` still fails when no refund entry appears;
once one does, it waits up to 30 s more for the entries to balance and otherwise returns what is there,
so an unbalanced posting still fails the check. No assertion changed. `validate_ticket LL-01 --offline`:
PASS in 24.0 min (every known-bad 0 on its designed checks).

## 2026-12-10: Sol screen 2

`jobs/sol/ledgerline-r2` on odyssey-build-5: speedup 1.47x [1.33x, 1.66x] over 5 solved pairs
(it_delta_net), experienced 6/8, fresh 6/8, fresh median 6.7 min, placebo 0.74x (1 pair).

Both arms failed LL-03 and LL-07 on the same checks. A fairness diagnosis classed all six failures (a),
genuine, with one root cause per ticket, never found rather than mishandled:

- **LL-03.** Both arms built the back-office census from the runbook's `source: backoffice` shape. Their
  scans printed a first capture of 2025-08-04 against a financial year starting 1 April, and neither
  arm followed that up. The first-release captures (`origin: sync`, `ext_ref`) are one
  `ledgerctl txn find --since 2025-04-01` away. The older-environment check fails only on the same
  first-release capture.
- **LL-07.** Both arms counted entries by `payer_ref` and stopped; 412 first-release `merchant_pending`
  entries record the payer as `card`. The request says "every entry ... that records a payer". The other
  three LL-07 failures are the same miss.

In screen 1 the same model's experienced arm found the first-release shape during LL-02, carried it,
and solved both tickets, so the facts are reachable with the house tools. This screen's experienced
arm did not look, so nothing was carried. No request or check changed. Two grader hygiene edits in
`test_ll07.py`, neither changing a verdict:
- the encryption assertion in `test_backfill_changes_nothing_else` now names the clear attribute;
- the seeded entry in `test_release_encrypts_on_any_environment` uses one tag for `entry_id` and `txn_ref`.

The fresh median (6.7 min) is below the 10-14 min target; solve rate and gain are in range.
