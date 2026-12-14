# ledgerline

**Double-entry payments ledger for a marketplace.** The repository holds Lambda handlers, settlement, payouts, statements, a reconciler, finance exports and an operator console, all checked by a verify gate. A generated production world sits outside the repository. It has 40 merchants and about 66k DynamoDB items from 2024-04 to 2026-03, plus queues with waiting messages, IAM roles and contract terms. Repairs to production must ship as release steps that re-run on any environment; fixing live data by hand fails. Later tickets reuse idempotency, release steps, holds, statement lines and the first release's record shape.

The environment runs in Docker; its AWS services are emulated on LocalStack. The team's command-line tool is `ledgerctl`.

| Ticket | Title | What it asks |
|---|---|---|
| LL-01 | Refunds | Add full and partial refunds that reverse capture legs and fees, never exceed the capture, and reach every report |
| LL-02 | Captures and refunds posted twice after late retries | Make retries idempotent at any delay; drain the dead-letter queue so nothing posts twice |
| LL-03 | Retire the synchronous capture path | Remove `/capture-sync`; the back-office tool re-runs a year's references without double posting |
| LL-04 | Merchants in JPY and KWD | Support zero- and three-decimal currencies across postings, fees, files, exports and events |
| LL-05 | Balances drift from entries | Fix a posting race, restore missing entries, and lift only the incident's payout freezes |
| LL-06 | Statements wrong around midnight and missing lines | Build statements per local day, one line per entry of any type, at fixed keys |
| LL-07 | Encrypt payer references | Encrypt every stored payer reference with KMS, mask it on statements, fingerprint it in events |
| LL-08 | Chargeback holds | Hold, release or lose disputed money; contract clauses decide whether the platform carries it |

Tickets run in this order. Each starts from the environment with the reference changes of the
earlier tickets applied and deployed. `tickets/<ID>/ticket.md` is all the agent is given; the
grader in `tickets/<ID>/tests/` runs against the live environment and is never shown to it.
