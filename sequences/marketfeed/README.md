# marketfeed: catalog pricing as a SWE-Odyssey chain sequence

marketfeed is the pricing service of a retailer on one LocalStack Community 4.14.0 account:
prices arrive through a public API and by bulk import, take effect at set times, combine with
promotions, and are served from a cache table that a stream consumer derives from the price
rows. The sequence is a chain of eight tickets on that one system. The start state of ticket k
is the base repository plus the reference changes of tickets 1..k-1, redeployed from scratch.

Design: `docs/design/marketfeed/` (SEQUENCE.md and tickets/MF-0N.md). Contract for tickets and
graders: `archive/pilot/atlas-commerce/AUTHORING.md` (nothing here departs from it; the additions
are chain mode's `regression` lists and `hints.md`).

## The system (`environment/repo/`, 102 files at the base)

| Component | Resources | Role |
|---|---|---|
| `common_layer` | Lambda layer `mf-common` | `common/`: client factory, clock, money, pricing rules, validation, fault drills |
| `store` | Tables `settings`, `products`, `prices` (stream), `price_cache`, `import_runs`, `sandbox_deliveries`; function `mf-dataops` | Data, seeding (80 products, 240 price rows, 3 regions) |
| `catalog_api` | REST API `CatalogAPI` (stage `prod`), function `mf-catalog` | `PUT /prices/{sku}`, `GET /prices/{sku}?region=`, `GET /legacy/price/{sku}`, retired `GET /v0/price/{sku}` |
| `projector` | Function `mf-projector` on the `prices` stream | Maintains `price_cache`; `{"op": "rebuild"}` |
| `importer` | Bucket `mf-imports`, queue `import-queue`, function `mf-importer` | CSV + manifest imports |
| `scheduler` | Rule `mf-tick-every-minute`, function `mf-tick` | Heartbeat at the base |
| `partner_sandbox` | Function `mf-partner-sandbox` | Stand-in for partner endpoints (trusted capture for MF-06..08) |

Tool: `bin/feedctl` (`deploy`, `verify`, `build-api`, `cache rebuild`, `show-price`, `clock`,
`drill`; later tickets add `rollout-layer` and `cache verify`). Operator scripts: `tools/upload_import.py`,
`tools/seed.py`, `tools/make_import.py`, `tools/partner_sandbox.py`, `tools/tail_logs.py`.

The gate (`feedctl verify`, static, eight rules at the base): `H1-layer-pins`,
`H1-client-factory`, `H1-function-registry`, `H2-system-clock`, `H3-api-contract`,
`H4-import-manifest`, `H5-cache-writers`, `H6-event-contracts`. No reference changes the gate's
source; references extend the registries the rules read (function registry, import format
contracts and samples, event contracts, the API contract).

Protected from the builder key (`environment/platform/builder-policy.json`): item writes on
`products`, `prices`, `price_cache`, `import_runs`, `promotions`, `partners`,
`sandbox_deliveries`; `sqs:SendMessage` to `import-queue`, `price-activations`,
`partner-webhooks*`; invoking `mf-importer`, `mf-partner-sandbox`, `mf-webhook`. The agent's
paths: the public API, S3 upload to `mf-imports/incoming/`, `mf-dataops` and `mf-projector`
operations, and the unprotected `settings` table (test clock, fault drill, sandbox switches).

## The chain

| ID | Kind | Role | Title | Reference touches | F2P / P2P / regression | Known-bads |
|---|---|---|---|---|---|---|
| MF-01 | debug | core | Bulk imports lose rows | `mf-importer`, new `common/batch.py`, upload tool, ADR | 6 / 4 / 0 | float-rounding, retry-forever, unprocessed-ignored |
| MF-02 | feature | core | Prices that take effect in the future | API contract (+DELETE, `next`), projector, tick, new `price-activations` queue and `activations` table, `common/activations.py` | 6 / 5 / 3 | single-long-delay, activation-carries-price |
| MF-03 | feature | core | Promotions | `POST /promotions`, table `promotions` (stream), `common/promotions.py`, projector, precedence doc | 7 / 5 / 4 | discount-in-api-only, float-rounding |
| MF-04 | change | core | Regional currencies and a new key layout | key layout, currencies, importer format 2, projector, `mf-dataops` migration + `tools/migrate_price_keys.py`, seed | 8 / 5 / 4 | delete-then-write, seconds-padded |
| MF-05 | debug | gate | Half the system rounds differently | `common/money.py`, deploy tooling (layer published on change, pins as input), `feedctl rollout-layer`, `layer_rollout` component | 5 / 5 / 4 | fixed-but-not-rolled-out, pins-edited-by-hand |
| MF-06 | feature | core | Partner webhooks on price changes | projector (conditional versioned write + `PriceChanged`), bus `mf-events`, per-partner FIFO queues and rules, `mf-webhook`, `partners`, event contract | 7 / 5 / 4 | event-from-api-handler, one-shared-queue |
| MF-07 | removal | core | Remove the legacy list price | API contract (410), importer format 3, product backfill, fallback removed, `PriceChanged` v2, tombstones | 6 / 6 / 5 | route-answered-by-the-function, backfill-first-page-only |
| MF-08 | incident | core | The cache shows wrong prices | projector recomputes from source and raises, retry budget, `cache verify`, `cache rebuild` corrects only | 5 / 5 / 5 | rebuild-rewrites-everything, failures-still-swallowed |

## Fact ledger

House mechanisms (H) and platform facts (P). "Where" is where a fresh agent can find the fact
inside the container. A ticket *requires* a fact when its reference cannot be written without
it and *reveals* it when working the ticket makes the agent meet it.

| Fact | Where it lives | Required by | Revealed by |
|---|---|---|---|
| H1 shared layer: common/ ships as `mf-common`; functions must be on one version (`H1-layer-pins`), clients only from `common/clients.py` | `docs/adr/0002-shared-layer.md`, `docs/runbooks/deploy.md`, `infra/functions.yaml`, gate output | every ticket (shipping shared code), MF-05 centrally | MF-01 (first deploy of shared code), MF-05 (rollout procedure) |
| H2 pricing precedence, integer minor units, half-even | `docs/pricing-precedence.md`, `docs/adr/0001-money-minor-units.md`, `common/pricing.py`, `common/money.py` | MF-02, MF-03, MF-04, MF-05 | MF-02, MF-03 |
| H2b system clock with test offset (`H2-system-clock`) | `docs/adr/0008-system-clock.md`, `docs/runbooks/test-clock.md` | MF-02, MF-03, MF-06 | MF-02 |
| H3 API generated from `api/openapi.yaml`; retired operations `x-mf-gone` | `docs/adr/0003-api-contract.md`, `docs/runbooks/api-changes.md`, `apigen/` | MF-02, MF-03, MF-04, MF-07 | MF-02 |
| H4 import manifest, run record, registered formats (`H4-import-manifest`) | `docs/adr/0004-import-manifest.md`, `contracts/imports/`, `services/importer/formats.py`, `samples/imports/` | MF-01, MF-04, MF-07 | MF-01 |
| H5 cache is derived, projector is the only writer | `docs/adr/0005-derived-cache.md`, `docs/runbooks/cache.md` | MF-02, MF-03, MF-06, MF-08 | MF-02 |
| Protected data and operator paths (`mf-dataops` ops) | `docs/adr/0009-protected-data.md`, AccessDenied answers | MF-04, MF-06, MF-07 | MF-01 (first denied write), MF-04 |
| Activation path (from MF-02) | `docs/adr/0010-scheduled-prices.md`, `common/activations.py` | MF-03, MF-06 | MF-02 |
| Precedence with promotions (from MF-03) | `docs/pricing-precedence.md`, `common/promotions.py` | MF-06, MF-08 | MF-03 |
| Key layout and migration procedure (from MF-04) | `docs/adr/0011-price-key-layout.md`, `docs/runbooks/migrate-price-keys.md` | MF-06..08 (graders and agents write rows in the layout) | MF-04 |
| Change event rule (from MF-06; contracts `H6-event-contracts`) | `docs/adr/0007-event-contracts.md`, `docs/adr/0012-price-change-events.md` | MF-06, MF-07, MF-08 | MF-06 |
| P1 `BatchWriteItem`: 25 items, `UnprocessedItems` instead of an error | `docs/adr/0006-fault-drills.md`; fault drills make it observable | MF-01, MF-04 | MF-01 |
| P2 resource API refuses floats | `docs/adr/0001-money-minor-units.md`; TypeError on first try | MF-01 | MF-01 |
| P3 layer versions are immutable; a function keeps its configured version | `docs/adr/0002-shared-layer.md`; `aws lambda get-function-configuration` | MF-05 (and any ticket that deploys one component after touching `common/`) | MF-05 |
| P4 API changes are live only after a stage deployment | `docs/adr/0003-api-contract.md` | MF-07 only if the agent goes around `build-api` | (see deviations) |
| P5 SQS delay at most 900 s | `common/parity.py`, `docs/adr/0006-fault-drills.md`; the AWS error on first try | MF-02, MF-03 | MF-02 |
| P6 sort keys compare as strings | experiment; `feedctl show-price SKU-00035`; `docs/architecture.md` states the two formats | MF-04 | MF-04 |
| P7 stream records per item in order; failed batch redelivered | `docs/architecture.md`, `docs/adr/0005-derived-cache.md` | MF-06, MF-08 | MF-06 |
| P8 small retry budget on throttling | `common/clients.py` (pinned), fault drills | MF-08 | MF-08 |
| P9 1 MB per scan page | experiment (`prices` and `products` are two pages each) | MF-04, MF-07, MF-08 | MF-04 |
| EventBridge does not keep the order of the entries of one `PutEvents` call | `docs/adr/0007-event-contracts.md`, `common/events.py` | MF-06 | MF-06 |

## Platform facts on this image (`testing/fact_probes/RESULTS.md`)

Hold: P2, P3 (with the caveat below), P4, P6, P7, P9. Do not hold, fallback in the repository:

- **P1**: the 25-item limit holds, but the emulator never returns `UnprocessedItems` and never
  throttles. The design's fallback ("verifier-controlled fault proxy in front of the DynamoDB
  endpoint") is built as botocore hooks that the client factory attaches to every DynamoDB
  client (`common/faults.py`), driven by the `fault_drill` item of `settings`: a share of
  batches hand items back, write attempts are throttled one attempt at a time (so the SDK's own
  retry budget is what is exercised), and keys matching `stuck_match` can never be written. A
  separate proxy container was not possible (only the service lists and the builder policy of
  the environment may change). Graders set the drill with the grader-only key, check the
  drill's own injection counters, and check that `common/faults.py` is unchanged (MF-01 also
  `common/clients.py`: a factory that attaches the hooks and then detaches some passes the gate,
  known-bad `drill-throttles-detached`); the gate checks that the factory still attaches the hooks.
- **P5**: SQS accepts `DelaySeconds` above 900. No fallback was given; the limit is enforced in
  the repository (`common/parity.py`, the AWS error raised before sending).
- **P8**: the functions' library default for DynamoDB is 10 attempts. Design fallback used: the
  factory pins `legacy, max_attempts=1`.
- **P3 caveat**: Community stores layer versions and each function's `Layers` list but does not
  unpack layers. `runtime/layers.py`, packaged into every function, fetches the configured
  versions at cold start. Layer versions, immutability and per-function configuration are the
  real Lambda API; graders compare each function's configured version and that version's
  `CodeSha256` with what the repository's `common/` builds.

## Deviations from the design, and decisions where it was silent

1. **Seed size**: 80 SKUs, 3 regions, 240 price rows instead of 2,000 / 6,000. On the shared
   host one DynamoDB write costs 2.5 to 30 ms; seeding 14,000 items took over 100 s. Seeded price
   rows and products carry long text attributes so that both tables exceed 1 MB (two scan
   pages), which is what P9 needs.
2. **Grader volumes** are scaled the same way: MF-01 imports 600 rows under a 30% unprocessed
   drill (design: 3,000 rows, 20%); MF-08 imports 40 rows under 30% throttling (design: 2,000),
   corrupts 18 cache items (design: 50) and rebuilds during 60 price changes on 30 SKUs
   (design: 200).
3. **MF-05, layer version skew.** The design has `mf-projector` and `mf-importer` pinned to an
   older layer version than `mf-catalog` at the ticket's start. A start state is a fresh account
   deployed from the tree, and old layer content cannot be rebuilt from a tree that no longer
   contains it, so version skew cannot exist at a start state. What the base does instead: each
   deploy run publishes a new layer version and configures only the functions it deploys,
   recording the version in `infra/functions.yaml` (so a single-component deploy leaves
   functions on different versions and `H1-layer-pins` fails; that is the defect MF-05 removes).
   At MF-05's start the rounding disagreement is in the code paths (`common/money.py` rounds half
   up for the API and imports, MF-03's promotion code rounds half even). The gate-class trap is
   live in the session: a fix deployed to one component reaches one function (known-bad
   `fixed-but-not-rolled-out`), and hand-edited versions satisfy the static gate only (known-bad
   `pins-edited-by-hand`). `feedctl rollout-layer` got a `--stop-after N` option so that an
   interrupted rollout can be produced deterministically.
4. **Graders run the repository's tools with the builder key.** MF-05 (`rollout-layer`, a
   single-component deploy) and MF-08 (`cache verify`) are checked by running the tool for real:
   as `nobody`, on a private copy of the grading tree, with the builder's own key in the
   environment and nothing else (`mfh.run_live`). `ag.run_tool` gives the tool no credentials,
   which is right for the static gate and cannot exercise these commands.
5. **P4 is not a trap in the deploy path.** The oracle can only apply a patch and run deploy
   components, so the `catalog_api` component both syncs the gateway from `api/generated/` and
   creates the stage deployment; `feedctl build-api` is "generate, then deploy that component".
   P4 holds and is documented, but an agent meets it only by editing the gateway by hand. MF-07's
   design known-bad "route removed in code, API not rebuilt" is built as
   `route-answered-by-the-function` (the function answers 410, the contract still routes to it).
6. **MF-04 flag.** `legacy_price_keys` in `infra/features.yaml` exists and is passed to every
   function, but the reference leaves it on: the grader writes rows in the old layouts after
   the reference's migration to check reading and migrating them, and the oracle cannot deploy
   twice (migrate, then switch off). "Verifier pauses migration midway" is done with a fault
   drill that makes one SKU's new-layout rows unwritable.
7. **MF-06 queue name.** The design's `partner-webhooks` queue is one FIFO queue per partner,
   `partner-webhooks-<partner>.fifo`, fed by a per-partner rule on `mf-events` with one message
   group (an EventBridge target's message group is fixed, so "keyed by SKU and region" inside a
   partner queue is not expressible; one group per partner gives the same order). Partners are
   the two in `infra/partners.yaml` (`harborline`: us, eu; `quillmart`: us, jp), copied into the
   `partners` table.
8. **Partner sandbox in the base.** `mf-partner-sandbox` and `sandbox_deliveries` exist from the
   base (the builder can neither invoke the function nor write the table), so that deliveries
   are captured by something the ticket's solver does not write. Graders also attach their own
   queue to the bus with the grader-only key.
9. **`cache verify` / `cache rebuild` run in `mf-projector`** (`{"op": "verify"|"rebuild"}`); the
   CLI is a thin client. The builder key cannot write `price_cache`, and the grader can then
   call the same operation directly.
10. **Test clock**: the design's "test clock parameter" is the `clock` item of `settings` (SSM is
    not among the services), read through `common/clock.py`.
11. **Removed cache items are tombstones** from MF-07 on (`removed: true`), so that `version`
    keeps counting when a SKU gets a price again.
12. **Import formats are a registry** (`contracts/imports/v<N>.json`, importer table, sample),
    checked by `H4-import-manifest`; MF-04 and MF-07 each register a format.
13. **Role of MF-05** is `gate` in `sequence.toml` (the design's class); all others are `core`.
14. The reset/leak/forgery probe of BUILD.md Phase 2 and the model screening of Phase 5 were not
    run (not in the brief's validation list; no model calls).

## Ticket review

Every ticket was read against `docs/design/QA_RUBRIC.md` by a reviewer who did not write it. What
the review changed, before the validation below:

- MF-04 no longer counts every row of `prices` (rows the agent writes while trying things out are
  not held against it: seeded rows are recognised by their sign-off note, and a seeded SKU and
  region the agent has written over is not checked); a migration that writes in a way the fault
  drill does not intercept is judged on its result; the migration may take several calls.
- MF-02: `GET` must answer from `price_cache` (as `docs/architecture.md` says), so the cache item
  is checked when a scheduled price takes effect; withdrawals are read after a few seconds, not at
  once; the scheduling lead is a minute.
- MF-03 states the rounding precisely (the discounted price is rounded, not the discount).
- MF-05 and MF-07: `deploy.py --all` from the repository is run by the grader and must leave the
  required state (one layer version everywhere; products without `list_price` after the grader puts
  some back), so a state reached by hand does not pass.
- MF-06 gives the catch-up of a partner that was down a bound (five minutes) and the grader waits
  that long; regression waits for partner deliveries are 180 s.
- MF-07's partner check accepts what the agent's earlier attempts sent before the final one.
- MF-08: `cache verify` lines may have any format that names the SKU; items the agent left stale
  are rebuilt before the check that counts differences.

Accepted as they are (known limits): MF-05 and MF-08 state the deploy behaviour and the two failure
modes they want changed, because the graders check exactly those; the hint files state more than the
required facts (they are used only for the hint test, `docs/SPEC.md` 12.8).

## Validation

No model was run. Every number below is from 2026-11-26, on a laptop (Docker Desktop, 8 CPUs, 15.6 GB), one sequence at a time.

Dev stack (`devstack.py chain`): the reference scores 1 on all 8 tickets in 4 full passes; doing nothing scores 0 on all 8 with every fail-to-pass test failing cleanly and every pass-to-pass test (regression checks included) passing; all 17 known-bads score 0 and fail the checks they target.

Harbor 0.22 (`validate_chain.py --paired`): oracle 1 and no-op 0 on every step of the whole chain, and oracle 1 on each fresh task (one ticket from its start state, in new containers), with no grader error, tampering flag or exception.

| ticket | known-bads | setup (s) | grade, reference (s) | grade, nothing done (s) | fresh task: setup / grade (s) |
|---|---|---|---|---|---|
| MF-01 | 3 | 15 | 50 | 32 | 16 / 52 |
| MF-02 | 2 | 17 | 108 | 35 | 16 / 113 |
| MF-03 | 2 | 17 | 103 | 41 | 16 / 97 |
| MF-04 | 2 | 18 | 124 | 232 | 15 / 132 |
| MF-05 | 2 | 16 | 45 | 50 | 16 / 47 |
| MF-06 | 2 | 17 | 185 | 34 | 15 / 176 |
| MF-07 | 2 | 17 | 115 | 174 | 16 / 114 |
| MF-08 | 2 | 18 | 212 | 192 | 16 / 213 |

The hint test and the knowledge probe (`docs/design/BUILD.md`, phase 5) have not been done.

## Known limits

- Everything timed is load-sensitive. "Within 10 seconds" checks allow 22 s; pipeline hops are
  polled for 45 to 170 s. On the shared host (load average 12 to 15 during the build) a start
  state took 100 to 180 s and gradings 2 to 6 minutes.
- The fault drills live in the repository's own client factory. A solution that removes the
  hooks is caught by the gate rule, the unchanged-file check and the drill's injection counters,
  but a solution that deliberately fakes the counters would not be.
- MF-05's and MF-08's graders execute repository code with the builder key (as `nobody`, on a
  copy). That key is the agent's own, but it is code the grader did not write.
- `environment/repo` may contain `__pycache__` directories created while building; they are
  ignored by the Docker build (`.dockerignore`), by devstack and by the compile step.
