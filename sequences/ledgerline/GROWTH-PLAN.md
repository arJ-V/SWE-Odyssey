# ledgerline growth plan (serial streams)

Target: `environment/repo` from 325k to about **1.3 M characters** of hand-written Python, YAML, JSON
and prose (design: `docs/design/ledgerline/HARDENING-V2.md`, section 3.5 and "v2 build"). Built by
**six stream agents run one at a time**, in the order below, about 160k each, then one **integration
pass** by the builder. Every stream logs to `sequences/ledgerline/GROWTH-LOG.md`.

## Ground rules for every stream

- **Real, interlocked, not filler** (D6). Every file is something a payments team would have: deployed,
  called, tested or cited. No generated padding, no copies of a service with names changed.
- **Every subsystem consumes a core contract** (posting rules, the event catalog, money and currencies,
  merchant terms, payout holds, the idempotency identity, the append-only ledger) through the existing
  module (`common/posting_rules.py`, `common/events.py`, `common/money.py`, `common/terms.py`,
  `common/holds.py`, `common/idempotency.py`, `common/ledger_read.py`), so a ticket that changes the
  contract meets it (L5). Each stream names, in its log, every consumer a ticket must keep whole.
- **No confessions, no production.** The repository never describes production. Forbidden strings
  (`rg -n -i -f testing/grader/forbidden.txt environment/repo`, written by stream 1 from this list): every
  production merchant and account id (`generate.py`'s `MERCHANTS`: `kestrel`, `harbor`, `yuzu`,
  `pinecrest`, `saffron`, `tidewater`, `orchid`, `larkspur`, `quayside`, `fernway`, `tallow`, `oakmere`,
  `hollin`, `ashgrove`, `brightwell`, ... all 40), `ext_ref`, `"card"` as an attribute, `origin`
  next to `sync`, `pm-`, `FIN-20`, `INC-20`, `R-1`, `breakglass`, `ll-support-role`, `dw-export`,
  `platform_absorbs`, `dispute_liability`, `chargebacks_and_refund_losses`, `first release`,
  `mid-February`, `outage` (as our own incident), `acquirer`. Examples use `mer-example`,
  `example-main`, `mer-devshop`. Postmortems describe *other* incidents only.
- **Do not touch what the tickets change**, except where a row says so: every file a gold patch touches
  (`cat tickets/*/gold.patch | grep '^diff --git'`: the poster, intake, statements, reconciler,
  settlement compute, payouts' `files.py`, the GL handler, the portal handler, the risk feed, `ledger_write`,
  `idempotency`, `money`, `crypto`, `repair`, `settings`, `terms`, `bin/ledgerctl`, the registries in
  `contracts/`, `deploy/components/{config,decommission,gl_export,payments_api}.py`, `deploy/retired.yaml`,
  `deploy/ops/`, `gate/config.yaml`, ADRs 0002, 0005, 0006, 0010, the runbooks and docs the golds edit),
  `tickets/`, `testing/`, `environment/platform/`. New code goes in new modules; `bin/ledgerctl` gains
  subcommands only through a `bin/ledgerctl.d/` plugin directory that stream 1 adds with a one-line loader
  (coordinated so every gold still applies). ADR numbers 0019 and 0020 are the tickets'; growth uses 0021+.
  **Golds must keep applying**: after your change, every gold and known-bad applies to its start state
  (`testing/tools/rebase.py`). If one cannot, stop and log it.
- **Production stays fixed.** No stream edits the generator; a subsystem that needs production rows for
  realism asks the builder in its log (the integration pass adds them).
- **Budgets** (ruling 8): at most **6 new Lambda functions** in total, at most **4 new queues**, no new
  REST API; the base deploy on the devstack at most 90 s; LL-08's start-state deploy at most 240 s; grading
  per ticket at most about 300 s. A stream that would exceed a budget stops and logs it.
- **Tests** live with their stream (`tests/<area>/`, pytest with in-memory fakes, no AWS) and stay green.
- **Box:** odyssey-build-5, `~/SWE-Odyssey`. rsync `sequences/ledgerline/` (with `--delete`, excluding
  `'* 2*'`) and nothing else. No model API calls, no git commits, no keys on disk, no self-matching
  `pgrep -f` wait loops.

## Streams, in build order

| # | Stream | Size | Owns (may create or edit) | Interlocks it plants | Done when |
|---|---|---|---|---|---|
| 1 | **Console and merchant lifecycle** | 160k | `services/console/` new modules (merchant status changes, account opening, KYC states, terms history queries, hold reports), `common/console_*.py`, `bin/ledgerctl.d/` (the loader line in `bin/ledgerctl` and the plugin package), `docs/runbooks/console-*.md`, `tests/console/`, `testing/grader/forbidden.txt` | LL-05: a hold report and a "merchants frozen" view read `common/holds.py` (they must show the incident's freezes lifted and the others active); LL-08: the terms history view lists every structured field (`chargeback_liability` must appear after LL-08); LL-01: a fee preview command computes through `common/fees.py` with the merchant's terms | console routes unchanged (no new API); `ledgerctl` plugins listed in `--help`; deploy and `verify` clean at the base; every gold applies; log |
| 2 | **Payouts and treasury** | 160k | `services/payouts/` new modules (bank returns, payout reconciliation, schedules daily/weekly, rail routing), `services/payout_returns/` (one Lambda), `contracts/payout_rails.yaml`, `docs/runbooks/payouts-*.md`, `tests/payouts/` | LL-04: the returns file and the payout reconciliation format amounts through `common/money.py` (must pass the currency after LL-04: a second payout consumer of exponents); LL-05/LL-08: returns re-credit payable and must never pay a merchant with an active hold or held money; LL-02: payout requests keep their identity on retry | returns posted through the poster (a new posting rule is a ticket-level change: use maintenance or existing types only); tests green; every gold applies; log |
| 3 | **Finance: journals, period close, reports** | 160k | `services/finance_reports/` (one Lambda: daily trial balance, merchant balance report, settlement report), `common/journal.py` (reads `contracts/gl_mapping.yaml`), `contracts/report_columns.yaml`, `docs/runbooks/finance-*.md`, `tests/finance/` | LL-01 and LL-08: the settlement report lists entries by the settled types it reads from settlement's list, and the trial balance maps every posting rule (a new type without a mapping fails the report, as the GL export does); LL-04: report amounts by currency; LL-07: reports never print payers | reports reproduce the GL export's totals for a dev day; tests green; every gold applies; log |
| 4 | **Merchant portal, webhooks and SDK** | 160k | `services/portal_*` new modules (payouts list, refunds list, disputes list with an empty state before LL-08), `services/webhooks/` (one Lambda on `ledger-bus`: signed merchant webhooks), `contracts/webhooks/`, `clients/python/` (refunds, pagination, webhook verification), `docs/api-*.md`, `tests/portal/`, `tests/sdk/` | LL-07: webhooks forward event details and must stop carrying `payer_ref` (a third payer consumer); LL-02: the SDK's refund retries keep `client_ref`; LL-06: the portal statement list uses the fixed keys after LL-06; LL-08: the disputes list reads the dispute postings | webhook rule deployed, signed payloads verified by the SDK's helper; tests green; every gold applies; log |
| 5 | **Risk and the processor** | 160k | `services/risk_rules/` (one Lambda: velocity rules over `risk_signals`, merchant risk scores), `services/processor_*` new modules (fee reports, chargeback report matching, recon exception workflow), `contracts/risk_rules.yaml`, `docs/runbooks/risk-*.md`, `docs/runbooks/processor-*.md`, `tests/risk/`, `tests/processor/` | LL-07: the velocity rules key on what `ll-risk-feed` stores (after LL-07: the fingerprint); LL-08: the chargeback report matches disputes to captures through `common/processor.py` and must count holds; LL-04: processor fee reports in the charge's currency | risk rules run on a dev day's signals; tests green; every gold applies; log |
| 6 | **Docs, observability, tests** | 200k | `docs/adr/0021-0030`, `docs/runbooks/` new files, `docs/postmortems/` (six other incidents: a KMS throttling day, a schedule that fired twice, a processor report in the wrong encoding, a console double-submit, a statement bucket permission change, a Lambda package over the size limit), `docs/architecture.md` new sections at the end, `common/metrics.py` (EMF) with `services/*/` call sites only in files no gold touches, alarms in a new `deploy/components/observability.py`, `tests/` for the base library | ADRs cite real files; runbooks are rules, not step lists (L4); no doc states a production value or a planted defect | file references exist (`scripts/qa/check_evidence.py`-style); forbidden-string scan clean; `pytest tests` under 60 s; every gold applies; log |

Sizes are targets: 160k ± 25k per stream (about 1.0 M in all). Measure with
`find sequences/ledgerline/environment/repo -type f -not -name '* 2*' | xargs cat | wc -c` before and after.

## Stream-agent brief (paste for each stream; fill in N and its row)

> You are growth stream **N** of ledgerline (`sequences/ledgerline/`), building real repository content
> to the plan in `sequences/ledgerline/GROWTH-PLAN.md`. Read, before writing anything: the plan (all of
> it), `sequences/ledgerline/GROWTH-LOG.md` (earlier streams, their hand-off notes),
> `docs/design/ledgerline/HARDENING-V2.md` sections 2, 3.5, 4 and "v2 build", `sequences/ledgerline/README.md`,
> and the files your stream extends.
>
> Your row: **<paste the stream's row>**. Stay inside the paths you own; the ground rules bind.
>
> Work loop: write in `sequences/ledgerline/environment/repo/`; after each coherent piece:
> 1. **Rebase check** (per stream, before anything else): every gold and known-bad still applies to its
>    start state: `LL_WORK=/tmp/ll-work python3 sequences/ledgerline/testing/tools/rebase.py` (it regenerates
>    the patches on your base; review `git diff tickets/` and keep only context changes); a patch that fails
>    names the hunk: change your file, not the patch;
> 2. rsync the sequence to odyssey-build-5, then `python3.12 scripts/atlas/devstack.py --name gs<N> up
>    sequences/ledgerline` (once), `... state sequences/ledgerline LL-01 --discard` (the base deployed over
>    production), `... sh sequences/ledgerline -- bin/ledgerctl verify`, and your stream's smoke commands;
> 3. at the end, `... state sequences/ledgerline LL-08 --gold --discard` once: the grown base with all
>    eight references deploys, and `bin/ledgerctl verify` passes;
> 4. `pytest tests` in the workstation; the forbidden-string scan.
> Never edit `tickets/`, golds, graders, `testing/` (beyond what your row owns) or `environment/platform/`.
> No commits, no model API calls, no keys on disk; wait with bounded loops, never `pgrep -f` loops.
>
> Log: append one entry to `sequences/ledgerline/GROWTH-LOG.md`:
> `## Stream N: <name> (<date>)` with: what you built (files, characters added, `wc -c` before and after),
> Lambdas and queues added (running totals against the budgets), base deploy time and `verify` result,
> golds and known-bads that still apply (all, or which fail at which hunk), interlocks planted (file:line of
> each consumer a ticket must keep whole, and which ticket), production rows you would need, anything left
> undone, hand-off notes. Then bring your devstack down and stop. Final report: the log's summary in under
> 150 words.

## Integration pass (after stream 6; the builder)

1. **Golds and known-bads** rebased on the grown base (`testing/tools/rebase.py`, then fixes by hand). References
   extended for the planted interlocks: LL-01 (fee preview, finance reports' types), LL-04 (payout returns,
   finance and processor reports by currency), LL-05 (hold reports), LL-06 (portal statement list), LL-07
   (webhooks without payers, risk rules on fingerprints), LL-08 (settlement report, trial balance, disputes
   list, chargeback report). Production rows the streams asked for go into the generator.
2. **Graders**: one consumer check per interlock (tagged E or L5), and known-bads that skip a consumer
   (`webhook-keeps-payer`, `returns-file-two-decimals`, `trial-balance-unmapped-dispute`, ...).
3. **Validation**: `compile_atlas.py check`; `validate_ticket --offline` for all eight (two at a time); one
   ticket with `--agent-reset`; `validate_chain --offline --paired`. Setup and grading time per ticket
   against the budgets.
4. **Reachability** probes (`testing/reachability/run.sh`) for all eight.
5. **Re-probe** the forced tickets: `static_leak_probe.py prepare sequences/ledgerline LL-03 LL-05 LL-07 LL-08
   --runs 3 --out <scratch>/ll/static_leak_v2 --trees <scratch>/ll/static_leak_v2_trees` (ledgerline-only;
   delete untracked `'* 2*'` files from the trees), probers by the coordinator, then normalise each patch
   (`testing/tools/normalize.py`: real catalog digests, release steps renumbered), `grade` on the box,
   `table`, `testing/static_leak/RESULTS.md`. Relabel any leak.
6. **Hints**, `trace_metrics.yaml` touchpoints, `sequence.toml`, README, and the HARDENING-V2 "v2 build"
   record (sizes before and after, budgets, validation, probe verdicts).
