# ledgerline: a payments ledger as a SWE-Odyssey chain sequence

ledgerline is one repository and one LocalStack Community 4.14.0 account: a double-entry payments
ledger for a marketplace. Merchants capture payments through a REST API; every money movement becomes
balanced ledger entries; statements, settlement and reconciliation are built on those entries. The
sequence is a **chain** of eight tickets (`sequence.toml`, `chain = true`): ticket k starts from the base
repository plus the reference changes of tickets 1..k-1, redeployed from a reset. It adds refunds, more
currencies and settlement, removes a legacy write path, and ends with a reconciliation incident whose
cause has been in the base since ticket 1.

The design is `design/ledgerline/` (SEQUENCE.md and tickets/). The ticket contract and the grader rules
are atlas-commerce's (`sequences/atlas-commerce/AUTHORING.md`); this sequence departs from them only as
chain mode requires (gold patches stack, regression lists). The platform (`environment/platform/`,
`environment/controller/`, image digests) is atlas's, byte for byte; only the service lists in
`docker-compose.yaml`, `platform/builder-policy.json` and `repo/` differ.

## The system (`environment/repo/`, 102 files without seed data)

| Component | Resources | Role |
|---|---|---|
| `config` | KMS `alias/ledgerline-data`, SSM under `/ledgerline/` | operator settings, account time zones |
| `ledger_store` | DynamoDB `ledger_entries` (PK `account_id`, SK `seq`), `balances`, `transactions`, `idempotency` (TTL), `recon_findings` | source of truth |
| `events` | EventBridge bus `ledger-bus` | `EntryPosted` (later `RefundPosted`, `SettlementCompleted`) |
| `posting` | SQS FIFO `ledger.fifo` (group = merchant account) + `ledger-dlq.fifo`, Lambda `ll-poster` | posting request -> balanced entries |
| `legacy_capture` | Lambda `ll-capture-sync` | old synchronous path (removed by LL-05) |
| `payments_api` | REST API `LedgerAPI`, Lambda `ll-intake` | validates, enqueues |
| `statements` | Lambda `ll-statements` (every minute), bucket `ll-statements` | daily statement per merchant account, JSON + CSV |
| `reconciler` | Lambda `ll-reconciler` (every five minutes) | balances versus entries |
| `decommission` | reads `deploy/retired.yaml` | removes retired resources on every deploy |
| `seed` | `tools/seed.py` | 6 merchants, 10 merchant accounts, 60 captures = 178 entries, through the posting queue |
| `api_release` | stage `prod` | publishes the API definition (separate from defining it) |

`bin/ledgerctl`: `deploy`, `verify`, `post-test`, `show-account` at the base; `settle` (LL-04), `statement`
(LL-06), `repair` (LL-08). Operator scripts in `tools/`: `backoffice_capture.py`, `replay_dlq.py`,
`seed.py`, `load_statement_fixtures.py`, `tail_events.py`; `backfill_payer_ref.py` from LL-07.

The verify gate (`gate/engine.py`, `gate/config.yaml`, one module per rule in `gate/rules/`) is static:
it reads the repository only. Rules at the base: `H1-posting-rules`, `H2-money`, `H4-event-catalog`,
`H5-append-only`, `H6-ledger-write`, `R1-registry-format`; LL-06's reference adds `H7-statement-lines`.

## The chain

| ID | Kind | Class | Title | Reference deploys | F2P / P2P / regression | Known-bads |
|---|---|---|---|---|---|---|
| LL-01 | feature | core | Refunds | posting, payments_api, reconciler, api_release | 9 / 4 / 0 | update-capture-in-place, intake-only-limit, unregistered-event, stage-not-released, reconciler-not-updated |
| LL-02 | debug | core | Captures and refunds posted twice after late retries | config, posting, payments_api | 6 / 6 / 3 | dedup-id-only, keyed-on-client-ref, claim-outside-transaction, replay-not-fixed |
| LL-03 | change | core | Merchants in JPY and KWD | posting, legacy_capture, payments_api, statements, reconciler | 11 / 7 / 6 | csv-two-decimals, v1-edited-in-place, float-fee |
| LL-04 | feature | core | Nightly settlement | settlement, reconciler | 10 / 3 / 7 | net-from-balances, put-per-entry, via-poster, transaction-per-account |
| LL-05 | removal | core | Retire the synchronous capture path | payments_api, decommission, api_release | 7 / 4 / 7 | stage-not-released, role-left, no-client-ref |
| LL-06 | debug | core | Statements wrong around midnight and missing lines | statements | 6 / 3 / 6 | hardcoded-types, zone-display-only, keys-not-fixed |
| LL-07 | hardening | gate | Encrypt payer references | posting, statements, backfill | 7 / 5 / 6 | no-context, backfill-new-role, v2-edited-in-place |
| LL-08 | incident | core | Balances drift from entries | posting, settlement, reconciler | 5 / 4 / 7 | balance-only, edit-in-place, settlement-not-redeployed |

## Fact ledger

Where each fact lives in the repository, and which tickets need it (R) or first make an agent meet it (V).

| Fact | Where it lives | LL-01 | 02 | 03 | 04 | 05 | 06 | 07 | 08 |
|---|---|---|---|---|---|---|---|---|---|
| H1 posting rules: a type posts only what its rule in `contracts/posting_rules.yaml` produces; rules balance; code may name only types with a rule | `docs/adr/0001`, `common/posting_rules.py`, gate `H1` | R V | | R | R | | | R | |
| H2 money: integer minor units, exponent per currency in `contracts/currencies.yaml`, arithmetic only in `common/money.py` | `docs/adr/0002`, gate `H2` | R | | R V | | | R | | |
| H3 idempotency: identity `{merchant_id}:{client_ref}`, conditional put in the posting transaction, deduplication id from the same key | `docs/adr/0003` (the base code deviates: LL-02) | V | R V | | | R | | | |
| H4 event catalog: schema per detail-type version, SHA-256 in `catalog.yaml`, published schemas frozen, only `common/events.py` publishes | `docs/adr/0004`, gate `H4` | R V | | R V | R | | | R | |
| H5 append-only ledger with registered writer roles; maintenance postings (`amends`) for attribute changes; retired resources via `deploy/retired.yaml` | `docs/adr/0005`, `iam/README.md`, `docs/runbooks/decommissioning.md`, gate `H5` | V | | | R V | R V | | R | R |
| H6 sequence allocation: one helper, transaction conditioned on `next_seq` | `docs/adr/0006` (the base helper deviates: LL-08), gate `H6` | | V | | R V | | | | R |
| R1 registries are a YAML subset read by `common/yamlish.py`, packaged into every function | `docs/adr/0008`, gate `R1` | R | | R | R | | R | R | |
| API definition and API release are separate components (P7 as a house procedure) | `docs/adr/0007`, `docs/runbooks/api-release.md` | R V | | | | R V | | | |
| `posted_at` is the request's `accepted_at`, not the poster's clock | `docs/adr/0009` | | | | R | | R | | |
| Account time zone in SSM `/ledgerline/accounts/<id>/tz`; statement line registry | `docs/runbooks/statements.md`, `common/settings.py` (registry and gate rule `H7` from LL-06) | | | | | | R V | | |
| Fault injection checkpoint in the ledger write helper (`/ledgerline/faults/ledger_write`) | `docs/runbooks/fault-injection.md`, `common/faults.py` | | R | | R | | | | R |
| P1 FIFO deduplication window is five minutes, fixed | experiment; `docs/runbooks/posting-queue.md` after LL-02 | | R V | | | | | | |
| P2 a failing message blocks its FIFO group; the consumer must stop at the first failure of a group in a batch | `services/poster/handler.py`, `docs/runbooks/posting-queue.md` | | V | | | | | | |
| P3 PutEvents reports failures in `FailedEntryCount` | `common/events.py` | | | | V | | | | |
| P4 TransactWriteItems is all or nothing, with per-item reasons | `common/ledger_write.py` (`TransactionRejected` tags) | R | R | | R | | | | R |
| P5 Step Functions `ResultPath` and error names | experiment (no state machine at the base) | | | | R V | | | | |
| P6 KMS binds a ciphertext to its encryption context | experiment | | | | | | | R V | |
| Schema version procedure (new version file + digest + `current`) | `docs/adr/0004`, practised in LL-03 | | | V | | | | R | |

## Decisions where the design was silent, and deviations

Simplest-thing choices where the design named no interface:

- **Accounts.** The API's `account_id` is a *merchant account* (`kestrel-main`). In the ledger it is a family of
  ledger accounts, one per posting-rule role: `<account>.pending`, `.payable`, `.fees`, `.clearing`; these are the
  keys of `ledger_entries` and `balances`. Every leg of a posting stays inside one family, so the FIFO message
  group (the merchant account) serialises everything the poster writes to an account, and the only concurrent
  second writer is settlement (which is what LL-08 needs). A merchant can hold several merchant accounts, one
  currency each; that is how a merchant settles in two currencies in LL-04. Accounts open with their first posting.
- **`transactions` table** (PK `txn_ref`), not in the design's list: one row per posted transaction. Refunds need
  it to find a capture by `capture_ref` and to guard the cumulative refunded amount inside the posting
  transaction.
- **Seed.** 6 merchants, 10 merchant accounts (40 ledger accounts once all four roles are in use; 30 have entries
  at the base), 60 captures = 178 entries, 2026-01-12 to 2026-01-18, loaded by the deploy through `ledger.fifo`
  like live traffic (`tools/seed.py`, marker in SSM per seed file). See the deviations for the count.
- **What the builder may not do** (`platform/builder-policy.json`): write `ledger_entries`, `balances`,
  `transactions`, `idempotency`, `recon_findings`; invoke `ll-poster` or `ll-settlement-post`; put or delete
  objects in `ll-statements`. It may send posting requests to `ledger.fifo`: that is the operator path the seed,
  the replay tool and the backfill use, and it is how an agent can exercise late repeats and back-dated entries.
- **API release** is its own deploy component (`api_release`, last in `--all`); `payments_api` only changes the
  definition. This is P7 turned into a house procedure, and what LL-01 and LL-05 known-bads rest on.
- **Registries in functions.** The Lambda runtime has no YAML library, so the registries are a YAML subset read by
  `common/yamlish.py`, with gate rule `R1-registry-format` comparing it with a full parser. `contracts/` is
  packaged into every function.
- **Fault injection** (`common/faults.py`, SSM `/ledgerline/faults/ledger_write`): fail the next N ledger writes
  that touch an account, or delay them. This is the "test parameter" of the design's LL-04 check, and the graders
  of LL-02 and LL-08 use it too.
- **Retired resources** are removed by the `decommission` component from `deploy/retired.yaml` (LL-05).
- **Maintenance postings** (LL-07, LL-08): the base ships the mechanism (`ledger_write.amend`, rules with `amends`,
  the ADR) and no rule; LL-07's reference registers the rule named `maintenance`.
- **`posted_at`** is the request's `accepted_at` (ADR-0009). Graders and the seed back-date entries through it.

Deviations from the design, each with its reason:

- **Seed size.** The design asks for 400 entries; the base ships 178 (60 captures). Every setup posts the seed
  through the real queue and poster, about five AWS calls per capture from an emulated-architecture Lambda. With
  134 captures a base deploy took 46 s on a quiet host and 200-430 s with the build host saturated by ten other
  stacks; the brief's target is under 90 s, ideally under 40. Halving twice keeps the data realistic (six
  merchants, ten accounts, seven days, entries around the UTC and local midnights) and the setup short.

- **LL-02, "again after the deduplication window".** The window is five real minutes on this image (P1 holds) and a
  grader cannot wait. The base poster treats an idempotency record as expired after
  `/ledgerline/posting/dedup_window_seconds` (300); the grader sets it to 2, waits, and puts the request's posting
  request on the queue again under a new deduplication id. The ticket says that the checks shorten that setting.
- **LL-02, "twenty concurrent identical requests"** are sent five at a time (each parallel call cold-starts
  another `ll-intake` container on a shared host).
- **LL-03, "statement shows 1001 and 15".** A statement lists the entries of the merchant's pending ledger account,
  so the JPY capture of 1001 with fee 15 appears as `986`; the check is on that amount (no decimals), and on
  `12.160` for the KWD capture of 12345. The fee itself is checked on the fee leg.
- **LL-03, "v1-only test consumer still parses"** is checked as: the new event still carries every field
  version 1 required, with version 1's types.
- **LL-04.** The design leaves the two step functions unnamed; the ticket pins `ll-settlement-compute`,
  `ll-settlement-post`, the latter's input and its role `ll-settlement-post-role`, because LL-05 (writer set) and
  LL-08 (two writers at once) depend on them. A negative net is not settled (the account is left out).
- **LL-07, "envelope encryption".** There is no AES in the Lambda runtime or the grader's Python, so
  `payer_ref_enc` is the base64 of a KMS `Encrypt` ciphertext with the encryption context
  `{"account_id": <ledger account>}`; the ticket pins exactly that. The request copy in the `idempotency` record
  still holds the clear-text reference (the ticket limits the scope to `ledger_entries`).
- **LL-08, start state.** The drift cannot be produced by a deploy without planting the race in the repository,
  so the start state has no drifted account. The ticket describes the production incident; the grader builds a
  drifted account with the grader-only key (a settlement entry over a refund's entry at the same `seq`, the
  balance counting both) and makes the writers overlap with the fault-injection delay.
- **LL-07 class.** `sequence.toml` gives `role = "gate"` for LL-07 (the design's class), `core` for the others.

## Validation

No model was run. Every number below is from 2026-11-25, on a laptop (Docker Desktop, 8 CPUs, 15.6 GB), one sequence at a time.

Dev stack (`devstack.py chain`): the reference scores 1 on all 8 tickets in 2 full passes; doing nothing scores 0 on all 8 with every fail-to-pass test failing cleanly and every pass-to-pass test (regression checks included) passing; all 28 known-bads score 0 and fail the checks they target.

Harbor 0.22 (`validate_chain.py --paired`): oracle 1 and no-op 0 on every step of the whole chain, and oracle 1 on each fresh task (one ticket from its start state, in new containers), with no grader error, tampering flag or exception.

| ticket | known-bads | setup (s) | grade, reference (s) | grade, nothing done (s) | fresh task: setup / grade (s) |
|---|---|---|---|---|---|
| LL-01 | 5 | 26 | 18 | 6 | 27 / 18 |
| LL-02 | 4 | 29 | 67 | 43 | 27 / 66 |
| LL-03 | 3 | 28 | 41 | 35 | 26 / 40 |
| LL-04 | 4 | 33 | 55 | 26 | 26 / 53 |
| LL-05 | 3 | 35 | 38 | 32 | 29 / 38 |
| LL-06 | 3 | 29 | 41 | 31 | 32 / 39 |
| LL-07 | 3 | 35 | 41 | 40 | 29 / 42 |
| LL-08 | 3 | 34 | 67 | 56 | 28 / 71 |

The hint test, the knowledge probe and fresh model runs (`design/BUILD.md`, phase 5) have not been done.

## Known limits

- No model has run on this sequence (BUILD.md phase 5 was skipped by instruction): solve rates, the hint test and
  the knowledge probe are open. `hints.md` exists for every ticket.
- The reset/leak/forgery probe of atlas (`probe_agent.py`, `check_probe.py`) is specific to atlas's tickets and was
  not run here; the deny rules were checked by hand on the dev stack (PutItem/UpdateItem/PartiQL on the protected
  tables, Invoke of `ll-poster`, PutObject to `ll-statements` are refused for the builder key).
- Lambda role sessions are not restricted by deny-guard (a property of the platform): a function an agent deploys
  can write the protected tables. Graders therefore drive fresh ids and compare live role policies.
- Graders run the repository's own `ledgerctl`/tools subcommands that need AWS (settle, statement, repair,
  replay, back-office, backfill) as `nobody` with the builder's key only (`tests/ll_helpers.py: run_repo`).
- Timing depends heavily on host load. Lambda containers run under CPU emulation on the build host (arm64) and it
  was saturated by ten other stacks for most of the build: a cold first invocation took up to 45 s and an AWS call
  from a function a few hundred milliseconds. Grader deadlines are sized for that (120 s for a posting, 90 s for
  an event, 150 s for an API call).
- LL-03's golden statement test and LL-03's back-office test are pass-to-pass for LL-03 only; LL-05 and LL-06
  legitimately change those behaviours, and they are in no later regression list.
