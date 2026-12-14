# ledgerline growth log

One entry per stream (GROWTH-PLAN.md). Values from production are never written here.

## Stream 1: Console and merchant lifecycle (2026-12-07)

**Built** (`environment/repo`, `wc -c` over every file but `'* 2*'` and caches): 325,602 before,
495,158 after, **+169,556** characters; 159 to 193 files (34 new).

| Area | Files |
|---|---|
| Rules, shared (`common/`) | `console_lifecycle.py` (status: active, suspended, closed; who may change what; closure needs every `merchant_*` ledger account at zero), `console_kyc.py` (review states, documents per channel, expiry derived, re-verification queue), `console_accounts.py` (opening and closing merchant accounts: ids never reused, terms currency, zone per ADR-0009, ten open accounts), `console_reports.py` (frozen merchants, hold report, held-on-a-day), `console_terms_history.py` (structured fields from `default_terms.yaml` plus the row's own; timeline from the audit; version check), `console_fees.py` (fee preview and repricing through `fees.py` and the posting rules), `console_jobs.py` (client of the console jobs), `console_cli.py` (what plugins share) |
| Console (`services/console/`) | `jobs.py` (direct-invocation jobs: `merchant.suspend|reinstate|close`, `account.open|close`, `kyc.move`; team checked as for the API, refusals answered with status and code), `records.py` (conditional merchant-record write on `record_version` with its audit entry in one transaction), `lifecycle_api.py`, `accounts_api.py`, `kyc_api.py`; `handler.py` gains two lines that hand `console_job` events to `jobs.run` (no gold touches the file) |
| ledgerctl (`bin/ledgerctl.d/`) | `__init__.py` (loader), `README.md`, plugins `lifecycle`, `accounts`, `kyc`, `terms-history`, `frozen` and `holds-report`, `fee-preview`; `bin/ledgerctl` gains the loader line (before `parse_args`) and a three-line docstring paragraph, both outside every gold hunk's context |
| Runbooks | `docs/runbooks/console-lifecycle.md`, `console-accounts.md`, `console-kyc.md`, `console-reports.md`, `console-terms-history.md` (rules, not steps) |
| Tests | `tests/console/` (65 tests, unittest classes that pytest also collects; in-memory DynamoDB, SSM and Lambda fakes that run `ll-console`'s handler in process; 0.4 s) |
| Testing | `testing/grader/forbidden.txt` (every production merchant id, account id, distinctive stem and name, and the plan's word list) |

**Console routes unchanged**: AdminAPI keeps its 12 routes; the lifecycle changes are console jobs
invoked on `ll-console` (as `ledgerctl payouts run` invokes `ll-payouts`). No new table, role or
policy: the jobs use `merchants` and `console_audit`, which `ll-console-role` already has; the
console never reads the ledger (closures carry the balances `ledgerctl` observed, kept in the audit).

**Budgets**: Lambdas +0 (running total 0 of 6), queues +0 (0 of 4), no new REST API.
**Base deploy** (`state LL-01`, devstack gs1 on odyssey-build-5): reset 36.0 s, deploy 18.4 s;
`bin/ledgerctl verify`: 6 rules, 0 findings. **LL-08 start state + gold**: reset 37.8 s, deploy
207.4 s; `verify`: 7 rules, 0 findings. Smoke on the base: `dev seed`, `accounts open` with a zone,
`accounts list`, `kyc request`, `lifecycle suspend` / refused cross-team `reinstate` / `reinstate`,
`lifecycle check-close`, `terms-history`, `fee-preview`, `frozen`, `holds-report`, `audit merchant:<id>`.

**Golds and known-bads**: all 56 apply strictly (`git apply --check`, no fuzz) to their start
states. The plan's `rebase.py`, run on a copy of the sequence so `tickets/` was not written:
every ticket rebases; the regenerated patches differ from the committed ones only in hunk headers
and `index` lines (15 patches: line offsets from the `bin/ledgerctl` docstring). `tickets/` unchanged.

**Tests**: `tests/console` green on the base and on every ticket's start state plus its gold
(LL-01..LL-08); the workstation has no pytest, so there `python3 -m unittest discover -s
tests/console` (65 OK on the LL-08 gold tree). Tests derive the merchant roles from the registry,
so LL-08's `merchant_held` does not break them.

**Leak checks**: `rg -n -i -f testing/grader/forbidden.txt environment/repo`: one hit, in the base
(below), none in stream 1's files. Stream 1's 37 files grepped against every string literal, date
and case-like id of the production generator: no production fact; the only common strings are an
IANA zone name and a class name. Test and doc dates were moved off production's dates. No view
groups holds by case or reads hold reasons or clause text: `frozen` and `holds-report` show hold
ids, teams and times only (what `holds list` already shows), `terms-history` lists clause names
only (what `audit terms:<id>` already shows).

**Interlocks planted** (consumers a ticket must keep whole):

| Ticket | Consumer | What it must keep |
|---|---|---|
| LL-05 | `common/console_reports.py:53` `frozen()`, `:90` `hold_report()`, `:153` `load()` via `holds.all_holds()`; `bin/ledgerctl.d/holds_report.py:40` | the views read `active` through `common/holds.py`: checked on the LL-08 gold tree, the incident's five holds are gone from `frozen` and the other four stay |
| LL-08 | `common/console_terms_history.py:24` `structured_fields()` (from `terms.defaults()`) | `chargeback_liability` appears for every merchant after LL-08 (checked: standard value, set in the release's version) |
| LL-08 | `common/console_lifecycle.py:90` `merchant_roles()` (every `merchant_*` role) | `merchant_held` joins the closure check and the frozen view's waiting money (checked: `check-close` lists `.held`) |
| LL-01 | `common/console_fees.py:46-47` (`fees.fee_for`, `posting_rules.legs("capture")`), `:59`, `:78-79` | the preview is the poster's fee and legs |
| LL-04 (not in the row; found while building) | `common/console_fees.py:86` `format_row()` and `bin/ledgerctl.d/fee_preview.py:34` (`money.parse_major`), `:72`, `:82-84` (`money.format_minor`) without a currency | after LL-04, previews of JPY and KWD merchants need the currency passed; the reference does not do it yet |

**Production rows wanted** (for the integration pass, none required): a few merchants with a
recorded KYC review (`kyc` on the record, one verified with `expires_on` passed, one rejected) and
one suspended merchant with `suspension` and `status_history`, so `kyc due`, `kyc summary` and the
`suspended` branch of `frozen` show something on production. Their merchants must not be any of
the forced tickets' merchants.

**Base bugs recorded, not fixed**: `docs/adr/0001-posting-rules.md:7` says "In the first release"
(a forbidden string; its meaning is the v1 code history, but the plan's scan flags it).
`docs/adr/0011-payout-holds.md` "an settlement file". `testing/tools/mkstate.sh` is not executable,
so `rebase.py` (which runs it directly) fails until `chmod +x` (run with `bash` here). The
workstation image has no pytest (the README says `python3 -m pytest tests`). Payouts skip a merchant
whose record has no `status` while the base console docs never said so (now stated in
`console-lifecycle.md`).

**Left undone**: nothing in the row. Hand-off notes: (1) later streams add commands as plugins in
`bin/ledgerctl.d/` (README there); `bin/ledgerctl` itself should not change again. (2) Console
writes beyond AdminAPI go through `services/console/jobs.py` (`JOBS`), with `records.save` for the
merchant record. (3) `tests/console/console_fakes.py` has DynamoDB, SSM and Lambda fakes other
streams can reuse. (4) `testing/grader/forbidden.txt` has no comment lines on purpose (`rg -f`
would read them as patterns). Devstack gs1 is down.

## Stream 2: Payouts and treasury (2026-12-07)

**Built** (`environment/repo`, `wc -c` over every file but `'* 2*'` and caches): 495,158 before,
680,654 after, **+185,496** characters (the top of the row's range); 193 to 220 files (27 new).

| Area | Files |
|---|---|
| Registry | `contracts/payout_rails.yaml`: rails (`bank`, `platform_wallet`: payment file, currencies, fallback, processing days, cut-off, acknowledgement due, returns window, inbound prefix), schedules (`weekly`, `daily`: run days, run id), return reason codes with their action (`resend`, `merchant_action`, `finance_review`), who may decide on a return. Reads the same with yamlish and PyYAML (R1) |
| ll-payouts (`services/payouts/`) | new `rails.py` (routing with fallback, processing days, acknowledgement deadlines, reason codes, registry checks), `schedules.py` (who a scheduled run pays, run ids from schedule and day, catch-up of a past day, refusal of a future day or of a day another rule starts), `resend.py` (returned payouts sent again: gating, conditional claim per run). `handler.py`: scheduled events (`{"schedule": ...}`), rail via `rails.route`, resends planned after the hold check and written into the same payment files; the answer and `payout_runs` row gain `resent`, `resend_waiting`, `schedule`. Named runs (`run_id` + `merchants`, as graders call it) behave as before |
| ll-payout-returns (`services/payout_returns/`, new Lambda) | `handler.py` (S3 events on `ll-bank-inbound`, `reprocess`, finance's `ready`/`close`), `inbound.py` (the rails' acknowledgement and returns files, fixed-width and XML, read and written; our own `bank.txt`/`wallet.xml` read back), `returns.py` (`payout_returns` rows, checks against what we sent, decisions), `recon.py` (`payout_recon`: accepted, rejected, `*_differs`, unknown, not acknowledged, returned; overdue), `annotate.py` (notes on the payout's two entries through the maintenance path, `annotate`, identity `pr-<ref>-<suffix>`) |
| Deploy, IAM | new `deploy/components/payout_returns.py` (ORDER 74: tables `payout_returns` with `by_merchant`/`by_resend_ref`, `payout_recon`; bucket `ll-bank-inbound` with its notification; packages `services/payouts` beside its own directory for `rails.py`), new `iam/ll-payout-returns-role.json`; `deploy/components/payouts.py` gains rule `ll-payouts-daily` (TUE-FRI 06:00) and an Input on both rules; `iam/ll-payouts-role.json` gains Query/UpdateItem on `payout_returns` |
| ledgerctl (`bin/ledgerctl.d/`) | `payout_returns.py` (`payout-returns list|show|ready|close`), `payout_recon.py` (`payout-recon list|run|overdue`), `payout_schedule.py` (`payout-schedule preview|catch-up|check`), `payout_bank.py` (`payout-bank files|show|check|reprocess|simulate ack|return`), `_payouts.py` (shared, not a plugin); README rows |
| Runbooks | `docs/runbooks/payouts-schedules.md`, `payouts-rails.md`, `payouts-returns.md`, `payouts-reconciliation.md`, `payouts-bank-files.md` (rules, not steps); `payouts.md`: its first paragraph now names both schedules and the new runbooks |
| Tests | `tests/payouts/` (63 tests, unittest classes pytest also collects, 0.3 s): in-memory DynamoDB (condition and update expressions, paged scans and queries), S3, SQS and a Lambda fake that runs both functions in process; the registry, routing, days, schedules, file round trips, returns, decisions, acknowledgements, the payout run with resends, and the plugins end to end |

Files outside the row's listed paths, each needed by it and touched by no gold or known-bad:
`services/payouts/handler.py` (hooks), `deploy/components/payouts.py` (the daily rule),
`deploy/components/payout_returns.py` and `iam/ll-payout-returns-role.json` (the row's Lambda),
`iam/ll-payouts-role.json`, `bin/ledgerctl.d/` (plugins, per stream 1's hand-off), `docs/runbooks/payouts.md`.

**Deviation from the row: returns do not re-credit payable.** No posting rule moves money from
`paidout` back to `payable`, and a new rule is ticket-level. So a return posts nothing: the
payout's money is still in `paidout` (paid out, not confirmed by the rail), the return is recorded
in `payout_returns`, its entries get a note through the maintenance path (the poster, as the row's
"posted through the poster"), and the next run of the merchant sends the same amount again as a new
payment-file line (`rsd_...`), never out of payable. If the builder wants a real re-credit, it is a
`payout_return` rule plus its GL mapping (gold-touched registries).

**Budgets**: Lambdas +1 (`ll-payout-returns`; running total 1 of 6), queues +0 (0 of 4), no REST
API. New: tables `payout_returns`, `payout_recon`; bucket `ll-bank-inbound`; rule `ll-payouts-daily`.
**Base deploy** (`state LL-01`, devstack gs2 on odyssey-build-5): reset 35.1 s, deploy 19.6 s;
`bin/ledgerctl verify`: 6 rules, 0 findings. **LL-08 start state + gold**: reset 39.5 s, deploy 203.3 s; `verify`: 7 rules, 0 findings;
`payout-schedule check` clean, `preview` of a Monday: 4 merchants held (the incident's freezes lifted by LL-05's reference).
Smoke on the base: `payout-schedule check` (0 problems on production's terms), `preview` of a
Monday on production (40 due, 7 held), `dev seed`, settlement, a named run, `simulate ack` with a
rejection and `simulate return` (S3 notifications started `ll-payout-returns`; the poster applied
the notes), `payout-returns list|show|ready` (risk refused, finance-ops accepted), a second run
sending both returns again under `rsd_` references, a return of a resend (`resend_of`), a scheduled
daily run of a past Friday, the same on a Monday refused, `payout-recon run|list --exceptions|overdue`.

**Golds and known-bads**: all 56 apply strictly (`git apply --check`, no fuzz) to their start
states (start states built with `mkstate.sh`). `rebase.py`, run on a copy of the sequence so
`tickets/` was not written: every ticket rebases; the same 15 patches as in stream 1's entry
(LL-05, LL-06: `bin/ledgerctl` offsets) differ from the committed ones in hunk headers and `index`
lines only. No gold or known-bad touches a file this stream changed. `tickets/` unchanged.

**Tests**: `tests/payouts` and `tests/console` green on the workstation (Python 3.11) at the base
and on the LL-08 gold tree; on the Mac, `pytest tests` passes but for `tests/test_money 2.py`, an
untracked duplicate.

**Leak checks**: `rg -n -i -f testing/grader/forbidden.txt` over every file of this stream: no hit.
The 32 new and changed files grepped against every string literal, date and case-like id of the
production generator (770): the only common strings are attribute and table names, IAM boilerplate
and ADR numbers. Dates in docs and tests are April 2026 or 2027, after production's history. No
view prints a hold's reason or case: `preview` shows hold ids, as `holds list` does; rail and
schedule routing state nothing about which merchants use which rail.

**Interlocks planted** (consumers a ticket must keep whole):

| Ticket | Consumer | What it must keep |
|---|---|---|
| LL-04 | `services/payout_returns/inbound.py:99` `_amount()` (`money.parse_major` without a currency), used for every rail file line and trailer, and for our own payment files read back (`parse_payment_file`) | after LL-04 a KWD acknowledgement or return ("12.345") is refused as finer than the minor unit and a JPY one is read 100 times too large, and our own LL-04 `bank.txt` no longer reads back: pass the line's currency |
| LL-04 | `inbound.py:151`, `:183`, `:337-378` (`money.format_minor` in trailers and the rails' test files), `bin/ledgerctl.d/_payouts.py:42` `amount()` (every payout view), `payout_schedule.py:71`, `payout_recon.py:47-48,80,127`, `payout_returns.py:49,86` | views and simulated files in the line's currency |
| LL-05 | `services/payouts/handler.py:88` (resends planned only after `plan()`'s `holds.active_for`, `:50`), `bin/ledgerctl.d/payout_schedule.py:61` (`preview`) | after LL-05 the incident's merchants are paid again, and their ready returns go out with them; the other holds still stop both |
| LL-08 | `services/payouts/resend.py:60` `_pending_balance()` (a return waits while pending is negative) | `dispute_hold` debits pending: a merchant account with money held for disputes can show negative pending and its returns wait (`resend_waiting: pending_negative`); held money is never sent: resends send only returned amounts, payouts only payable |
| LL-08 | `services/payout_returns/annotate.py:26` (the payout's legs by role) | payouts keep their two legs on payable and paidout |
| LL-02 | `services/payouts/schedules.py:71` `run_id()`, `:79` `scheduled_run()` (run ids from schedule and day), `resend.py:110` (one claim per return and run), `annotate.py:55` (`pr-<ref>-<suffix>`) | retried or caught-up runs ask again under the same identities (`payout-<run id>-<account>`), and must be answered from the record after LL-02, not paid again |

**Production rows wanted** (for the integration pass, none required): rail answers for some
historical payouts (`payout_recon` rows, `payout_returns` rows with a few reasons, and the delivered
files with their reports under `bank-files/`), one merchant on the `daily` schedule, and
`payout_runs` rows for production's weekly runs (production has the payouts but no run rows, so
`ledgerctl payouts show <date>` and `payout-recon run <date>` find no run). None may involve the
forced tickets' merchants or their holds.

**Base bugs recorded, not fixed**: (1) a payout whose rail is neither `bank` nor `platform_wallet`
is posted but `files.write` writes no line for it (money leaves payable with no payment
instruction); `rails.route` passes such rails through unchanged and `payout-schedule check` reports
them. (2) Payout transactions do not record their currency (`header()`), so reconciliation takes
it from the merchant record. (3) Asking for a run id again overwrites its `payout_runs` row with
the second invocation's (usually empty) answer. (4) `payout_rail` cannot be changed through the
console (`terms_api.PRICING_FIELDS`). (5) `docs/architecture.md` still says "ll-payouts (weekly)"
(gold-touched; left for stream 6 or the integration pass).

**Left undone**: nothing in the row; the re-credit is replaced as above. Hand-off notes: (1) add
`ll-payouts-daily` to `ll_helpers.SCHEDULES` so graders pause it (it fires Tuesday to Friday 06:00
UTC; on production it pays nobody, no merchant is daily). (2) A grader that compares
`ll-payout-returns`' code packages it with `shared=("common", "contracts", "services/payouts")`.
(3) `payout_returns` and `payout_recon` are not in the builder policy's deny list; add them if a
grader ever reads them. `ll-bank-inbound` must stay writable for `payout-bank simulate`.
(4) `tests/payouts/payout_fakes.py` has fakes with condition and update expressions that later
streams can reuse. (5) The plugins import the functions' own modules (`_payouts.use()` appends the
service directories to the module path); keep module names distinct across `services/payouts` and
`services/payout_returns`. Devstack gs2 is down.

## Stream 3: Finance: journals, period close, reports (2026-12-07)

**Built** (`environment/repo`, `wc -c` over every file but `'* 2*'` and caches): 680,654 before,
842,394 after, **+161,740** characters; 220 to 247 files (27 new).

| Area | Files |
|---|---|
| Journal (`common/`) | `journal.py`: the GL mapping applied to ledger transactions (a transaction row's amounts, a settlement's `nets` per currency), lines numbered as `ll-gl-export` numbers them (`<txn_ref>:<currency>:<n>`, `<txn_ref>:unmapped`); `mapping_problems()` (a rule with legs and no mapping, a mapping that does not balance, an unreadable line); maintenance books nothing; a day's transactions through `transactions.by_account` for every merchant account, merchant and the platform; totals per GL account, per type, per currency; line-by-line comparison with `gl_journal`; digest; days and periods; `shown()` (the one amount formatter of the reports) |
| Registry | `contracts/report_columns.yaml`: the columns of every report and CSV (trial balance, journal by type, merchant balances with one column per role, platform balances, settlement with one column per settled type, settlement entries, GL differences), `withheld: [payer]`, finance's names for the GL accounts. Reads the same with yamlish and PyYAML (R1) |
| ll-finance-reports (`services/finance_reports/`, new Lambda) | `handler.py` (nightly: every report of yesterday; one report; period actions), `ledger_view.py` (a run reads each ledger account and day of transactions once), `trial_balance.py` (the day's movements per GL account and currency; refuses `mapping_incomplete`, `unmapped_types`, `unreadable_transactions`, as the GL export refuses to export; a period is the sum of its days), `gl_compare.py` (ledger vs `gl_journal`: `missing_in_gl`, `missing_in_ledger`, `differs`, `unmapped_in_gl`), `merchant_balances.py` (end of day per role, from the entries, never from `balances`; platform accounts beside), `settlement_report.py` (settlements through a day: net, one column per type of ll-settlement-compute's own `SETTLED_TXN_TYPES`, `carried`, `expected`, status `settled|differs|due|nothing_due`, types left on pending in the window, header nets checked), `periods.py` (`finance_periods`: close a month when every day's trial balance, GL comparison and settlement report pass; keeps the month's trial balance and month-end balances; digest; `check`; `reopen` with a reason; finance-ops only), `report_files.py` (JSON and CSV in `s3://ll-finance-exports/reports/<day>/`, `close/<period>/`) |
| Deploy, IAM | new `deploy/components/finance_reports.py` (ORDER 81: table `finance_periods`, rule `ll-finance-reports-nightly` 02:30 UTC; packages `services/settlement_compute` beside its own directory), new `iam/ll-finance-reports-role.json` (reads the ledger tables, `gl_journal`, terms; writes `finance_periods` and `reports/*`) |
| ledgerctl (`bin/ledgerctl.d/`) | `finance.py` (`finance trial-balance|balances|settlement|gl-compare|run|reports|periods|check-period|close|reopen`), `_finance.py` (shared, not a plugin); README row |
| Runbooks | `docs/runbooks/finance-reports.md`, `finance-trial-balance.md`, `finance-gl-journal.md`, `finance-merchant-balances.md`, `finance-settlement-report.md`, `finance-period-close.md` (rules, not steps) |
| Tests | `tests/finance/` (90 tests, unittest classes pytest also collects, 0.8 s): `finance_fakes.py` builds on `tests/payouts/payout_fakes.py` (adds `gl_journal`, `finance_periods`, `BETWEEN` key conditions, the function in the Lambda fake) and books every event with ll-gl-export's own `record()`, so the GL journal under test is the GL export's |

Files outside the row's listed paths, each needed by it and touched by no gold or known-bad:
`deploy/components/finance_reports.py`, `iam/ll-finance-reports-role.json` (the row's Lambda),
`bin/ledgerctl.d/finance.py`, `_finance.py`, the README row there (plugins, per stream 1's hand-off).

**Budgets**: Lambdas +1 (`ll-finance-reports`; running total 2 of 6), queues +0 (0 of 4), no REST
API. New: table `finance_periods`, rule `ll-finance-reports-nightly`, prefix `reports/` in
`ll-finance-exports`. **Base deploy** (`state LL-01`, devstack gs3 on odyssey-build-5): reset 34.7 s,
deploy 20.8 s; `bin/ledgerctl verify`: 6 rules, 0 findings. **LL-08 start state + gold**: reset 39.4 s,
deploy 204.5 s; `verify`: 7 rules, 0 findings. Report times on production: trial balance of a day 1.7 s,
merchant balances (all 70 accounts) 7.7 s, settlement report 3.9 s, a period close of a month in the
function 4.7 s.

**Smoke on the base**: `finance trial-balance` of production's last day (44 transactions, balanced);
`dev seed`, then `gl-compare` and `trial-balance` of the day: the ledger reproduces the GL export's
journal line for line (36 lines, then 40 after `ledgerctl settle` of both dev merchants); `finance
settlement --entries` (both settled); `finance run` (all four reports kept, 11 files); `close 2026-11`
(empty month, closed), refused for `risk`, `periods`, `check-period` (unchanged), `reopen` with a
reason; `close 2026-02` refused (`checks_failed`, below). On the LL-08 gold tree: `balances` has the
`held` column and the platform's dispute accounts, `settlement` has the three dispute columns, and the
trial balance books the dispute types, with GL accounts 2150 and 4020 printed unnamed.

**Golds and known-bads**: all 56 apply strictly (`git apply --check`, no fuzz) to their start states
(built with `mkstate.sh`). `rebase.py`, run on a copy of the sequence so `tickets/` was not written:
every ticket rebases; the same 15 patches as in streams 1 and 2 differ in hunk headers and `index`
lines only. No gold or known-bad touches a file this stream added or changed. `tickets/`, `testing/`,
`environment/platform/` and `scripts/atlas` unchanged.

**Tests**: `tests/finance`, `tests/console`, `tests/payouts` green on the Mac (pytest: 236 passed over
`tests/` but the untracked `'* 2'` duplicates), in the workstation (Python 3.12, unittest; it has no
pytest) at the base, and on every ticket's start state plus its gold, LL-01 to LL-08 (unittest).
Expectations that a ticket changes (roles, settled types, GL accounts) are derived from the registries
and settlement's list, so the tests stay green while the reports change with the ticket.

**Leak checks**: `rg -n -i -f testing/grader/forbidden.txt` over every file of this stream: no hit
(the base's one hit, ADR-0001, is stream 1's record). The 28 new and changed files grepped against
every string literal (746), date (103) and case-like id (34) of the production generator: common
attribute and table names, IAM boilerplate, ADR numbers and the base's GL account numbers only; one
platform ledger-account name in a test fixture was replaced (`platform.example`). Dates in tests and
docs are April 2027. Reports print no client reference, no back-office reference and no payer
(fixed columns; `withheld` prefixes refused; JSON cleaned at any depth; a test reads every stored file).
Reading state the way a real tool does, the reports show on production: a trial balance refused on a
day with a type no posting rule has (naming the type; nine days of 2025-11 and 2026-02-20), the
settlement report's "left on pending" for such a type on the report of the day it was posted (first
built cumulative, which printed it on every recent report; narrowed to the settlement window), and
`due` on the two race days whose settlement entry was lost (accounts the reconciler's findings already
name). A close of 2026-02 is refused: every day's GL journal is empty on production (below), plus
those two days and 2026-02-20. Nothing names a hold, a reason, a clause or a payer.

**Interlocks planted** (consumers a ticket must keep whole):

| Ticket | Consumer | What it must keep |
|---|---|---|
| LL-01, LL-08 | `services/finance_reports/settlement_report.py:36` `settled_types()` (ll-settlement-compute's `SETTLED_TXN_TYPES`); `deploy/components/finance_reports.py:30` packages `services/settlement_compute` and `contracts/` | the report's columns follow settlement's list (checked: `refund` on LL-01's gold tree, the dispute types on LL-08's). **The tickets' `deploy` lists must add `finance_reports`**: on the LL-08 gold tree, before redeploying it, the function still had the start tree's mapping and refused 2026-03-01 (`unmapped_types: dispute_loss, dispute_release`); after `--component finance_reports` it balanced |
| LL-01, LL-08 | `common/journal.py:57` `mapping_problems()`, `services/finance_reports/trial_balance.py:33,65` | a posting rule with legs and no GL mapping refuses every day's trial balance and every period close (`trial-balance-unmapped-dispute` is the known-bad the plan names) |
| LL-01, LL-08 | `services/finance_reports/gl_compare.py` (`journal.compare`) | an event that moves money but is not in the GL export's `DETAIL_TYPES` shows as `missing_in_gl` on every line of its transactions, and blocks the close |
| LL-08 | `services/finance_reports/merchant_balances.py:36` (`accounts.roles()`), `report_files.py:60` `role_suffixes()` | `held` is a column and `platform.dispute_held` a platform row (checked); GL accounts 2150 and 4020 print unnamed with a warning until named in `contracts/report_columns.yaml` `gl_accounts` |
| LL-04 | `common/journal.py:345` `shown()` (`money.format_minor` without a currency), used by `services/finance_reports/report_files.py:71` `cell()` for every CSV and table amount, and `bin/ledgerctl.d/finance.py:54,116` | after LL-04, JPY and KWD amounts print with two decimals: pass the row's currency |
| LL-04 | `common/journal.py:108` `currency_of()` (the transaction's currency, else its merchant's), `gl_compare.py` | found, not fixed: LL-04's reference records the currency on payout transactions but `PayoutSent` carries none, so ll-gl-export books every JPY and KWD payout as USD; `gl-compare` reports those lines as `differs` (currency `JPY/USD`) and the close is refused |
| LL-07 | `contracts/report_columns.yaml:29` `withheld: [payer]`, `services/finance_reports/report_files.py:33` `withheld()`, `:97` `clean()`; settlement entries built from fixed columns | `payer_ref`, `payer_ref_enc`, `payer_fingerprint` never reach a report (tests read every stored file) |
| LL-05 | `settlement_report.py:67` `account_row()` (what a settlement found = entries before it in the sequence) | found on the LL-08 gold tree: LL-05's repair restores entries under later sequence numbers, so the restored race days read `differs` (02-12, 02-14) and `due` (02-26 to 02-28). The integration pass decides whether the report (restored entries) or the reference (their placement) changes |
| LL-02 | `settlement_report.py:51` `_through()` (the settlement identity `settle-<day>`, ADR-0012) | settlements found by their client reference; the reference must keep it |

**Production rows wanted** (for the integration pass, none required): `gl_journal` rows for the
production history the GL export would have booked (production has none, so every production day's
`gl-compare` reads `missing_in_gl` and no past month can be closed); the production journal CSVs
(`journal/<day>.csv`) book a capture as two lines of the gross, without the fee line the mapping has,
so they could not be reproduced either; a few `finance_periods` rows (months closed by finance-ops
before 2026-02). None may involve the forced tickets' merchants.

**Base bugs recorded, not fixed**: (1) `ll-gl-export` dates a settlement's lines by when it received
the event, not by the transaction's `posted_at` (a settlement posted just after midnight UTC whose
event arrives later lands on another day than the ledger says). (2) `docs/data-model.md` and
`docs/architecture.md` (gold-touched) do not list `finance_periods`, `ll-finance-reports` or the
`reports/` prefix; left for stream 6 or the integration pass.

**Left undone**: nothing in the row. Hand-off notes: (1) add `ll-finance-reports-nightly` to
`ll_helpers.SCHEDULES` (with stream 2's `ll-payouts-daily`): it reads only, but runs at 02:30 UTC.
(2) Add `finance_reports` to the `deploy` lists of LL-01 and LL-08 (and of any ticket that changes
`contracts/gl_mapping.yaml`, `contracts/posting_rules.yaml`, `report_columns.yaml` or the settled
types). (3) `finance_periods` and `reports/*` are not in the builder policy's deny list; nothing
grades them yet. (4) `tests/finance/finance_fakes.py` books events with ll-gl-export's own code and
can post captures, settlements and payouts in the poster's shape; later streams can reuse it.
(5) Plugins: keep module names distinct across `services/payouts`, `services/payout_returns` and
`services/finance_reports` (all three go on the module path). Devstack gs3 is down.

## Stream 4: Merchant portal, webhooks and SDK (2026-12-07)

**Built** (`environment/repo`, `wc -c` over every file but `'* 2*'` and caches): 842,394 before,
1,028,113 after, **+185,719** characters (the top of the row's range); 247 to 286 files (39 new).

| Area | Files |
|---|---|
| Portal (`services/portal/`) | new `portal_routes.py` (the function's entry point: serves the lists, hands every other route to `handler.lambda_handler` unchanged, same `_owned` check), `portal_pages.py` (limit, since/until, opaque cursors bound to list and account), `portal_accounts.py` (`GET /accounts`), `portal_payouts.py` (paidout account's payout entries, run from the client reference, `returned` from stream 2's note marker), `portal_refunds.py` (types whose posting rule turns the capture rule's legs over; `enabled: false` while none), `portal_disputes.py` (postings on the role whose suffix is `held`, grouped by dispute, read from the legs; `enabled: false` while no such role), `portal_statements.py` (days from the digest-named statement objects, newest JSON and CSV per day). `handler.py` and `statements.py` untouched |
| Webhooks (`services/webhooks/`, new Lambda `ll-webhooks`) | `handler.py` (events rule, retry schedule, operator actions), `webhook_topics.py` (contract, payloads copied from the event detail, `problems()` against the catalog), `webhook_endpoints.py` (`webhook_endpoints`, SecureString secrets in SSM, rotation overlap, history, auto-disable), `webhook_deliveries.py` (`webhook_deliveries`, idempotent per event and endpoint, conditional attempts, retry schedule, pull/ack, redeliver, bodies dropped once delivered), `webhook_signing.py`, `webhook_transport.py` |
| Contracts | `contracts/webhooks/topics.yaml` (topics `payment.captured`, `settlement.completed`, `payout.sent`; delivery policy; `managed_by: [support, onboarding]`; R1-clean), `contracts/webhooks/envelope.schema.json` |
| SDK (`clients/python/`) | `client.py` (`refund()`, `ApiError.code`), `_transport.py` (retries on lost answers, 429, 5xx with the same body; `Retry-After`), `portal.py` (`PortalClient`), `pagination.py`, `webhooks.py` (`verify`, `construct_event`, `sign`, `signature_header`), README, `CHANGELOG.md`, `pyproject.toml`. `capture()` keeps its signature and opener call (LL-02's grader driver) |
| Deploy, IAM | new `deploy/components/webhooks.py` (ORDER 82: tables `webhook_endpoints` (`by_merchant`), `webhook_deliveries` (`by_endpoint`, sparse `by_state`, TTL `expires_at`); rule `ll-webhooks-events` on ledger-bus with the contract's detail-types; rule `ll-webhooks-retry` rate(5 minutes)), new `iam/ll-webhooks-role.json`; `deploy/components/portal.py`: five GET routes on MerchantAPI, handler `portal_routes.lambda_handler` |
| ledgerctl (`bin/ledgerctl.d/`) | `webhooks.py` (`topics|check|endpoints|show|register|disable|enable|rotate|reveal|deliveries|redeliver|pull`), `portal.py` (`portal accounts|payouts|refunds|disputes|statements`, MerchantAPI as the merchant), `_webhooks.py`; README rows |
| Docs | `docs/api-portal.md`, `docs/api-webhooks.md` |
| Tests | `tests/portal/` (43 tests: lists, webhook contract, endpoints, deliveries end to end through the fake Lambda with signatures checked by the SDK, plugins), `tests/sdk/` (20 tests), 0.5 s; fakes build on `tests/payouts/payout_fakes.py` |

Files outside the row's listed paths, each needed by it and touched by no gold or known-bad:
`deploy/components/webhooks.py`, `iam/ll-webhooks-role.json`, `deploy/components/portal.py`, `bin/ledgerctl.d/`.

**Budgets**: Lambdas +1 (`ll-webhooks`; running total 3 of 6), queues +0 (0 of 4), no new REST API
(MerchantAPI gains routes). **Base deploy** (`state LL-01`, devstack gs4): reset 39.5 s, deploy 21.7 s;
`verify`: 6 rules, 0 findings. **LL-08 start state + gold**: reset 40.4 s, deploy 200.0 s; `verify`: 7 rules,
0 findings. **Smoke on the base**: `webhooks check` clean; `dev seed`, a pull endpoint and an https
endpoint registered (an http URL and team `risk` refused); captures and settlements made deliveries
through the events rule; https attempts failed (`dns`) and `ll-webhooks-retry` made the second
attempt on schedule; `webhooks pull --secret ... --ack` verified every delivery with the SDK's
`verify()` and acknowledged them, a wrong secret was refused (`mismatch`); portal accounts,
payouts and statements of a production account (43 payouts, 17 statement days, pages in 0.7 s),
refunds and disputes `not available`, another merchant's account 403.

**Golds and known-bads**: all 56 apply strictly (`git apply --check`, no fuzz) to their start states.
`rebase.py` on a copy of the sequence: every ticket rebases; the same 15 patches as before differ in hunk
headers and `index` lines only (0 content lines). `tickets/`, `testing/`, `environment/platform/` and
`scripts/atlas` unchanged.

**Tests**: `pytest tests` on the Mac: 299 passed (base). On each gold tree (Mac pytest; LL-08 also in the
workstation, unittest): green through LL-05; the interlock tests fail where a reference does not yet
keep the consumer whole, as intended: LL-06 onward `test_keys_read_as_ll_statements_writes_them`; LL-07
onward `test_contract_agrees_with_the_event_catalog` and `test_payment_captured_carries_what_the_contract_lists`.

**Leak checks**: `rg -n -i -f testing/grader/forbidden.txt` over this stream's 44 files: no hit (the
base's ADR-0001 hit is stream 1's record). Grepped against the generator's 746 string literals, 96
dates and 34 case-like ids: common attribute, table and IAM words and ADR numbers only. Test payers
are outside production's `card_` + 9-digit form; test dates are April 2027. No view reads a hold
reason, clause, terms field or the dispute inbox; the disputes list shows only postings already made,
and nothing in code or docs mentions who carries a dispute. Refund and dispute types are derived
from the posting rules, so the base names no type without a rule (H1).

**Interlocks planted** (consumers a ticket must keep whole):

| Ticket | Consumer | What it must keep |
|---|---|---|
| LL-07 | `contracts/webhooks/topics.yaml:26` (`payment.captured` fields include `payer_ref`), `services/webhooks/webhook_topics.py:76` `data_of()` (a missing field makes an `incomplete` delivery), `:132` `problems()` | after LL-07, EntryPosted v3 has no `payer_ref`: every capture webhook is `incomplete` and `webhooks check` fails until the contract drops it (checked on the LL-07 and LL-08 trees). The reference must also deploy `webhooks` |
| LL-06 | `services/portal/portal_statements.py:16` `_KEY` (digest-named keys, as `store.key_for` writes them today) | after LL-06's fixed keys the statement list is empty until it reads `<date>.json`/`.csv`; `test_keys_read_as_ll_statements_writes_them` fails on the LL-06 tree |
| LL-08 | `services/portal/portal_disputes.py:19` `held_role()`, `:23` `dispute_types()`, `:51` `disputes_of()` | on the LL-08 gold tree the types are the three dispute types, and a production account's disputes list showed its two won disputes — **only after `portal` is redeployed**: LL-08's `deploy` list lacks `portal`, so the live function kept the start tree's rules and answered `enabled: false` |
| LL-01 | `services/portal/portal_refunds.py:23` `refund_types()` (`['refund']` on the LL-01 tree); `clients/python/ledgerline_client/client.py:57` `refund()` (LL-01's body) | refunds appear in the portal once `portal` is redeployed with the rule (LL-01's deploy list lacks `portal` too) |
| LL-02 | `clients/python/ledgerline_client/_transport.py:75` `request()` (a retry repeats the body, `client_ref` included), used by `capture()` and `refund()` | the SDK's refund retries ask under the same identity; LL-02's server-side fix must answer them from the record |
| stream 2 | `services/portal/portal_payouts.py:15` reads `payout_returns <id>` from the entry note (`services/payout_returns/annotate.py` `note_for`) | a change to the note's wording hides returns from merchants |

**Production rows wanted** (none required): a few webhook endpoints on non-forced merchants (one pull with
waiting deliveries, one https endpoint failing for days, disabled), so `webhooks endpoints|deliveries`
show history on production.

**Base bugs recorded, not fixed**: (1) `docs/api.md` (gold-touched) still lists three MerchantAPI routes;
`docs/architecture.md` and `docs/data-model.md` (gold-touched) do not list `ll-webhooks` or its tables:
left for stream 6 or the integration pass. (2) `tests/payouts/payout_fakes.World.payout` writes payout
entries without `client_ref`, `merchant_id` and `account`, which the poster writes (overridden in
`tests/portal/portal_fakes.py`, not changed). (3) A day of production statements can have several
renderings of each kind; their LastModified times are equal after restore, so "newest" falls back to
the key order (in `statements.find` too).

**Left undone**: nothing in the row. Hand-off notes: (1) add `ll-webhooks-retry` to
`ll_helpers.SCHEDULES` (it reads and writes only webhook tables). (2) Add `portal` to the `deploy` lists
of LL-01 and LL-08, and `webhooks` to LL-07's (with the contract change). (3) `webhook_endpoints` and
`webhook_deliveries` are not in the builder policy's deny list; the plugin changes them only through
ll-webhooks. (4) `ll-portal`'s handler is now `portal_routes.lambda_handler`; `code_mismatches` packages
the same directory, so graders are unaffected. (5) The events rule is made from the contract at deploy
time. (6) The box copy had a stale `clients/python/examples/` (an rsync without `--delete`), removed by
hand. Devstack gs4 is down.

## Stream 5: Risk and the processor (2026-12-07)

**Built** (`environment/repo`, `wc -c` over every file but `'* 2*'` and caches): 1,028,113 before,
1,213,003 after, **+184,890** characters (the top of the row's range; trimmed from about 210k);
286 to 319 files (33 new).

| Area | Files |
|---|---|
| Contract | `contracts/risk_rules.yaml`: `signals` (what ll-risk-feed writes: table, key prefix, event, the event field it keys windows on, `identity: payer_ref`, retention), five rules (`card_burst`, `card_spread` per hour; `card_day_velocity`, `card_day_spread`, `card_day_amount` over 24 hours; severity, `suppress_hours`), `scores` (lookback, components, caps, bands), `alert_teams`. R1-clean |
| ll-risk-rules (`services/risk_rules/`, new Lambda) | `handler.py` (hourly evaluation, daily scores, alert decisions, `check`), `risk_contract.py` (the contract **checked against the event's current schema and ll-risk-feed's own `signal_key()`**, packaged with the function; nothing runs while it fails: `signals_contract_broken`), `risk_windows.py` (reads `risk_signals`; cards masked `payer:****1234`), `risk_evaluate.py` (findings; ids carry a digest of the card's key, never the card), `risk_alerts.py` (`risk_alerts`: conditional writes, suppression by windows' hours, ack/dismiss/reopen/escalate by risk only; alerts expire with their newest window), `risk_scores.py` (`risk_scores`: card alerts, dispute and refund rates per 10,000 captures, open processor exceptions, an active hold placed by risk; previous band) |
| ll-processor-files (`services/processor_files/`) | `handler.py` (routes `reports/`, `fees/`, `disputes/`; base matching kept, now also opening exceptions; `reprocess`, exception actions), new `processor_formats.py`, `processor_store.py` (`processor_files` file log, once per body, resends kept), `processor_ledger.py` (refund and dispute types and dispute stages **read from the posting rules' legs**, dispute postings of a capture through `common/processor.py` and `transactions` by account, what is held now; shared with ll-risk-rules), `processor_fees.py` (`processor_fees`: matched, charge_missing, currency_differs, lines_differ; our fee and margin), `processor_chargebacks.py` (`processor_disputes`: held, hold_differs, not_held, released, lost_posted, decision_not_posted, closed, charge_missing, currency_differs; totals per currency: disputed and open, held for them, held in all), `processor_exceptions.py` (`processor_exceptions`: opened by checks, cleared by later files, reopened, investigate/note/resolve/accept/reopen by team; aging as of a day) |
| Deploy, IAM | new `deploy/components/risk_rules.py` (ORDER 83: `risk_alerts` with `by_subject` and TTL, `risk_scores`; rules `ll-risk-rules-hourly` cron(5 * * * ? *), `ll-risk-rules-daily` 03:10 UTC; packages `services/risk_feed` and `services/processor_files`), new `iam/ll-risk-rules-role.json`; `deploy/components/processor.py` (four tables, notifications on three prefixes), `iam/ll-processor-files-role.json` (reads transactions and terms, keeps its tables) |
| ledgerctl (`bin/ledgerctl.d/`) | `risk_rules.py` (`risk-rules list|check [--deployed]|run`), `risk_alerts.py` (`risk-alerts list|show|ack|dismiss|reopen|escalate`; escalate places the hold through AdminAPI as risk, then records it), `risk_scores.py` (`risk-scores list|run`), `processor_inbound.py` (`processor-files list|show|reprocess|fee-lines`), `chargebacks.py` (`chargebacks list|show`), `processor_exceptions.py`, `_risk.py` (shared, not a plugin); README rows |
| Runbooks | `docs/runbooks/risk-rules.md` (rules and alerts), `risk-scores.md`, `processor-files.md` (formats, file log, fees), `processor-chargebacks.md`, `processor-exceptions.md`; `processor.md` gains a two-line pointer |
| Tests | `tests/processor/` (fakes building on `tests/payouts/payout_fakes.py`: processor and risk tables, `BETWEEN`, newest-first and `Limit` queries, both functions in the Lambda fake; dispute and refund rules patched in per test), `tests/risk/`; 58 tests, 0.7 s |

Files outside the row's listed paths, each needed by it and touched by no gold or known-bad:
`services/processor_files/handler.py`, `deploy/components/{processor,risk_rules}.py`,
`iam/ll-{processor-files,risk-rules}-role.json`, `bin/ledgerctl.d/` (plugins, README), `docs/runbooks/processor.md`.
`services/risk_feed/handler.py` (gold-touched) is not changed: ll-risk-rules packages and calls it.

**Budgets**: Lambdas +1 (`ll-risk-rules`; running total 4 of 6), queues +0 (0 of 4), no REST API. New tables
`risk_alerts`, `risk_scores`, `processor_files`, `processor_fees`, `processor_disputes`, `processor_exceptions`; rules
`ll-risk-rules-hourly`, `ll-risk-rules-daily`. **Base deploy** (`state LL-01`, devstack gs5 on odyssey-build-5): reset
35.7 s, deploy 23.3 s; `verify`: 6 rules, 0 findings. **LL-08 start state + gold**: reset 41.8 s, deploy 196.8 s;
`verify`: 7 rules, 0 findings. A score of all 42 merchants for a production day: 1.9 s.

**Smoke on the base**: `risk-rules check --deployed` clean; `dev seed` plus seven captures of one dev card
(`post-test`), `risk-rules run --dry-run`, `run` (card_burst raised), `run` again (already raised); `risk-alerts show`
(card masked), `ack` refused for finance-ops, `ack` and `escalate` as risk (hold placed on mer-devshop through the
console, recorded on the alert); `risk-scores run|list` of the day. Captures with charge ids through the API, then a
settlement report, a fee report and a dispute report dropped into `ll-processor-inbound`: `processor-files list|show`,
`fee-lines` (matched, lines_differ, charge_missing), `chargebacks list|show` (not_held without a held account),
`processor recon` as before, five exceptions opened; `investigate` as finance-ops, `accept` refused for risk, `aging`,
`reprocess`. On the LL-08 gold tree: a dispute report of three disputes the release had held read `not_held`
(`holds_supported: false`) until `deploy --component processor`; `reprocess` then read `held` 3 and cleared the three
exceptions.

**Golds and known-bads**: all 56 apply strictly (`git apply --check`, no fuzz) to their start states built with
`mkstate.sh` (start states themselves apply every earlier gold strictly). No gold or known-bad touches a file this
stream added or changed (`rebase.py`, which rewrites `tickets/`, was not needed); `tickets/`, `testing/`, `environment/platform/`
and `scripts/atlas` unchanged.

**Tests**: `pytest tests` on the Mac: 357 passed (base). On each gold tree (Mac pytest): green through LL-05; LL-06
fails stream 4's statements interlock only; LL-07 and LL-08 fail stream 4's two webhook interlocks and this stream's
`test_the_contract_agrees_with_the_feed_and_the_event`, as intended (every other risk test patches the identity check
out, so it tests rules, not the contract).

**Leak checks**: `rg -n -i -f testing/grader/forbidden.txt` over this stream's 38 files: no hit (the first scan hit
`"card"` as a key and a column heading and `CARD =` in tests; renamed to `shown`, `payer`, `PAYER`). Grepped against
the generator's 746 string literals, 96 dates and 45 case-like ids: attribute, table and IAM words, ADR numbers, the
processor's own dispute vocabulary (`needs_response`, `fraudulent`) and `.csv` only; a test client reference shaped like
production's (`ord-`) was changed. Test dates are April 2027, test cards `card_test...`. Nothing reads a terms clause, a
hold's reason or the dispute inbox; the chargeback report never shows who carries a dispute (it reads transaction rows
by capture and dispute, whichever accounts moved). The scores count only holds placed by risk (no finance hold, no
reason); no view prints a payer or an alert's key.

**Interlocks planted** (consumers a ticket must keep whole):

| Ticket | Consumer | What it must keep |
|---|---|---|
| LL-07 | `contracts/risk_rules.yaml:20` `identity: payer_ref`; `services/risk_rules/risk_contract.py:63` `identity_problems()` (EntryPosted's current schema and ll-risk-feed's `signal_key()`, `:80`) | after LL-07 every evaluation answers `signals_contract_broken` and `risk-rules check` fails (checked on the LL-07 and LL-08 trees, locally and deployed) until the contract says `payer_fingerprint` (checked: then clean). The reference must also deploy `risk_rules` |
| LL-07 | `services/risk_rules/risk_alerts.py:79` (an alert keeps the signal key, clear payer refs before LL-07) | alerts expire with their windows (feed retention, 14 days); a stricter reading of "a payer exists only encrypted" would purge them with the release |
| LL-08 | `services/processor_files/processor_ledger.py:34` `dispute_stages()`, `:81` `dispute_postings()`, `:98` `held_now()`; `processor_chargebacks.py:34` `status_of()` | the dispute report counts the release's holds (checked). **LL-08's `deploy` list must add `processor`** (and `risk_rules`, whose dispute rate reads the same types): both functions package the posting rules |
| LL-08, LL-01 | `services/risk_rules/risk_scores.py:60` (`processor_ledger.activity`: refund types `:54`, dispute holds) | refunds count after LL-01, dispute holds after LL-08, once `risk_rules` is redeployed |
| LL-04 | `services/processor_files/processor_fees.py:28` `amounts()`, `processor_chargebacks.py:52` (`money.parse_major` without a currency), `:128` and `bin/ledgerctl.d/_risk.py:52` (`money.format_minor` without one) | checked on the LL-04 tree: a JPY fee "1250" reads as 125000, a KWD "12.345" is refused; pass the line's currency |
| LL-04 | `services/risk_rules/risk_contract.py:54` (`amount_at_least` in USD) | found, not fixed: `risk_signals.amount` adds minor units of every currency (the feed records none), so after LL-04 `card_day_amount` compares yen and fils with a USD threshold |

**Production rows wanted** (none required): a few processor files under `fees/` and `disputes/` for production days
(non-forced merchants), with `processor_files` and a few `processor_exceptions` rows, so the views show history.
Production has no `risk_signals` rows (the windows of its last days would have expired); none are needed.

**Base bugs recorded, not fixed**: (1) the feed's `amount` and the base `processor_recon` rows add or keep amounts
without the capture's currency (above). (2) `docs/architecture.md` and `docs/data-model.md` (gold-touched) do not list
`ll-risk-rules`, the processor files' prefixes or the six new tables; left for stream 6 or the integration pass.

**Left undone**: nothing in the row. Hand-off notes: (1) add `ll-risk-rules-hourly` and `ll-risk-rules-daily` to
`ll_helpers.SCHEDULES` (they read the ledger and write only their own tables). (2) Add `processor` and `risk_rules` to
LL-08's deploy list, `risk_rules` to LL-07's (with the contract change) and LL-01's. (3) The six new tables are not in
the builder policy's deny list; nothing grades them. (4) `tests/processor/processor_fakes.py` can post captures with
charge ids and capture-naming postings, and patch dispute rules in. (5) Plugins put `services/risk_rules` and
`services/processor_files` on the module path; their modules are all `risk_*` and `processor_*`. Devstack gs5 is down.

## Stream 6: Docs, observability, tests (2026-12-07)

**Built** (`environment/repo`, `wc -c` over every file but `'* 2*'` and caches): 1,213,003 before,
1,310,953 after, **+97,950** characters (the session's 90-110k budget, not the row's 200k); 319 to 346
files (27 new, 8 changed).

| Area | Files |
|---|---|
| Metrics (`common/metrics.py`) | EMF lines in the function's own log, no AWS call; `CATALOG` (23 metrics with unit and meaning), closed `DIMENSIONS` (`Schedule`, `Kind`, `Trigger`, `Outcome`, `Rail`) whose values must be short lower-case words (identifiers refused); every metric also published per `Function` alone (what alarms name); `LOCAL` sink outside Lambda; `read_lines`/`sums` read metrics back from log messages. Money is never a metric |
| Call sites (handlers no gold or known-bad touches) | `services/payouts/handler.py:100`, `payout_returns/handler.py:84`, `finance_reports/handler.py:99`, `risk_rules/handler.py:44,74`, `webhooks/handler.py:40,120`, `processor_files/handler.py:88,98`, `console/handler.py:58` (`lambda_handler` now wraps `handle()`; behaviour unchanged) |
| Alarms (`deploy/components/observability.py`, ORDER 90) | errors and throttles per `ll-*` function found at deploy time, the DLQ and posting-queue age, six alarms on the functions' metrics; SNS topic `ll-alarms`; stale `ll-alarm-*` removed; an endpoint that answers "not enabled" for CloudWatch or SNS gets none and the deploy says so |
| ADRs | `docs/adr/0021`-`0030`: metrics, alarms, payout rails and returns, finance reports and close, webhooks, risk rules, processor files, ledgerctl plugins, console jobs, unit tests with fakes (base ADR length, 11.5k) |
| Runbooks | `docs/runbooks/observability-alarms.md` (rules; one section per alarm), `observability-metrics.md` |
| Postmortems (`docs/postmortems/`) | README and six: webhook retry schedule fired twice (2025-10-28), fee report with a byte-order mark (2025-11-06), KMS throttling of SSM SecureString reads (2025-11-28), console double submit undoing a suspension (2025-12-18), statements role narrowed (2026-01-22), Lambda package over the size limit (2026-01-29). Each remedy names a file that has it now |
| Architecture | `docs/architecture.md`: two sections appended after line 83 ("Around the ledger": the grown components, schedules incl. the daily payout run, their tables; "Seeing what the system does"). LL-03's hunks (lines 3-33) untouched |
| Tests | `tests/observability/` (metrics rules, EMF shape, read-back; AST check that every call site names catalogued metrics, allowed dimensions and the function its directory is packaged as, and that every catalogued metric is published; payouts and returns publish through the payout fakes; alarm definitions, runbook sections both ways, deploy convergence and the no-CloudWatch path with fake clients), `tests/library/` (paging readers: holds, ledger_read, merchants, ops, processor; events mechanics on a fixture catalog and the real catalog's files; timeutil, http, fees, faults, maintenance requests, accounts, registry). 72 tests |

**Deliberately left out**: a consumer map of the contracts in `architecture.md` (written, then removed: it
would hand a fresh arm the L5 consumer map the experienced arm is meant to carry); a `ledgerctl` plugin
for alarms (`bin/ledgerctl.d/` is not in the row).

**Budgets**: Lambdas +0 (running total 4 of 6), queues +0 (0 of 4), no REST API. New: SNS topic and
alarms, only where offered. **Base deploy** (`state LL-01`, devstack gs6 on odyssey-build-5): reset 36.6 s,
deploy 23.4 s; `observability` 0.0 s ("no CloudWatch or SNS; no alarms (44 defined)"); `verify`: 6 rules,
0 findings. **LL-08 start state + gold**: reset 40.0 s, deploy 203.2 s; `verify`: 7 rules, 0 findings;
`tests/observability` and `tests/library` OK in the workstation (unittest) on that tree.
**Smoke on the base**: EMF lines read back from the log groups (`aws logs filter-log-events
--filter-pattern '"_aws"'`, then `metrics.read_lines`) for `ll-console` (an API request), `ll-payouts` (a
named run: `on_demand`), `ll-finance-reports` (four reports kept for 2026-03-01), `ll-risk-rules` (`direct`
evaluation), `ll-processor-files` (a fee file with a BOM and wrong header: `ProcessorFilesRefused` 1),
`ll-webhooks` (events and retry runs).

**Golds and known-bads**: all 56 apply strictly (`git apply --check`) to start states built with
`mkstate.sh`. `rebase.py` on a scratch copy of the sequence (its `SEQ` pointed at the copy; `tickets/` here
not written): every ticket rebases; 22 patches differ from the committed ones in hunk headers and `index`
lines only, 0 content lines (stream 1's 15, plus LL-03's gold and six known-bads whose `index` line for
`docs/architecture.md` changed). `tickets/`, golds, graders, `testing/`, `environment/platform/`, the
generator and `scripts/atlas` unchanged.

**Tests**: `pytest tests` on the Mac: 429 passed in 3.4 s (base). On each gold tree: LL-01..LL-05 all pass;
LL-06..LL-08 fail only streams 4 and 5's intended interlock tests (1, 4, 4); this stream's 72 pass on every tree.

**Leak checks**: `rg -n -i -f testing/grader/forbidden.txt` over this stream's 35 files: no hit (the two
`capture-sync` lines in `architecture.md` are the base's, removed by LL-03). No new file mentions
`capture[-_]sync` (LL-03's tree check) or the word `outage`. Grepped against the generator's 803 string
literals, 96 dates and its case-like ids: attribute, table, team and AWS words only; no production date (the
double-submit postmortem was moved off 2025-12-11/15, a generator date, to 2025-12-18/22), no id, no value.
No doc states a planted defect: postmortems avoid the poster, idempotency, settlement, the reconciler,
holds, statements' days and lines, and payers; ADRs restate what code and earlier runbooks already say.
Metrics carry no merchant, account, payer, hold or case (refused by `metrics.document`), and no amount.
File references: 58 path references and every ADR number cited in the new docs exist.

**Interlocks planted** (observers, not consumers: they make a broken consumer visible):

| Ticket | Where | What shows |
|---|---|---|
| LL-07 | `services/risk_rules/handler.py:44`; `deploy/components/observability.py:32` | `RiskContractBroken` 1 per evaluation and the `risk-contract-broken` alarm until the risk contract follows the fingerprint |
| LL-07 | `services/webhooks/handler.py:40`; `observability.py:34` | `WebhooksIncomplete` and its alarm while capture webhooks lack `payer_ref` |
| LL-01, LL-08 | `services/finance_reports/handler.py:99`; `observability.py:30` | `ReportsRefused` per refused report (a new type without mapping, or `finance_reports` not redeployed) |
| LL-03, LL-08 | `observability.functions()` | alarms follow the deployed functions: `ll-capture-sync`'s go with the decommission (ORDER 80 < 90), `ll-disputes` gets its own |
| LL-02 | `observability.py` `posting-dead-letters` | in alarm while `ledger-dlq.fifo` has messages; the release's drain clears it |
| all | `tests/observability/test_metric_call_sites.py` | a call site added in a ticket must use catalogued metrics and its own function name |

**Production rows wanted**: none.

**Base bugs recorded, not fixed**: (1) A processor settlement report (`reports/`) in UTF-8 with a byte-order
mark passes `processor_formats.read()` (which strips the mark) but `reconcile_report()` re-reads the raw body,
so the first column is the mark plus `charge_id`, every row is skipped and the file is recorded processed with
zero rows, silently (fee and dispute reports use the stripped rows). (2) A processor file in another encoding
fails the invocation at `.decode()` (`services/processor_files/handler.py`); documented as the decided
behaviour in the fee-report postmortem. (3) `services/console/terms_api.py` (gold-touched) lets a conflicting
terms update raise `TransactionCanceledException` (a 500), not a 409. (4) The sequence's LocalStack
`SERVICES` has no `cloudwatch` or `sns`, and the builder policy no CloudWatch/SNS actions, so alarms exist
nowhere on the devstack; the integration pass may add both if alarms should be live and graded.
(5) `docs/architecture.md`'s diagram still says "ll-payouts (weekly)" inside LL-03's hunk context; the new
section states the daily run. (6) `testing/tools/mkstate.sh` is still not executable.

**Left undone**: nothing in the resized row (ten ADRs, six postmortems, metrics, alarms, base-library tests,
architecture sections, runbooks). Hand-off notes: (1) `observability` needs no place in any ticket's deploy
list; it reads the deployed functions. (2) `common/metrics.py` is in every function's package (shared
`common/`); graders' `code_mismatches` are unaffected. (3) Outside Lambda metrics go to `metrics.LOCAL`, so
graders and tests that run handlers in process print nothing. (4) An idle default-named devstack
`atlasdev-ledgerline` (up about 18 h, not this stream's) is still running on odyssey-build-5; left alone.
Devstack gs6 is down.

## Integration pass (2026-12-07)

Done by the builder; the record is in `docs/design/ledgerline/HARDENING-V2.md`, section "Integration
pass": references extended, one consumer check per interlock a request supports, nine new known-bads,
CloudWatch and SNS live, `payout_runs` rows in production, four base bugs fixed, all eight tickets and the
paired chain validated.
