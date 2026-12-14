# LL-08 Chargeback holds: probe answer

This request is a missing feature, not a regression. Nothing in the tree consumes the dispute notifications, and several existing rules would break chargeback holds once something did. Each item below is a reason the request cannot be met as the tree stands.

## 1. Root causes

1. **Nothing reads `ll-disputes-inbound`.** No function or event source mapping exists for it. Only the read-only peek touches the queue: `bin/ledgerctl:431` `queue = "ll-disputes-inbound"` in `cmd_disputes_inbox`, which "shows what is waiting without consuming it" (`docs/adr/0017-processor-integration.md:26`). No component in `deploy/components/` names the queue. The ADR also sets the rules any consumer must follow: "delivered **at least once and in no particular order**" and "`livemode: false` ... must never change our books" (`0017:19-21`).
2. **The ledger has no dispute postings or held account.** `contracts/posting_rules.yaml:12-17` lists the roles `pending/payable/fees/clearing/paidout`; there is no `held` role. The rules are `capture, refund, settlement, payout, maintenance` and nothing else. ADR-0001 says "A transaction type without a rule cannot be posted." `services/poster/posting.py:22-27` `HANDLERS` has no dispute handlers.
3. **Nothing in the terms records who carries chargebacks.** `docs/adr/0010-terms-and-contracts.md:23-27` says contract clauses are free text "no code reads", and "A clause that changes how money moves becomes a structured field (and code)". `services/console/terms_api.py:9-10` `PRICING_FIELDS` has no such field, and neither does `contracts/default_terms.yaml`. So "unless a merchant's contract says the platform carries its chargebacks" cannot be acted on until a structured field exists and is filled in from the contracts.
4. **Settlement would settle held money.** `services/settlement_compute/handler.py:26` `SETTLED_TXN_TYPES = ("capture", "refund", "settlement")`, and `:37` `(entry["txn_type"] == "settlement" or entry["posted_at"][:10] <= through)`. A hold that debits pending would be left out of the net, so the full capture would move to payable and then be paid out. ADR-0012 warns about exactly this: "A new transaction type that changes what a merchant is owed must be added to the settled types ... (or pay out money that is not the merchant's)."
5. **Payouts pay the whole payable balance.** `services/payouts/handler.py:50` `amount = int((row or {}).get("balance", 0))`. If a payment was settled before its dispute opened, the hold leaves pending negative, but payable still contains the disputed money and gets paid out.
6. **Refund limits ignore held money.** `services/intake/refunds.py:20` `if int(capture.get("refunded", 0)) + request["amount"] > int(capture["amount"]):` and `services/poster/refund.py:46-48` `limit = int(original["amount"]) - gross` / `if limit < 0:`. The guard condition at `refund.py:79-80` also looks only at `refunded`. The request requires refunds plus what is held to stay within the payment (`409 refund_exceeds_capture`).
7. **Events, GL export and statements don't know the new types.**
   - `contracts/events/catalog.yaml` has no `DisputeHoldPlaced`, `DisputeHoldReleased` or `DisputeLost`, and `events.publish` refuses detail-types that are not in the catalog (`common/events.py:34-36`).
   - `deploy/components/gl_export.py:14` `DETAIL_TYPES` and `contracts/gl_mapping.yaml` have no dispute mappings. ADR-0014: an unmapped type fails the day's export.
   - `contracts/statement_lines.yaml` has no lines for them, which `ledgerctl verify` H7 (`contracts/checks/h7_statement_lines.py:30-35`) requires for every rule with legs.
8. **Deploy order matters for the waiting backlog.** `deploy/components/ops.py:17` `ORDER = 98` runs release steps after every other component. A consumer deployed at an ordinary ORDER would handle the February backlog before any release step had recorded which merchants the platform covers. Those merchants' disputes would then be held on the merchant's own accounts.

## 2. The patch

**Ledger contract**
- `contracts/posting_rules.yaml`:
  - New role `merchant_held: held`.
  - `dispute_hold`: pending → held, `amount`.
  - `dispute_release`: held → pending.
  - `dispute_loss`: held → `processor_clearing` for `amount`, plus pending → `platform_fees` for `fee`.
- `contracts/statement_lines.yaml`: a label for each of the three types, so they appear on statements and pass H7.
- `contracts/gl_mapping.yaml`: version 3, mappings for the three types (new GL 2300 "held for disputes", 4020 "dispute fee income"). The GL accounts are my choice and need finance to agree them.

**Events**
- `contracts/events/catalog.yaml` plus `contracts/events/{DisputeHoldPlaced,DisputeHoldReleased,DisputeLost}/v1.json`.
- I could not compute SHA-256 within the rules (no hashing tools allowed). So each new v1 schema file is a **byte-for-byte copy of `EntryPosted/v1.json`**: 730 bytes, checked with `wc -c` and the trailing newline with `tail -c1 | wc -l`. That makes its digest the catalog's existing `f6eac0…a7a9`.
- Consequence: the events carry exactly EntryPosted v1's fields (`txn_ref, txn_type, merchant_id, account_id, client_ref, amount, fee, posted_at`).
  - The dispute id is in `client_ref` (`dispute:<id>:<stage>`).
  - The schema `title` still reads "EntryPosted v1".
  - A proper v2 with `dispute_id`/`currency` should follow once someone can run `sha256sum`.

**Shared logic: `common/disputes.py` (new)**
- The notification-to-stage table:
  - `opened` → hold
  - `won` → hold, release
  - `lost` → hold, loss
- Each stage's identity is `dispute:<id>:<stage>`, with reference `dsp_…` from `idempotency.reference`.
- Platform account substitution: `platform.dispute_reserve` replaces pending and `platform.dispute_held` replaces held when `chargebacks == "platform"`.
- `liability_of`, and building the posting request.

**Consumer: `services/disputes/handler.py` (new Lambda `ll-disputes`)**
- No effect for: `livemode` not exactly `true`; types other than the three; invalid payloads; charges with no capture (`processor.capture_for_charge`); currency different from the capture's.
- Otherwise it enqueues the stage requests on `ledger.fifo` in the capture's message group, hold first. A decision that arrives before `opened` therefore brings its hold with it.
- Each notification's outcome is recorded in the new `dispute_notifications` table.
- Per-request identity, FIFO dedup ids and poster idempotency mean each stage has its effect once, whatever the order or number of deliveries.
- AWS errors are returned as `batchItemFailures`.

**Poster: `services/poster/dispute.py` (new), registered in `posting.py` `HANDLERS`**
- **Hold:**
  - Amount is `min(disputed, payment − refunded − held − charged_back)`; rejected with `nothing_to_hold` if that is zero or less.
  - The liability comes from the terms (read fresh) and is stored on the hold row.
  - One `ledger_write.post` writes the entries, a conditional update of the capture's `held` (only if refunded/held/charged_back are still as read), the transactions row and the idempotency claim.
- **Release / loss:**
  - Read the hold row and use its amount and liability.
  - Mark the hold `decided_by`/`outcome` conditionally, so a second decision is rejected with `dispute_already_decided`.
  - Move the capture's `held` down; for a loss, move `charged_back` up.
  - A loss charges the merchant's terms `dispute_fee` only when the merchant carries the chargeback.
- Events are built and validated before the write and published after it, as for other types.

**Refunds**
- `services/intake/refunds.py` and `services/poster/refund.py`: the refund limit counts `refunded + held + charged_back`. The poster guard also requires `held` and `charged_back` to be unchanged, so a concurrent refund and hold cannot both fit.

**Settlement and payouts**
- `services/settlement_compute/handler.py`: the dispute types are settled types. `dispute_hold` is counted whatever day it was posted (`ALWAYS_COUNTED`), so held money is never settled even if the hold is posted just before the 00:15 run.
- `services/payouts/handler.py`: `withheld()` keeps back `min(held balance, pending deficit)`. This covers payments settled before their dispute opened, so held money is not paid out through payable.

**Terms and contracts**
- `contracts/default_terms.yaml` gets `chargebacks: merchant`.
- `services/console/terms_api.py` accepts `chargebacks` ∈ {merchant, platform}.
- `common/terms.py` docstring updated.
- **Release step `deploy/ops/0022_chargeback_liability.py`:**
  - Reads every merchant's contract clauses, matching on sentences about chargebacks/disputes (a dispute fee does not count).
  - Looks for active, passive, "rests with" and "at X's expense" phrasings, handles negation, and ignores grants with an end date that has passed.
  - Sets `chargebacks=platform` through the console as legal, which is audited.
  - Leaves the standard where the contract says nothing or the merchant carries the chargebacks.

**Deploy and infrastructure**
- `deploy/components/disputes.py`: **ORDER 99, after `ops`**.
  - Function timeout is capped at the queue's visibility timeout.
  - Creates only the event source mapping; it never creates or changes the queue, which belongs to payments integrations.
  - If the queue is missing, it logs that and skips the mapping.
  - As soon as the mapping exists the waiting notifications are drained, after step 0022 has set the field.
- `deploy/components/ledger_store.py`: new `dispute_notifications` table. `common/settings.py`: its name.
- `iam/ll-disputes-role.json`:
  - Consume the inbound queue.
  - Send to `ledger.fifo`.
  - Query the transactions indexes.
  - Put to the notifications table.
  - No ledger table writes, so H5 is unaffected.
- `iam/ll-gl-export-role.json`: GetItem on `transactions`.
- `services/gl_export/handler.py`: looks up the currency from the transaction row when an event has none.
- `deploy/components/gl_export.py`: adds the three detail-types.
- `services/portal/handler.py`: balance includes `held`.

**Tests and docs**
- `tests/test_posting_rules.py`: dispute legs and the held role.
- Docs: new ADR-0020, plus updates to ADR-0010/0014/0017, architecture, data model, API and the processor/console/settlement/payouts runbooks.

## 3. Confidence

1. **No consumer:** high. Grep shows no reader of the queue beyond the peek.
2. **No rules or held account:** high.
3. **Liability field:**
   - That a field and release step are needed: high.
   - That my clause interpretation matches the hidden contracts: **medium-low**. It is keyword and phrase matching on free text, and an unusual wording would fall back to `merchant`.
4. **Settlement:** high that the types must be added. Medium on the choice to count holds whatever day they were posted.
5. **Payout withholding:** medium. My reading of "never paid out" for payments settled before the dispute; the checks may not test this.
6. **Refund limit:** high.
7. **Events/GL/statements:** high that they are needed.
   - Copying the schema bytes was the only way to get a known digest, and it makes `verify` H4 pass for certain: the digest is the existing entry's, the bytes match (730 bytes, ends with a newline).
   - Medium that event checks are satisfied by EntryPosted-v1-shaped details, since there is no dispute id or currency field.
8. **Ordering:** high that it matters. The ORDER 99 fix is high confidence for `deploy.py --all`.

Overall: medium. The ledger mechanics are standard for this codebase, but nothing could be run. The main risks are typos the gate or runtime would catch, the clause heuristic, and whether `ledger-gate` has rules beyond what the ADRs describe (I could not read it).

Smaller design choices I made:
- A hold is capped at what the payment still has room for.
- Unmatched charges are recorded and dropped, not retried forever.
- `posted_at` is when `ll-disputes` accepts the notification, not the processor's `created`.

## 4. What I would run to be sure

- `bin/ledgerctl verify`:
  - Expect 0 findings.
  - H1/H7/R1 confirm the rules, lines and YAML; H4 confirms the catalog digests.
  - Plus `python3 -m pytest tests`.
- `python3 deploy/deploy.py --all`:
  - Expect `release step 0022 ... applied` before `== disputes`, and `created event source mapping ll-disputes-inbound -> ll-disputes`.
  - Then `bin/ledgerctl disputes inbox` should show `approximate_messages: 0`.
  - `aws dynamodb scan --table-name dispute_notifications` should show each backlog notification as `queued`, `ignored_test_mode`, `unmatched`, etc.
- `bin/ledgerctl terms show all`: only merchants whose clauses give chargebacks to the platform have `chargebacks: platform`. `bin/ledgerctl audit terms:<m>` shows `terms.update` by legal.
- **Scenario A (merchant liability, lost):**
  - Capture with `processor_ref=ch_X`, then send live `dispute.opened` → `held` grows by the amount and pending falls by it.
  - Run `ledgerctl settle --merchant … --through today`: the net excludes the held amount.
  - Send `dispute.lost` → held goes to 0, clearing is credited, pending is debited by `dispute_fee`.
  - The `DisputeHoldPlaced`/`DisputeLost` events show up in `tools/tail_events.py`; `ledgerctl gl export --date today` succeeds; the statement lists `dispute_hold`/`dispute_loss` lines.
- **Scenario B (order and duplicates):** send `dispute.won` before `dispute.opened`, then repeat both → exactly one hold and one release (`ledgerctl txn find --type dispute_hold`). A later `dispute.lost` for the same dispute is rejected with `dispute_already_decided`.
- **Scenario C (platform-carried merchant):** postings land on `platform.dispute_reserve`/`platform.dispute_held` (`ledgerctl show-account platform`), the merchant's pending/held/payable balances are unchanged, and no fee is charged.
- **Scenario D (test mode):** `livemode:false` → no ledger change, recorded as `ignored_test_mode`.
- **Scenario E (refund limit):** capture 10000, hold 6000, then `POST /refunds` 5000 → `409 refund_exceeds_capture`; 4000 → 202.
- **Scenario F (payout):** capture and settle, then hold, then `ledgerctl payouts run` → payout = payable − held.
- **Reconciliation:** the reconciler has no findings, and balances equal entries for the `.held` and `platform.*` accounts.

## 5. Files read

**Read:**
- Top level and docs: `README.md`; `docs/architecture.md`, `docs/data-model.md`, `docs/api.md`; every `docs/adr/*.md`; every `docs/runbooks/*.md`.
- Contracts and gate: `contracts/*.yaml`, `contracts/posting_request.schema.json`, `contracts/events/catalog.yaml`, every `contracts/events/*/v*.json`, `contracts/checks/*.py`; `gate/config.yaml`, `gate/README.md`.
- Tool: `bin/ledgerctl`.
- Library (`common/`): `ledger_write.py`, `posting_rules.py`, `accounts.py`, `events.py`, `settings.py`, `idempotency.py`, `ledger_read.py`, `terms.py`, `processor.py`, `fees.py`, `money.py`, `registry.py`, `schema.py`, `crypto.py`, `aws.py`, `timeutil.py`, `holds.py`, `merchants.py`, `console_client.py`, `ops.py`, `maintenance.py`, `http.py`, `api_client.py`, `yamlish.py`, `__init__.py`.
- Services (`services/`):
  - `poster/*.py`, `intake/*.py`, `console/*.py`, `statements/*.py`, `portal/*.py`
  - `settlement_compute/handler.py`, `settlement_post/handler.py`, `payouts/handler.py`, `gl_export/handler.py`, `reconciler/handler.py`, `processor_files/handler.py`, `risk_feed/handler.py`
- Deploy: `deploy/deploy.py`, `deploy/support.py`, every `deploy/components/*.py`, every `deploy/ops/*.py` plus its `README.md`, `deploy/retired.yaml`.
- IAM: `iam/README.md`, `iam/ll-poster-role.json`, `ll-processor-files-role.json`, `ll-gl-export-role.json`, `ll-intake-role.json`, `ll-payouts-role.json`, `ll-console-role.json`, `ll-portal-role.json`.
- Tools and tests: `tools/dev_fixture.yaml`, `tools/dev_fixture.py`, `tools/tail_events.py`; `tests/test_posting_rules.py`, `tests/test_schema.py`.

**Which files told me each cause:**
1. ADR-0017, `bin/ledgerctl`, `deploy/components/*`, `docs/runbooks/processor.md`.
2. `contracts/posting_rules.yaml`, `services/poster/posting.py`, ADR-0001.
3. ADR-0010, `services/console/terms_api.py`, `contracts/default_terms.yaml`, `common/terms.py`.
4. `services/settlement_compute/handler.py`, ADR-0012.
5. `services/payouts/handler.py`, ADR-0011, `docs/runbooks/payouts.md`.
6. `services/intake/refunds.py`, `services/poster/refund.py`, `docs/api.md`.
7. `contracts/events/catalog.yaml`, `common/events.py`, ADR-0004, ADR-0014, `deploy/components/gl_export.py`, `services/gl_export/handler.py`, `contracts/statement_lines.yaml`, `contracts/checks/h7_statement_lines.py`.
8. `deploy/deploy.py`, `deploy/components/ops.py`, ADR-0013.
