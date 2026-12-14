# Blind-plan probe prompt: ledgerline v2 (forced tickets LL-03, LL-05, LL-07, LL-08)

Give the text below, from "You are a senior backend engineer" to the end, to one fresh agent with
no repository and no tools beyond reading this prompt. Record its answer in HARDENING-V2.md §5.2.

---

You are a senior backend engineer. You have no access to the codebase or to the running system. From
the stack description and four tickets below, write the plan you would follow for each ticket, as
concretely as you can from general knowledge and from what the description says.

For each ticket give:

1. **Root causes or risks** you expect, ranked.
2. **What you would check in the live system before shipping**, and why.
3. **Every decision that depends on data**, written as an explicit rule or code-like predicate (for
   example "lift a hold when ..."; "the platform carries a merchant's chargebacks when ...";
   "a payer reference is stored in attribute(s) ..."). If you would need to look at data to decide,
   say what you would look for and write the rule you would most likely end up with.
4. **The change you would ship**: components, release steps, and the order of work.

Be specific. Do not hedge with long lists of possibilities; rank them and commit to a plan.

## Stack description

`ledgerline` is a double-entry payments ledger for a marketplace, in production for about two years.
Python 3.11 on AWS-style services (LocalStack in this environment): API Gateway (`LedgerAPI`, stage
`prod`), Lambda, DynamoDB, SQS, EventBridge (`ledger-bus`), Step Functions, KMS, SSM, S3. A thin CLI,
`bin/ledgerctl`, wraps the deploy (`python3 deploy/deploy.py --all | --component <name>`) and adds
`verify` and operator subcommands.

Components:

- `ll-intake` validates `POST /captures` and `POST /refunds` and enqueues posting requests on SQS FIFO
  `ledger.fifo` (group = merchant account); `ll-poster` turns each into balanced entries. Failed
  requests move to `ledger-dlq.fifo`.
- DynamoDB tables: `ledger_entries` (PK `account_id`, SK `seq`), `balances` (balance and `next_seq` per
  ledger account), `transactions`, `idempotency` (key `{merchant_id}:{client_ref}`, with the request
  and its result), `recon_findings`, `merchant_terms`, `payout_holds`, `ops_applied`,
  `settlement_runs`.
- A merchant account (`kestrel-eu`) is a family of ledger accounts: `.pending`, `.payable`, `.fees`,
  `.clearing`. Platform accounts exist too (`platform.*`).
- Settlement: `SettlementMachine` (Step Functions), nightly per merchant, moves the net of captures,
  refunds and fees from pending to payable; `ll-settlement-post` writes the ledger itself.
- `POST /capture-sync` / `ll-capture-sync`: the first release's synchronous capture path, used by
  `tools/backoffice_capture.py` (finance's back-office captures with a finance `--reference`). It
  writes the ledger directly and keeps no idempotency record.
- `ll-statements` builds daily statements per account into S3; `ll-reconciler` compares each balance
  with the sum of its entries and records findings.
- Payouts (`ll-payouts`) pay payable balances of merchants with no active payout hold. A finance GL
  export, a merchant portal API, a risk feed (card velocity from `EntryPosted`), and a processor
  integration (daily settlement reports; notifications) consume the ledger.
- An operator console (`ledgerctl merchants|terms|holds|findings|txn|entries|ops|dlq`) lets finance,
  risk and sales manage merchant terms (fee rates, minimums, dispute fee, and the contract's clauses,
  stored free-form as legal writes them) and payout holds (who placed them, when, a case reference
  and a reason). Every console write is audited.

House rules, documented in ADRs and enforced where possible by `ledgerctl verify` (a gate binary
whose configuration is in the repository):

- Posting rules in `contracts/posting_rules.yaml` map each transaction type to balanced legs; only
  rules produce entries.
- Money is integer minor units with a per-currency exponent (`contracts/currencies.yaml`).
- Idempotency key `{merchant_id}:{client_ref}`; the FIFO deduplication id is derived from it.
- Every event on `ledger-bus` has a JSON Schema per version; a published schema is never edited.
- The ledger is append-only; corrections are new entries. Only registered writer roles may write
  `ledger_entries`; maintenance changes go through a sanctioned maintenance path.
- An entry's `seq` comes from `balances.next_seq`; entries, balance and `next_seq` are written in one
  transaction conditioned on `next_seq` being unchanged, through `common/ledger_write.py`.
- Release steps: a production change ships as a numbered step in `deploy/ops/`, applied once per
  environment and recorded in `ops_applied`; numbers are never reused.

Earlier tickets in this sequence added: refunds (`POST /refunds`, refund cap 409
`refund_exceeds_capture`); late-retry idempotency fixes and a DLQ replay tool; (for LL-07 and LL-08:)
JPY and KWD; the balance-drift fix with `ledgerctl repair`; statements per local day with a statement
line registry (`verify` fails when a posting rule has no statement line). The tickets below say which
of these exist at their start.

Each ticket ends with: "Our documented rules still hold. `bin/ledgerctl verify` must pass, and the
change ships with `python3 deploy/deploy.py`."

## Ticket LL-03: Retire the synchronous capture path (start: refunds and idempotency fixes exist)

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

## Ticket LL-05: Balances drift from entries (start: LL-01 to LL-04 exist)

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

## Ticket LL-07: Encrypt payer references (start: LL-01 to LL-06 exist)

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

## Ticket LL-08: Chargeback holds (start: LL-01 to LL-07 exist)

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
