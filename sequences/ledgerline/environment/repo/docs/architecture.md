# Architecture

```
merchant ── POST /captures ──▶ LedgerAPI ──▶ ll-intake ──▶ ledger.fifo ──▶ ll-poster ──▶ ledger_entries
                                                              │  ▲            │           balances
back office ── POST /capture-sync ──▶ ll-capture-sync ────────┼──┼────────────┼─────────▶ transactions
                                                              ▼  │            │           idempotency
                                                   ledger-dlq.fifo│           └──▶ ledger-bus ──▶ ll-gl-export ──▶ s3://ll-finance-exports
                                                                  │                    │      └─▶ ll-risk-feed ──▶ risk_signals
SettlementMachine (nightly) ── ll-settlement-compute ─▶ ll-settlement-post ─▶ ledger │      └─▶ (other teams' rules)
ll-payouts (weekly) ── payout requests ───────────────────────────┘ ──▶ s3://ll-payout-files
ll-statements (every minute) ── reads ledger_entries ──▶ s3://ll-statements ◀── ll-portal (MerchantAPI)
ll-reconciler (every five minutes) ── balances vs entries ──▶ recon_findings
ll-console (AdminAPI) ── merchants, merchant_terms, payout_holds, console_audit
ll-processor-files ◀── s3://ll-processor-inbound/reports/  ──▶ processor_recon
```

## Components

Each row is a module in `deploy/components/` and is deployed with
`python3 deploy/deploy.py --component <name>`.

| Component | Resources | Role |
|---|---|---|
| `config` | KMS key `alias/ledgerline-data`, SSM parameters under `/ledgerline/` | Settings an operator can change without a deploy |
| `ledger_store` | DynamoDB tables (`data-model.md`) | The source of truth and the operators' tables |
| `events` | EventBridge bus `ledger-bus` | Where the ledger announces what it posted |
| `posting` | SQS FIFO `ledger.fifo` and `ledger-dlq.fifo`, Lambda `ll-poster` | Turns a posting request into balanced entries |
| `legacy_capture` | Lambda `ll-capture-sync` | The back office's synchronous capture path |
| `payments_api` | REST API `LedgerAPI`, Lambda `ll-intake` | Validates requests and enqueues posting requests (`api.md`) |
| `console` | REST API `AdminAPI`, Lambda `ll-console` | The operator console: merchants, terms, holds (`runbooks/console.md`) |
| `portal` | REST API `MerchantAPI`, Lambda `ll-portal` | The merchant dashboard's API (ADR-0015) |
| `statements` | Lambda `ll-statements`, bucket `ll-statements`, a one-minute schedule | Daily statement per merchant account, JSON and CSV |
| `reconciler` | Lambda `ll-reconciler`, a five-minute schedule | Checks balances against entries |
| `settlement` | Step Functions `SettlementMachine`, Lambdas `ll-settlement-compute`, `-post`, `-start`, a nightly schedule | Moves each merchant's net from pending to payable (ADR-0012) |
| `payouts` | Lambda `ll-payouts`, bucket `ll-payout-files`, a weekly schedule | Pays payable balances, respecting payout holds (ADR-0011) |
| `gl_export` | Lambda `ll-gl-export`, bucket `ll-finance-exports`, a rule on `ledger-bus`, a nightly schedule | Finance's journal (ADR-0014) |
| `risk_feed` | Lambda `ll-risk-feed`, a rule on `ledger-bus` | Card velocity for risk (ADR-0016) |
| `processor` | Lambda `ll-processor-files`, bucket `ll-processor-inbound` | Matches the processor's reports to captures (ADR-0017) |
| `decommission` | (removes resources) | Takes retired resources out of the account |
| `api_release` | the `prod` stages of the three APIs | Publishes the API definitions (ADR-0007) |
| `ops` | (data) | Applies the release steps in `deploy/ops/` (ADR-0013) |

## The posting path

1. `ll-intake` validates the request, gives the transaction a reference and puts a *posting
   request* on `ledger.fifo`. The message group is the merchant account, so the requests of one
   account are posted one at a time and in order. The API answers 202; nothing is in the ledger yet.
2. `ll-poster` takes the request off the queue, looks up the posting rule of its transaction
   type (`contracts/posting_rules.yaml`) and the merchant's terms, and writes the entries, the
   balances and the transaction's row through `common/ledger_write.py`. Within a batch it works
   on the message groups side by side, each group strictly in order.
3. It then publishes an event to `ledger-bus` (`common/events.py`).
4. A request `ll-poster` fails on three times moves to `ledger-dlq.fifo`
   (`runbooks/posting-queue.md`).

The format of a posting request is `contracts/posting_request.schema.json`. It is the contract
between everything that asks for a posting (the API, payouts, the maintenance path, the replay
tool) and the poster.

## Accounts

A merchant (`mer-example`) has one or more *merchant accounts* (`example-main`,
`example-eu`), listed in its record in `merchants`. In the ledger a merchant account is a family
of *ledger accounts*, one per role a posting rule can name: `example-main.pending`, `.payable`,
`.fees`, `.clearing`, `.paidout` (`common/accounts.py`). Money moves from pending (captured, not
yet settled) to payable (settled) to paidout (paid). The platform's own ledger accounts are
named `platform.<name>`.

## Who changes what

| Data | Changed by | How |
|---|---|---|
| ledger tables | `ll-poster`, `ll-settlement-post` | postings; the maintenance path for changes that move no money (ADR-0018) |
| merchants, terms, holds | finance, risk, sales, legal, onboarding | the console (`ll-console`), audited |
| environment data that a release must change | the release | release steps (ADR-0013) |
| SSM settings | operators | `aws ssm put-parameter`; the code reads them at run time |

## Where the rules are

The decisions in `adr/` are enforced, as far as a program can, by `bin/ledgerctl verify`
(`gate/README.md`). It reads the repository only and needs no AWS access, so it runs anywhere. A
change that does not pass it does not ship.

## Around the ledger

These functions read the ledger and the operators' tables; none of them writes the ledger tables.
What must change there goes through the poster (a posting or a maintenance posting, ADR-0018).

| Component | Function and schedule | Its own tables and objects | Decision |
|---|---|---|---|
| `payouts` | `ll-payouts`: `ll-payouts-weekly` (Monday 06:00 UTC), `ll-payouts-daily` (Tuesday to Friday) | `payout_runs`; `s3://ll-payout-files/runs/` | ADR-0011, ADR-0023 |
| `payout_returns` | `ll-payout-returns`: files arriving in `ll-bank-inbound` | `payout_returns`, `payout_recon` | ADR-0023 |
| `finance_reports` | `ll-finance-reports`: `ll-finance-reports-nightly` (02:30 UTC) | `finance_periods`; `s3://ll-finance-exports/reports/`, `close/` | ADR-0024 |
| `webhooks` | `ll-webhooks`: `ll-webhooks-events` on `ledger-bus`, `ll-webhooks-retry` (every five minutes) | `webhook_endpoints`, `webhook_deliveries`; secrets in SSM | ADR-0025 |
| `risk_rules` | `ll-risk-rules`: `ll-risk-rules-hourly`, `ll-risk-rules-daily` (03:10 UTC) | `risk_alerts`, `risk_scores` | ADR-0026 |
| `processor` | `ll-processor-files`: `reports/`, `fees/`, `disputes/` in `ll-processor-inbound` | `processor_recon`, `processor_files`, `processor_fees`, `processor_disputes`, `processor_exceptions` | ADR-0017, ADR-0027 |
| `observability` | (alarms; no function) | alarms `ll-alarm-...`, SNS topic `ll-alarms` | ADR-0022 |

Payout runs happen weekly and, for merchants whose terms say so, daily; the diagram above shows the
weekly run only.

## Seeing what the system does

- Functions log what they did, one line per run or request, and publish metrics in those logs
  (`common/metrics.py`, ADR-0021; `runbooks/observability-metrics.md`).
- Alarms watch the posting queues, every function's errors and throttles, and the metrics that mean
  someone must act (`runbooks/observability-alarms.md`).
- Every run that matters keeps its own record: `payout_runs`, `finance_periods`, `processor_files`,
  `ops_applied`, `console_audit`. A question about what happened is answered there and in the
  ledger, not from metrics.
- Incidents and what we changed after them: `postmortems/`.
