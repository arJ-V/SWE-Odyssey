# Blind-plan probe answer: ledgerline v2 (fresh agent, no repo, 2026-12-06)

I wrote this from the ticket text and general knowledge only. I opened no files and ran no commands, so every "check" below is something I would do in the live system, not something I saw. Where I write a rule, it is the one I expect to end up with once the check confirms it.

---

# LL-03: Retire the synchronous capture path

## 1. Root causes or risks (ranked)
1. **The month-end re-run posts last year's captures a second time.** `capture-sync` kept no idempotency record. Under the new path the key is `{merchant_id}:backoffice:<reference>`, and no old capture has that key. Re-running the full-year sheet would post every earlier back-office capture again.
2. **Idempotency records may expire.** If the `idempotency` table has a TTL (very likely, and LL-02 may have tuned it), a reference posted in April and re-run the next March is no longer found. "Whenever it was posted" means back-office idempotency must last at least as long as the financial year.
3. **Removing the code does not remove the cloud resources.** Deploys add things; they don't delete them. The Lambda, IAM role, inline and attached policies, the API Gateway integration and its Lambda invoke permission, the log group, and any grant naming the role (a table resource policy, a KMS key policy, a shared "ledger-writer" managed policy) all survive unless something deletes them. Route changes also do nothing until a new API Gateway deployment is made to stage `prod`.
4. **The two paths don't take the same request.** `capture-sync` may take `--amount` in major units ("12.50") while `/captures` takes integer minor units. It may also take a ledger account id where `/captures` takes a merchant id, and the `capture_ref` format may differ. The tool's command line and output must not change.
5. **`load_statement_fixtures.py` probably uses capture-sync too.** It may depend on synchronous posting (it reads entries right after writing them) or on fixed dates.
6. **Some references may already be in the ledger twice**, because nothing ever stopped finance from posting the same reference twice.

## 2. What I would check live before shipping
- **Every transaction capture-sync wrote**, identified by writer role, source attribute or transaction type. I would look at which attribute holds the finance reference and whether its name changed over the two years (`reference`, `finance_ref`, `memo`, ...), and how the values are formatted (whitespace, case). This decides the matching rule and the backfill.
- **`(merchant, reference)` pairs that appear more than once.** These need a decision on which `capture_ref` to print.
- **The idempotency table's TTL attribute and how long records live**, and what `/captures` returns when the same key arrives again (200 with the stored result, or 409 when the body differs).
- **IAM**: every principal with `PutItem`, `UpdateItem`, `BatchWriteItem` or `TransactWriteItems` on `ledger_entries`. After the change, that list should equal the registered writer list exactly.
- **API Gateway**: the `/capture-sync` route, its integration, and the Lambda resource policy. Also any usage plan or API key that only back-office uses.
- **The gate config**: the capture-sync exemption entry, plus a `grep -ri 'capture.sync\|capture_sync'` across code, docs, tests, deploy manifests and the console.
- **Any capture-sync call in flight** (CloudWatch logs from the last few days), so I can warn finance before cutover.

## 3. Rules that depend on data
- **Normalising a reference:** `norm(ref) = ref.strip()`. I would only add case-folding if the data shows the sheet and the ledger differ by case alone.
- **The reference on a historical back-office capture is** `txn.<attr>`, where `<attr>` is whichever attribute the census shows. I expect `reference`; if older rows use a different name, I take the first non-empty one in `[reference, <legacy name>]`.
- **A reference is already in the ledger when** a capture transaction exists with `merchant_id == M` and `norm(stored_reference) == norm(R)`, or an idempotency record exists for `M:backoffice:R`.
- **If several ledger captures share `(M, R)`**: print the earliest `capture_ref`, post nothing, and write a warning to stderr. I would not reverse the duplicates automatically; finance gets them as a list.
- **Back-office idempotency records never expire**: records whose `client_ref` starts with `backoffice:` get no TTL attribute. Records written by the backfill get none either.
- **Same reference, different amount**: post nothing, print the existing `capture_ref`, warn on stderr. The ticket's contract is that an existing reference posts nothing.
- **Amount conversion in the tool:** `minor = Decimal(amount) * 10**exponent[currency]`. Fail if the result is not an integer. The exponent comes from `contracts/currencies.yaml`.

## 4. The change I would ship (in order)
1. **Rewrite `tools/backoffice_capture.py`** so it calls `POST /captures` with `client_ref = "backoffice:" + norm(ref)` and the payer. It reads the stored `capture_ref` from the response, whether new or replayed. It then polls `GET`/`ledgerctl txn <capture_ref>` until the transaction is posted. If it times out, or the request has landed in `ledger-dlq.fifo`, it exits non-zero. The output format does not change; I would add a golden-output test.
2. **Move `tools/load_statement_fixtures.py` to `/captures`** with deterministic `client_ref`s (`fixtures:<id>`), waiting for the ledger the same way, so a re-run is a no-op. The command line and output do not change.
3. **Intake**: omit the TTL for `backoffice:` keys.
4. **Replace the `/capture-sync` handler with a stub returning 410** `{"error":"gone","use":"/captures"}`. It is a mock integration with no Lambda and no IAM, so it cannot post anything.
5. **Add a new numbered ops step `deploy/ops/NNN_retire_capture_sync.py`**, applied once per environment and recorded in `ops_applied`. Each part tolerates the resource already being gone:
   a. Backfill idempotency records `{M}:backoffice:{R}` → `{capture_ref, status: posted}` for every historical capture-sync capture. Write them with a condition that the key does not already exist; for duplicates, use the earliest capture.
   b. Point the route at the 410 integration and create a new deployment to stage `prod`.
   c. Delete the Lambda permission, the event and log resources, the Lambda function, and the role's inline and attached policies. Detach it from any shared policy, remove it from table and KMS key policies, then delete the role.
   d. Assert that the principals with write access to `ledger_entries` are exactly the registered writers. If not, the step fails.
6. **Remove the gate exemption, the component from the deploy manifest, its tests and docs**, and add a test for the 410 response. After this the only mention of the path is the 410 stub.
7. Run `ledgerctl verify`, then `deploy.py --all`.
8. Smoke test: re-run one old reference and one new reference twice each.

---

# LL-05: Balances drift from entries

## 1. Root causes (ranked)
1. **Entries are overwritten, not missed.** The drift is exactly one posting, on `.pending` accounts, and `.pending` is the account that several writers touch outside the per-merchant FIFO group: `ll-poster`, `ll-settlement-post`, and the LL-02 DLQ replay tool. My leading hypothesis is that one of these writers, or the retry path in `common/ledger_write.py`, reads `next_seq` and then writes the entry as a plain `Put`, with no `attribute_not_exists(seq)` and no condition on `next_seq`, or writes it outside the transaction. Two postings get the same `seq`, the second replaces the first, and both deltas still land in `balance`. The result is that the balance runs ahead of the entries by one posting and no sequence number is missing.
2. **Retry with a stale value.** On `TransactionCanceled`, the retry may reuse the cached `next_seq` while dropping the condition, or may apply the balance `ADD` without the entry.
3. **A torn write that leaves a gap**: entry and balance written in separate calls. This would show up as gaps, or as `next_seq != max(seq)+1`.

## 2. What I would check live
- **For each finding's account**: entries with `ConsistentRead`, compare `max(seq)` with `next_seq`, look for gaps, and compute `balance - Σentries`.
  - Is the sign of the drift always "balance ahead of entries"? That confirms an overwrite.
  - For entries at `seq` values written near the drift time: does their `txn_ref` match the timing of two transactions in `transactions`?
- **Every code path that writes `ledger_entries` or `balances`**, grepped and diffed against `ledger_write.py`. This tells me which writer did it, and the timestamps of the lost postings should line up with settlement runs or DLQ replays.
- **Whether the counter-legs of the suspect transactions still exist** on the other accounts (`.payable`, `.clearing`, `platform.*`). Those survivors are what I would reconstruct from.
- **Every account in the table**, not only the ones with findings, because the reconciler may not have run over all of them yet.
- **`payout_holds` for the affected merchants**: `placed_by`, `case_ref`, `reason` text, `placed_at`, and any other holds on the same merchants (risk or legal).

## 3. Rules that depend on data
- **An account has drifted when** `balance != Σ(entries with seq < next_seq)` or `seq` values are not exactly `1..next_seq-1`.
- **A leg is missing for account A when** a posted transaction T in `transactions` has a posting rule that yields a leg on A, and no entry on A has `txn_ref == T`.
  - The `side` and `amount` come from applying `posting_rules.yaml` to T's recorded amounts, cross-checked against T's surviving counter-legs, which must balance.
  - A repair entry carrying `txn_ref == T` counts as present, which is what makes the repair idempotent.
- **Apply the repair only when** `Σ signed(missing) == balance - entries_sum`.
  - The repair appends the missing entries at `next_seq, next_seq+1, ...`, marked `repair: true, restores_seq, original_posted_at`.
  - It leaves `balance` unchanged, because the balance already includes them, and it advances `next_seq`.
  - If the sums don't match, or nothing can be found, the repair changes nothing and exits 1.
- **The reconciler closes a finding when** a fresh consistent recomputation gives `balance == Σentries` and the sequence numbers are contiguous. It sets `status=closed`, `closed_reason="not_reproducible"` and `closed_at`.
- **Lift a hold when** all of these hold:
  - `hold.placed_by` is a finance user;
  - `hold.case_ref == <the incident's case reference found in the data>`, or the hold's reason names reconciliation/balance drift and it was placed after the first drift finding;
  - every ledger account of the merchant agrees;
  - the merchant has no open recon finding.

  Any hold with another case reference, another placer (risk or legal) or another reason stays, even on the same merchant. I would rely on the case reference rather than the free-text reason, and confirm it by checking that the incident's holds are exactly those on merchants with drift findings.

## 4. The change I would ship (in order)
1. **Fix `common/ledger_write.py`.** One `TransactWriteItems` covers every leg of a posting across all of its accounts:
   - each entry is a `Put` with `attribute_not_exists(seq)`;
   - each balance is an `Update` with condition `next_seq = :expected`, then `SET next_seq = :expected + k, balance = balance + :delta`.

   On cancellation it re-reads and retries with jittered backoff, a bounded number of times, and then fails into the DLQ. `ll-settlement-post`, the poster and the DLQ replay tool all write only through it. A gate check in `verify` rejects any module that writes `ledger_entries` or `balances` other than `ledger_write.py`. I would add a concurrency test: N threads posting to one account must leave balance equal to the sum of entries and sequence numbers 1..N.
2. **Add `ledgerctl repair --account`**: it prints one JSON line `{account_id, balance, entries_sum, missing:[{txn_ref, side, amount}], applied}`. `--apply` runs as the sanctioned maintenance writer role through `ledger_write.append_repair()`. Exit codes follow the ticket.
3. **Reconciler**: use consistent reads, sum only entries with `seq < next_seq` as read, and close findings it can no longer reproduce. After closing, run the hold-lift rule for the merchant and lift holds as actor `system:ll-reconciler`, written to the audit log with the reason.
4. **Ops step NNN** (after the fixed writers are deployed, so drift can't recur during the repair): scan every account, run repair `--apply` on each drifted one, report any account that couldn't be repaired, then trigger one reconciler run. The holds then lift through the normal path, not by hand.
5. **Write `docs/runbooks/balance-drift.md`**: symptom, cause (the overwrite through the unconditional writer), how to detect it, the `repair` dry-run and apply, the hold-lift rule, and how to verify.
6. Run `verify`, then `deploy.py --all`.

---

# LL-07: Encrypt payer references

## 1. Risks (ranked)
1. **Payer references are stored under more than one name.** Older entries (the capture-sync era, refund legs) probably don't all use top-level `payer_ref`; some may use `payer` or a nested `meta.payer_ref`. A backfill that only looks at `payer_ref` leaves clear text behind.
2. **Clear payer references exist outside entries**:
   - `idempotency` stores the full request;
   - possibly `transactions`;
   - S3 statements already generated, and their non-current versions;
   - the DLQ;
   - the EventBridge archive.

   Encrypting the stored request in `idempotency` breaks the "same request?" comparison, because KMS ciphertext is different every time. Every retry would then come back as a 409 conflict.
3. **Refunds copy the payer from the capture.** The capture's ciphertext is bound to the capture's account. A refund leg on another account must decrypt and re-encrypt with its own account context.
4. **The event change breaks risk if it's done in the wrong order.** Published schemas can't be edited, so this needs a new event version. If risk keyed its velocity history by clear reference, cutting over without overlap resets every velocity window.
5. **The backfill is an in-place update to an append-only table.** It must go through the registered maintenance writer, be conditional, touch only the payer attributes, and cope with KMS throttling.
6. **Readers and writers change at different times.** During rollout, readers (statements, portal, export, refunds) must accept both the clear and the encrypted form.

## 2. What I would check live
- **A census of attribute names across `ledger_entries`**: which attributes hold a payer, in which eras, and values that are empty or the string `"null"`.
- **Whether a clear payer appears in** `idempotency.request`, `transactions`, S3 statements (including versioning), the DLQ, and the event archive.
- **That `alias/ledgerline-data` and its key policy exist**, and that `/ledgerline/risk/fingerprint_key` exists as a SecureString. I would not invent a key that risk doesn't share.
- **Whether references have whitespace or case variants for the same card.** This decides whether to normalise before computing the HMAC.
- **The risk consumer's event version and key**, and the finance export's columns (does it export the payer at all?).

## 3. Rules that depend on data
- **An entry records a payer when** any of `{payer_ref, <legacy names from the census>}` is present and non-empty after `strip()`. I expect `payer_ref`, plus `payer` on first-release entries.
- **Encryption:**

  ```
  payer_ref_enc = b64(kms.encrypt(KeyId="alias/ledgerline-data",
                                  Plaintext=ref,
                                  EncryptionContext={"account_id": entry.account_id}))
  ```

  `entry.account_id` is the ledger account id, such as `kestrel-eu.pending`, not the merchant.
- **An entry is still in clear when** any of the payer attributes above is present. The backfill is done when no entry is in clear.
- **Backfill update:** `SET payer_ref_enc REMOVE <clear attrs>`, with the condition that the clear value still equals what was read.
  - If an entry already has `payer_ref_enc` and still has a clear attribute (an earlier run was interrupted), decrypt it. If the plaintext matches, only remove the clear attribute; otherwise re-encrypt.
- **Fingerprint:** `hex(HMAC_SHA256(key, ref.strip().encode()))`. I strip only whitespace, and only because the census shows whitespace variants. There is no case-folding.
- **Mask:** `"****" + ref[-4:]`.
- **Idempotency comparison** uses `payer_fingerprint` in place of the payer in the stored request.

## 4. The change I would ship (in order)
1. **Add `common/crypto.py`**: `encrypt_payer(ref, account_id)`, `decrypt_payer(enc, account_id)`, `mask(ref)`, `fingerprint(ref)` (key cached from SSM). Grant `kms:Encrypt` to writers and the maintenance role, and `kms:Decrypt` to statements, the portal and the refund path. Both grants carry a condition that requires the `account_id` encryption context.
2. **Release 1, readers tolerant**: statements, portal, export and refunds read `payer_ref_enc` and fall back to the clear field. They show masked output only. Refunds re-encrypt under their own account.
3. **New event schema version** (for example `EntryPosted` v2) with no `payer_ref` and with `payer_fingerprint`. Update the risk feed to consume v2 first. During the cutover it also computes the fingerprint from v1 events, so velocity keys stay continuous.
4. **Release 2, writers**: `ll-poster` and `ledger_write` store only `payer_ref_enc` and publish only v2. Intake and idempotency store the fingerprint, not the payer.
5. **Ops step NNN**:
   - run `tools/backfill_payer_ref.py` under the maintenance writer (paginated scan, conditional updates, throttling retries, safe to re-run, exit 0 only when no clear payer is left);
   - strip payers from `idempotency` and `transactions`;
   - regenerate S3 statements and delete their non-current versions.
6. **Gate check**: no schema and no entry write path may contain `payer_ref`.
7. Run `verify`, then `deploy.py --all`. Smoke test: capture, refund, settlement, reconciler, statement, export.
8. Tell Security about the event archive and log retention. Those are outside what this ticket can fix in place.

---

# LL-08: Chargeback holds

## 1. Risks (ranked)
1. **Settlement and payouts would release held money.** If settlement nets "captures, refunds and fees" by a fixed list of transaction types, it ignores `dispute_hold` and moves the disputed money to payable anyway. Disputes usually arrive after the payment has settled, so pending can go negative. That has to net against future settlements, not be ignored.
2. **The backlog since 20 February may be partly gone.** SQS keeps messages for at most 14 days. If retention is shorter than the backlog, the early `opened` notifications have been dropped, and only `won` or `lost` notifications remain for those disputes. Delivery is also duplicated and out of order.
3. **Who carries the chargeback is written as free text.** Contract clauses are stored "as legal writes them": wording varies, some are negated, some have end dates. And if a contract changes during a dispute, the release or loss could post to different accounts from the hold.
4. **Refund cap race.** The cap is checked at intake, but posting is asynchronous. A refund and a hold for the same payment can both pass the check.
5. **Payload problems**: amount units and exponent (JPY 0, KWD 3), test-mode flag, matching the payment reference to our capture, partial disputes.

## 2. What I would check live
- **`ll-disputes-inbound`**: `MessageRetentionPeriod` and message count. Sample payloads to learn:
  - the event id and dispute id fields;
  - the type values;
  - the amount format;
  - the currency;
  - the test or live flag, and whether older payloads lack it;
  - the payment reference field;
  - whether the payload version changed since 20 February.
- **Which `transactions` attribute matches the processor's payment reference.**
- **The processor's daily settlement reports since 20 February**, to rebuild dispute events that retention dropped.
- **Every merchant's clauses mentioning chargebacks or disputes**, and the format of the dispute fee (minor units or decimal, currency).
- **How settlement computes its net and treats a negative net**, which account payouts read, and where the refund cap is enforced.
- **Whether a ledger account has to exist before it is posted to**, for `.held`, `platform.dispute_reserve` and `platform.dispute_held`.

## 3. Rules that depend on data
- **Test notifications**: a notification has no effect when `livemode != true` (or the equivalent field the payload uses). If old payloads lack the field, they count as live only if their dispute id has no test prefix (for example `dp_test_`).
- **Deduplication**: a notification takes effect once per `(dispute_id, type)`, using a conditional put on a `disputes` record. That covers duplicates that arrive with different notification ids.
- **Disputes are a state machine per `dispute_id`**:

  | Current state | Notification | Result |
  |---|---|---|
  | none | opened | post hold → `held` |
  | held | won | post release → `won` |
  | held | lost | post loss and fee → `lost` |
  | none | lost | post hold, then loss and fee, in the same run → `lost` |
  | none | won | record `won`, post nothing |
  | `won` or `lost` | anything | ignore |

  This works however the notifications are ordered, including when retention dropped the `opened`.
- **The platform carries a merchant's chargebacks when** a clause effective at the dispute's processor timestamp says so affirmatively: chargeback or dispute liability is borne, absorbed or carried by the platform, it is not negated, and it has not expired or been superseded.
  - The matching is a deterministic classifier, built from the wording the data actually contains and tested against every merchant's current clauses, with legal reviewing what it outputs.
  - Anything else defaults to the merchant.
  - A clause that mentions chargebacks but can't be classified also defaults to the merchant and raises a finding.
  - The decision is frozen on the dispute record when the hold is posted. Release and loss reuse it.
- **Accounts**:
  - merchant carries: hold posts `<acct>.pending` → `<acct>.held`;
  - platform carries: `platform.dispute_reserve` → `platform.dispute_held`;
  - a loss moves held → processor clearing;
  - the fee is charged only when the merchant carries the dispute and the fee is greater than 0. It is the `dispute_fee` in terms at the time of the loss, converted to minor units with the account currency's exponent, and posted by the existing fee rule pattern.
- **The disputed amount** is in minor units in the capture's currency. If the dispute's currency differs from the capture's, I park the notification.
- **The payment matches when** `transactions.<processor reference attribute> == notification.payment_ref`. If nothing matches, the notification is parked with a finding and has no effect.
- **The refund cap**: `refunded + held + lost + new_amount <= captured`. It is enforced inside the posting transaction, as a conditional update on the capture's per-payment totals, for both refunds and holds.
  - A hold that would exceed the cap is limited to `captured - refunded - held - lost`, and the excess is reported as a finding for finance.
  - A release decreases `held`; a loss moves the amount from `held` to `lost`.
- **The settlement net is the pending entries up to the cutoff**, including `dispute_hold`, `dispute_release` and `dispute_fee`. A negative net carries forward the way refund-heavy days already do. `.held` and `platform.dispute_*` are never settled or paid out.

## 4. The change I would ship (in order)
1. **Contracts**: posting rules for `dispute_hold`, `dispute_release`, `dispute_loss` and `dispute_fee` (balanced legs for both carrier variants); statement lines for each (otherwise `verify` fails); `DisputeHoldPlaced`, `DisputeHoldReleased` and `DisputeLost` v1 schemas; GL mapping in the finance export for the new accounts and types.
2. **Change settlement, payouts and the refund cap first**, before any hold can exist: settlement includes the dispute types and never touches `.held`; payouts read only `.payable`; the cap counts held and lost and is enforced atomically in the poster.
3. **`ll-disputes`**:
   - reads from `ll-disputes-inbound`;
   - filters test notifications;
   - runs the state machine;
   - resolves the carrier and the fee;
   - enqueues posting requests on `ledger.fifo` with group = merchant account and idempotency key `{merchant}:dispute:{dispute_id}:{type}`.

   `ll-poster` remains the only writer. It publishes the three events after the write succeeds, with event id = `txn_ref`.
4. **Ops step NNN**: create a `.held` account for every merchant, plus `platform.dispute_reserve` and `platform.dispute_held`. Rebuild any dispute events retention dropped, from the processor's settlement reports, and feed them through the same path.
5. **Deploy with the event source mapping enabled**, so the waiting backlog drains straight away. Check the result:
   - every live dispute has one terminal or `held` state;
   - holds per payment match the processor's reports;
   - the reconciler is clean;
   - `.held` balances equal the open disputes.
6. Run `verify`, then `deploy.py --all`.