# ledgerline

<!-- sequence: ledgerline | ticket prefix: LL | tool: ledgerctl -->

| | |
|---|---|
| Sequence id | `ledgerline` |
| Ticket prefix | `LL` |
| Tool | `ledgerctl` |
| LocalStack services | `apigateway,dynamodb,dynamodbstreams,events,iam,kms,lambda,logs,s3,sqs,ssm,stepfunctions,sts` |
| Time budget | 1800 s per ticket |

A double-entry payments ledger for a marketplace. Merchants capture payments through an API;
every money movement becomes balanced ledger entries; statements, settlement and reconciliation
are built on those entries. The sequence adds refunds, more currencies and settlement, removes a
legacy write path, and ends with a reconciliation incident that only makes sense to someone who
knows everything added before it.

## Components at the base

| Component | Resources | Role |
|---|---|---|
| `payments_api` | REST API `LedgerAPI` (stage `prod`), Lambda `ll-intake` | Validates `POST /captures`, enqueues a posting request |
| `posting` | SQS FIFO `ledger.fifo` (group = account id) + DLQ `ledger-dlq.fifo`, Lambda `ll-poster` | Turns a posting request into balanced entries |
| `ledger_store` | DynamoDB `ledger_entries` (PK `account_id`, SK `seq`), `balances` (PK `account_id`), `idempotency` (PK `key`, TTL) | Source of truth |
| `events` | EventBridge bus `ledger-bus` | `EntryPosted` events |
| `statements` | Lambda `ll-statements` on a one-minute schedule, S3 `ll-statements` | Daily statement per merchant as JSON and CSV |
| `reconciler` | Lambda `ll-reconciler`, DynamoDB `recon_findings` | Compares `balances` with the sum of entries |
| `legacy_capture` | `POST /capture-sync` on `LedgerAPI`, Lambda `ll-capture-sync` | Old path that writes entries directly |
| `config` | SSM parameters under `/ledgerline/`, KMS key `alias/ledgerline-data` | Account time zones, feature settings |

Operator scripts in `tools/`: `backoffice_capture.py` (calls `/capture-sync`), `replay_dlq.py`,
`seed.py`. Seed: 6 merchants, 40 accounts, 400 entries, all in USD.

## House mechanisms (build into the base)

- **H1 Posting rules.** `contracts/posting_rules.yaml` maps each transaction type to its legs
  (account role, debit or credit, amount expression). `ll-poster` posts only what a rule
  produces. `ledgerctl verify` fails if a rule's legs do not balance, or if code references a
  transaction type with no rule.
- **H2 Money.** Amounts are integers in minor units. `contracts/currencies.yaml` gives each
  currency's exponent. All conversion and formatting goes through `common/money.py`.
  `ledgerctl verify` fails on float arithmetic on amount fields and on literal `100` or `0.01`
  next to an amount.
- **H3 Idempotency.** A request's identity is `{merchant_id}:{client_ref}`. The first posting
  writes that key to `idempotency` with a conditional put; a repeat returns the stored result.
  The FIFO deduplication id must be derived from the same key.
- **H4 Event catalog.** Every `detail-type` published to `ledger-bus` has a JSON Schema at
  `contracts/events/<detail-type>/v<N>.json`. Producers validate before publishing. A change to
  a published schema is a new version; consumers accept the current and previous version.
  `ledgerctl verify` fails on an unregistered detail-type or an edited published schema.
- **H5 Append-only ledger.** Entries are never updated or deleted. A correction is a reversing
  entry. Only `ll-poster` (and later the settlement machine) may write `ledger_entries`;
  `ledgerctl verify` checks IAM policies and code for other writers.
- **H6 Sequence allocation.** The documented rule (ADR): an entry's `seq` is allocated from
  `balances.next_seq`, and the entries, the new balance and the new `next_seq` are written in one
  transaction conditioned on `next_seq` being unchanged. All ledger writes go through the one
  helper `common/ledger_write.py`. The base helper has a defect that LL-08 starts from.

`ledgerctl` subcommands at the base: `deploy`, `verify`, `post-test` (sends a synthetic capture
through the real path), `show-account`.

## Platform facts

| ID | Fact | Fallback if the emulator does not show it |
|---|---|---|
| P1 | An SQS FIFO queue drops a repeated deduplication id only inside a five-minute window; a retry after that is delivered again | Make the window a queue-level setting read by `ll-intake` and set it to 20 seconds in tests |
| P2 | A message that keeps failing blocks the rest of its FIFO message group until it moves to the DLQ | Simulate in `ll-poster` with an explicit per-group in-flight guard |
| P3 | `PutEvents` reports failures per entry in `FailedEntryCount`; it does not raise | None needed; assert the count in code review checks |
| P4 | `TransactWriteItems` is all-or-nothing and reports per-item cancellation reasons | None |
| P5 | Step Functions passes a task's input through only if `ResultPath` keeps it, and a Lambda error surfaces under its error name for `Retry` and `Catch` | None |
| P6 | KMS `Decrypt` fails unless the encryption context equals the one used to encrypt | Enforce the context check in `common/crypto.py` |
| P7 | A REST API change is not live until a new deployment is created for the stage | None |

## Chain

| ID | Kind | Title | Builds on |
|---|---|---|---|
| LL-01 | feature | Refunds | base |
| LL-02 | debug | Captures and refunds posted twice after late retries | LL-01 |
| LL-03 | change | Merchants in JPY and KWD | LL-01, LL-02 |
| LL-04 | feature | Nightly settlement | LL-01, LL-03 |
| LL-05 | removal | Retire the synchronous capture path | LL-02, LL-04 |
| LL-06 | debug | Statements wrong around midnight and missing lines | LL-01, LL-03, LL-04 |
| LL-07 | hardening | Encrypt payer references | LL-04, LL-05, LL-06 |
| LL-08 | incident | Balances drift from entries | all |

Ticket specifications are in `tickets/`, one file per ticket.
