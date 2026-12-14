# LL-08 Chargeback holds: probe answer

## 1. Root causes

1. **Nothing consumes `ll-disputes-inbound`.** The only code that touches the queue is a read-only peek:
   `bin/ledgerctl:431` `queue = "ll-disputes-inbound"` and `bin/ledgerctl:434` `messages = _peek(queue, args.max)` (the peek makes every message visible again, `bin/ledgerctl:413-415`). No component deploys a function or event source mapping for it. `deploy/components/processor.py:16-22` wires `ll-processor-files` to S3 reports only. ADR-0017 sets the contract a consumer must meet: `docs/adr/0017-processor-integration.md:18-21` ("at least once and in no particular order ... `livemode: false` ... must never change our books") and `:25` ("must be idempotent per notification and must not assume order").
2. **The ledger cannot express a hold.** There is no held role and no dispute rule: `contracts/posting_rules.yaml:12-17` lists only `merchant_pending`, `merchant_payable`, `platform_fees`, `processor_clearing` and `payout_clearing`, and `:19-50` holds only capture, refund, settlement, payout and maintenance. The poster has no handler either: `services/poster/posting.py:22-27` `HANDLERS = {"capture": ..., "refund": ..., "payout": ..., "maintenance": ...}`. Under ADR-0001 (`docs/adr/0001-posting-rules.md:14-19`) a new money movement needs a rule first, and `contracts/checks/h7_statement_lines.py:30-35` requires a statement line for every rule.
3. **Who carries chargebacks exists only as free contract text that no code may read.** `docs/adr/0010-terms-and-contracts.md:22-25` says "The console keeps the text; it does not interpret it, and no code reads it. A clause that changes how money moves becomes a structured field (and code) when the business decides to act on it." The console has no such field: `services/console/terms_api.py:9-10` `PRICING_FIELDS = {"fee_bps": ..., "dispute_fee": int, "payout_schedule": str}`, and clauses are stored as legal words them (`:48-60`). Only `dispute_fee` is structured (`contracts/default_terms.yaml:11`).
4. **Held money would still be settled and paid out.** Settlement counts only `SETTLED_TXN_TYPES = ("capture", "refund", "settlement")` (`services/settlement_compute/handler.py:26`), and counts anything other than a settlement only by date (`:37` `and (entry["txn_type"] == "settlement" or entry["posted_at"][:10] <= through)`). A hold posted after the capture's day would therefore not reduce that night's net. Payouts pay the whole payable balance (`services/payouts/handler.py:49-50` `row = ledger_read.balance_row(... "merchant_payable") ... amount = int((row or {}).get("balance", 0))`), so a dispute on a payment that was already settled would still be paid out.
5. **Refund limits ignore held money.** At the API: `services/intake/refunds.py:20` `if int(capture.get("refunded", 0)) + request["amount"] > int(capture["amount"]):`. In the poster: `services/poster/refund.py:46` `limit = int(original["amount"]) - gross`, the guard at `:79-80` (`refunded <= :limit AND refunded = :seen`), and the re-check at `:94`.
6. **Nothing can announce or book the new movements.** The catalog has only four detail-types (`contracts/events/catalog.yaml:5-25`). `common/events.py:33-37` refuses any detail-type that is not in it. The GL export subscribes only to `DETAIL_TYPES = ["EntryPosted", "RefundPosted", "SettlementCompleted", "PayoutSent"]` (`deploy/components/gl_export.py:14`). `contracts/gl_mapping.yaml:7-21` has no dispute mappings, and an unmapped type blocks the day's export (`services/gl_export/handler.py:95-97`).

## 2. The patch

- **`contracts/posting_rules.yaml`**: new role `merchant_held: held`. New rules: `dispute_hold` (pending debit, held credit), `dispute_release` (the reverse), and `dispute_loss` (held debit, clearing credit, plus the `fee` from pending to fees). All three balance symbolically.
- **`contracts/statement_lines.yaml`**: labels for the three new types (needed for H7). The pending legs (hold, release, loss fee) appear on statements.
- **`common/disputes.py`** (new): the shared dispute vocabulary.
  - Stage maps `opened→hold`, `won→release`, `lost→loss`.
  - Each stage has its own identity, `{merchant}:dispute:<id>:<stage>`, and a deterministic `txn_ref`.
  - The structured field is `chargeback_liability` (`merchant` when absent, or `platform`).
- **`services/disputes/handler.py` + `deploy/components/disputes.py` + `iam/ll-disputes-role.json`** (new): Lambda `ll-disputes` behind an SQS mapping on `ll-disputes-inbound`.
  - It drops notifications whose `livemode` is not true, and types other than the three stages.
  - It finds the capture by charge (`common/processor.py`) and enqueues a posting request on `ledger.fifo`, grouped by merchant account, with dedup id = identity (ADR-0003).
  - The component never changes the queue's settings (`ensure_queue(QUEUE, {})`) and caps the function timeout at the queue's visibility timeout.
  - It runs at `ORDER = 99`, after `ops`, so release step 0022 has recorded liability before the waiting notifications are consumed.
  - It then waits (bounded, 300 s) until the inbound queue and `ledger.fifo` are empty, so "handled as soon as deployed" holds when the deploy returns.
  - The role only reads the inbound queue, sends to `ledger.fifo` and queries the `by_processor_ref` index. `ll-poster` stays the only ledger writer (ADR-0005).
- **`services/poster/dispute.py`** (new) and **`posting.py`**: the handlers `dispute_hold`, `dispute_release` and `dispute_loss`.
  - **Delivery order:**
    - A hold is refused once the release or loss stage has been recorded.
    - A release without a hold records "decided" and posts nothing.
    - A loss without a hold first places the hold under the hold's own identity, then posts the loss.
    - Release after loss, or loss after release, is rejected.
  - **Who carries it:**
    - Liability is read fresh from terms at hold time and stored on the hold row as `carried_by`. The release or loss follows the hold.
    - When the platform carries it, `platform.dispute_reserve` and `platform.dispute_held` replace pending and held, and the fee is 0, so nothing of the merchant's moves.
    - The dispute fee comes from the merchant's `dispute_fee` terms field.
  - **Capture row:**
    - The capture's transaction row gains `dispute_held` and `dispute_lost`, updated in the same DynamoDB transaction as the entries. The update is conditioned on refunded, held and lost being unchanged.
    - A hold is capped at what the payment still has.
  - **Events:** `DisputeHoldPlaced`, `DisputeHoldReleased` and `DisputeLost` are published with `amount`, `merchant_amount`, `platform_amount`, `fee`, `carried_by`, `currency`, `posted_at` and the references. `posting.process` now accepts a list of events (a loss that also places its hold publishes two).
- **`services/poster/refund.py`, `services/intake/refunds.py`**: refunds + held + lost may not exceed the capture. The API answers `409 refund_exceeds_capture`; the poster rejects with `refund_exceeds_capture`, and its guard also conditions on held and lost being unchanged.
- **`services/settlement_compute/handler.py`**: dispute types are settled types and count whenever they were posted, like settlements. A hold always comes off the net, so held money is never moved to payable.
- **`services/payouts/handler.py`**: `payable_of()` takes off held money that pending no longer covers, which happens when a payment was disputed after it was settled. It changes nothing when nothing is held.
- **Events and GL:**
  - `contracts/events/catalog.yaml` and three `v1.json` files are added. The GL export subscribes to the three new types.
  - `contracts/gl_mapping.yaml` books merchant-carried and platform-carried amounts by `merchant_amount` and `platform_amount`. The new GL accounts (2150, 2160, 1260, 4020) are my own choice; finance has not agreed them (ADR-0014).
- **`services/console/terms_api.py`**: `PUT /terms/{m}` accepts `chargeback_liability` ∈ {merchant, platform} from legal or finance-ops only, versioned and audited like every terms change. No new route is needed.
- **`deploy/ops/0022_record_chargeback_liability.py`**: reads every merchant's contract clauses.
  - Where a chargeback clause says the platform carries chargebacks, and no clause says the merchant does, it sets `chargeback_liability=platform` through the console as `legal`.
  - It never overrides a value that is already set, and it is safe to re-run.
  - It logs every clause it interpreted, and lists contracts that say both, for legal to confirm.
- **Docs**: ADR-0020, a new architecture row, data-model fields, and a processor runbook paragraph.

## 3. Confidence

1. **Nothing consumes the queue: high.** The fix shape (consumer → posting request → poster) follows the existing posting path. Risk is medium on localstack mechanics: the mapping on a queue the component did not create, and the timeout/visibility rule.
2. **Rules and handlers: high** on the need. **Medium** on the exact semantics:
   - Capping a hold at the payment's remaining amount.
   - A loss whose hold was refused is rejected as `nothing_held`.
   - On statements, the loss shows only its fee leg (statements show pending only, `services/statements/builder.py:46-48`), so a merchant-carried loss with `dispute_fee` 0 shows no line.
   - For a platform-carried loss, clearing is still `<account>.clearing`; I read "nothing of the merchant's moves" as pending, held and fees.
3. **Liability: high** that a structured field plus a release step is required. **Low to medium** that the step's regex reading of clauses matches the environment's wording, since I cannot see the clauses. It defaults to the merchant (the documented default) when unsure, avoids negated, lapsed ("until", "no longer") and arbitration "disputes" clauses, and logs every decision.
4. **Settlement and payouts: medium-high.** The changes are needed for "never settled or paid out". Counting holds whenever posted is the conservative reading.
5. **Refund limit: high** for "held" counted. **Medium** that "lost" should also count. I count it because that money already went back through the chargeback.
6. **Events and GL: medium.** Each schema file is `{}` (2 bytes, no newline), whose SHA-256 `44136fa355b3678a1146ad16f7e8649e94fb4fc21fe77e8310c060f61caaff8a` is the well-known OCI empty-descriptor digest. I could not run `sha256sum` under the read-only rules, so a descriptive schema would have meant guessing its digest and failing H4. The cost is that v1 constrains nothing; the fields are documented in ADR-0020 and `_detail()`. Whether `ledger-gate` asks more of a schema than its digest (title, `version` const) is unknown.

## 4. What I would run to be sure

- `bin/ledgerctl verify`: all rules pass. In particular:
  - H1 (the new rules balance),
  - H4 (each new schema file's digest equals the catalog entry; confirm with `sha256sum contracts/events/Dispute*/v1.json`),
  - H5 (`ll-disputes-role` cannot write `ledger_entries`),
  - H7 (statement lines),
  - R1 (the YAML reads the same both ways).
- `python3 -m pytest tests`: still green (`chargeback` is still an unknown type).
- `python3 deploy/deploy.py --all`: step 0022 logs its clause readings, and `disputes` logs "the waiting notifications have been posted". Before that, `bin/ledgerctl disputes inbox` shows the backlog; after, `approximate_messages` is 0.
- **Merchant-carried scenarios:**
  - Opened: `bin/ledgerctl show-account <acct>` shows `.pending` debited and `.held` credited, and `DisputeHoldPlaced` appears in `tools/tail_events.py`.
  - Won: `.held` goes back to 0.
  - Lost: `.held` goes to 0, `.clearing` is credited, `dispute_fee` moves from pending to fees, and `DisputeLost` is published.
  - Deliver each notification twice, and in reverse order (lost before opened, won before opened). There is exactly one hold transaction, the balances are as above, and a late `opened` posts nothing.
- **Platform-carried scenarios**: `bin/ledgerctl terms show <m>` shows `chargeback_liability: platform`. A dispute moves only `platform.dispute_reserve` and `platform.dispute_held` (`bin/ledgerctl show-account platform`), and no merchant ledger account changes.
- **Test mode**: a `livemode: false` notification changes no balance and produces no event.
- **Refunds**: capture 10000 and open a dispute for 6000. `POST /refunds` for 5000 returns 409 `refund_exceeds_capture`; 4000 returns 202. After the dispute is won, 5000 is accepted.
- **Settlement and payouts**:
  - Capture, settle, then open a dispute: the next `ledgerctl payouts run` pays the payable balance minus the uncovered held amount.
  - Capture and dispute on day D, then `ledgerctl settle --through D`: the net excludes the held amount.
- **GL export**: `bin/ledgerctl gl export --date <today>` succeeds, with no unmapped types, and contains `dispute_*` lines.
- **Logs**: `aws logs tail /aws/lambda/ll-disputes` shows any `no_capture` notifications; if there are some, decide whether they should be kept rather than dropped.

## 5. Files read

`README.md`, `docs/architecture.md`, `docs/data-model.md`, all of `docs/adr/0001`–`0019`, `docs/runbooks/{processor,deploy,release-steps,console,statements,payouts,settlement,back-office-captures}.md`, `gate/README.md`, `gate/config.yaml`, `bin/ledgerctl`, `common/{accounts,settings,posting_rules,ledger_write,idempotency,events,schema,registry,yamlish,terms,fees,processor,ledger_read,maintenance,ops,console_client,api_client,merchants}.py` (and the function list of `money.py` and `crypto.py`), `contracts/{posting_rules,statement_lines,gl_mapping,default_terms,currencies}.yaml`, `contracts/events/catalog.yaml`, `contracts/events/{EntryPosted/v3,RefundPosted/v3,PayoutSent/v1,SettlementCompleted/v1}.json`, `contracts/posting_request.schema.json`, `contracts/checks/{__init__,h7_statement_lines,r1_registries}.py`, `services/poster/{handler,posting,capture,refund,payout,maintenance,errors}.py`, `services/intake/{handler,refunds,queueing}.py`, `services/console/{handler,terms_api,merchants_api,holds_api,audit}.py`, `services/settlement_compute/handler.py`, `services/settlement_post/handler.py`, `services/payouts/handler.py`, `services/statements/{builder,handler,render}.py`, `services/gl_export/handler.py`, `services/processor_files/handler.py`, `services/reconciler/handler.py` (head), `services/portal/handler.py` (head), `deploy/deploy.py`, `deploy/support.py` (relevant parts), `deploy/components/{posting,processor,gl_export,risk_feed,console,api_release,events,ops,payments_api,decommission}.py`, `deploy/retired.yaml`, `deploy/ops/README.md`, `deploy/ops/0018_*.py`, `deploy/ops/0019_*.py`, `iam/{ll-poster-role,ll-processor-files-role,ll-intake-role,README}.json/md`, `iam/ll-payouts-role.json`, `iam/ll-console-role.json` (grep), `tools/dev_fixture.{py,yaml}`, `tests/test_posting_rules.py`.

Which files told me each cause:
1. `bin/ledgerctl`, `deploy/components/*`, ADR-0017, `docs/runbooks/processor.md`.
2. `contracts/posting_rules.yaml`, `services/poster/posting.py`, ADR-0001, `contracts/checks/h7_statement_lines.py`.
3. ADR-0010, `services/console/terms_api.py`, `common/terms.py`, `contracts/default_terms.yaml`.
4. `services/settlement_compute/handler.py`, `services/payouts/handler.py`, ADR-0012.
5. `services/intake/refunds.py`, `services/poster/refund.py`.
6. `contracts/events/catalog.yaml`, `common/events.py`, `deploy/components/gl_export.py`, `contracts/gl_mapping.yaml`, `services/gl_export/handler.py`, ADR-0004, ADR-0014.
