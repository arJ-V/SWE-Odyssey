# Architecture

```
merchant ── POST /captures ──▶ LedgerAPI ──▶ ll-intake ──▶ ledger.fifo ──▶ ll-poster ──▶ ledger_entries
                                                              │               │          balances
back office ── POST /capture-sync ──▶ ll-capture-sync ────────┼───────────────┼────────▶ transactions
                                                              ▼               │          idempotency
                                                       ledger-dlq.fifo        └──▶ ledger-bus (EntryPosted)

ll-statements (every minute) ── reads ledger_entries ──▶ s3://ll-statements
ll-reconciler (every five minutes) ── compares balances with ledger_entries ──▶ recon_findings
```

## Components

Each row is a module in `deploy/components/` and is deployed with
`python3 deploy/deploy.py --component <name>`.

| Component | Resources | Role |
|---|---|---|
| `config` | KMS key `alias/ledgerline-data`, SSM parameters under `/ledgerline/` | Settings an operator can change without a deploy; time zones of merchant accounts |
| `ledger_store` | DynamoDB `ledger_entries`, `balances`, `transactions`, `idempotency`, `recon_findings` | The source of truth (`data-model.md`) |
| `events` | EventBridge bus `ledger-bus` | Where the ledger announces what it posted |
| `posting` | SQS FIFO `ledger.fifo` and `ledger-dlq.fifo`, Lambda `ll-poster` | Turns a posting request into balanced entries |
| `legacy_capture` | Lambda `ll-capture-sync` | The synchronous capture path of the first release (back office only) |
| `payments_api` | REST API `LedgerAPI`, Lambda `ll-intake` | Validates requests and enqueues posting requests (`api.md`) |
| `statements` | Lambda `ll-statements`, bucket `ll-statements`, a one-minute schedule | Daily statement per merchant account, JSON and CSV |
| `reconciler` | Lambda `ll-reconciler`, a five-minute schedule | Checks balances against entries |
| `decommission` | (removes resources) | Takes retired resources out of the account |
| `seed` | (data) | Loads the sample history through the posting queue |
| `api_release` | the `prod` stage of `LedgerAPI` | Publishes the API definition |

## The posting path

1. `ll-intake` validates the request, gives the transaction a reference and puts a *posting
   request* on `ledger.fifo`. The message group is the merchant account, so the requests of one
   account are posted one at a time and in order. The API answers 202; nothing is in the ledger yet.
2. `ll-poster` takes the request off the queue, looks up the posting rule of its transaction
   type (`contracts/posting_rules.yaml`), and writes the entries, the balances and the
   transaction's row through `common/ledger_write.py`. Within a batch it works on the message
   groups side by side, each group strictly in order.
3. It then publishes an event to `ledger-bus` (`common/events.py`).
4. A request `ll-poster` fails on three times moves to `ledger-dlq.fifo`
   (`runbooks/posting-queue.md`).

The format of a posting request is `contracts/posting_request.schema.json`. It is the contract
between everything that asks for a posting (the API, the seed loader, the replay tool) and the
poster.

## Accounts

A merchant has one or more *merchant accounts* (`kestrel-main`, `kestrel-eu`). In the ledger a
merchant account is a family of *ledger accounts*, one per role a posting rule can name:
`kestrel-main.pending`, `.payable`, `.fees`, `.clearing` (`common/accounts.py`). A merchant
account comes into being with its first posting and belongs to the merchant that made it.

## Where the rules are

The decisions in `adr/` are enforced, as far as a program can, by `bin/ledgerctl verify`. It
reads the repository only and needs no AWS access, so it runs anywhere. A change that does not
pass it does not ship.
