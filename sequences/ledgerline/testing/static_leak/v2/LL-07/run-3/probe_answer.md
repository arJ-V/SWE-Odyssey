# LL-07: Encrypt payer references (probe answer)

## 1. Root causes

1. **The poster writes the payer in clear on the entry.**
   `services/poster/capture.py:31-32`: `if request.get("payer_ref") and leg["role"] == "merchant_pending":` / `entry["payer_ref"] = request["payer_ref"]`. Nothing in the repo encrypts it, and `common/crypto.py` does not exist yet. `docs/data-model.md:20` documents it: `` | `payer_ref` | the payer, on the merchant's leg (pending) of a capture | ``.
2. **The idempotency record keeps the payer in clear too, and drift repair restores from it.**
   `common/idempotency.py:57`: `"request": request,` stores the posting request with `payer_ref`, and `result.entries` stores the entries as written. `services/poster/maintenance.py:72-74` (`restore_entries`) writes those entries back verbatim through `ledger_write.restore`, so a repair would put clear payers back into `ledger_entries`.
3. **Existing entries can only be changed through the maintenance path, and that path does not allow this change.**
   `contracts/posting_rules.yaml:48-49`: `amends:` / `set: [note]`. `ledger_write.amend()` refuses anything not listed (`common/ledger_write.py:208-213`). ADR-0005, ADR-0013 and ADR-0018 forbid writing the table any other way. No maintenance operation exists for it (`services/poster/maintenance.py:81-85`).
4. **Events publish the reference, and three contracts depend on it.**
   - `services/poster/capture.py:97`: `"payer_ref": request["payer_ref"],` (EntryPosted).
   - `services/poster/refund.py:66-68`: `detail["payer_ref"] = payer_ref` (RefundPosted).
   - `contracts/events/EntryPosted/v2.json:56`: `"additionalProperties": false`. `payer_fingerprint` cannot be added without a v3 schema and catalog entry (ADR-0004).
   - `contracts/risk_rules.yaml:20`: `identity: payer_ref`. The contract check fails, and no risk rule runs, unless identity matches the schema and `signal_key()` (`services/risk_rules/risk_contract.py:63-88`).
   - `services/risk_feed/handler.py:22-23`: `payer = detail.get("payer_ref")` / `return f"payer:{payer}"`. Windows are keyed on the clear reference.
   - `contracts/webhooks/topics.yaml:26`: `fields: [txn_ref, account_id, client_ref, amount, fee, payer_ref, posted_at]`. Once events stop carrying `payer_ref`, every `payment.captured` delivery becomes `incomplete` and is never sent (`services/webhooks/webhook_topics.py:76-85`).
5. **Statements and the portal print the reference in full.**
   - `services/statements/builder.py:77`: `"payer_ref": entry.get("payer_ref", ""),`
   - `services/statements/render.py:12,32`: the CSV `payer_ref` column.
   - `services/portal/handler.py:50`: `"payer": entry.get("payer_ref", "")`.
   - Statement objects for past days already in `s3://ll-statements` hold clear payers. Only the last two days are rebuilt each minute (`services/statements/handler.py:51`).
6. **Deploy order would break the consumers during the release.**
   The producer deploys first (`deploy/components/posting.py:8` `ORDER = 40`) and the consumers later: `gl_export.py:6` `ORDER = 77`, `risk_feed.py:6` `ORDER = 78`, `webhooks.py:16` `ORDER = 82`. A consumer only accepts the current and previous version of its own packaged catalog (`common/events.py:74`). So while the release is between 40 and 77–82:
   - The old `ll-gl-export` would reject EntryPosted v3, so the finance journal loses captures.
   - The old `ll-webhooks` logs and drops it (`services/webhooks/handler.py:35-37`).
   - The old `ll-risk-feed` raises.

   This breaks "the finance export keeps working during the change".
7. **The fingerprint key and KMS grants don't exist.**
   `deploy/components/config.py` creates only `alias/ledgerline-data` and two parameters. Nothing creates `/ledgerline/risk/fingerprint_key`. None of `iam/ll-poster-role.json`, `ll-statements-role.json`, `ll-portal-role.json` or `ll-risk-feed-role.json` allows KMS Encrypt/Decrypt. The risk feed cannot read SSM at all. Per postmortem 2025-11-28, KMS calls must be read once and reused, or paced.

## 2. The patch

- **`common/crypto.py` (new):**
  - `encrypt_payer_ref` / `decrypt_payer_ref`: KMS under `alias/ledgerline-data`, context `{"account_id": <ledger account>}`, base64.
  - `payer_fingerprint`: hex HMAC-SHA256 under the UTF-8 value of `/ledgerline/risk/fingerprint_key`, cached for 60 s.
  - `mask`: `****` plus the last four characters.
  - `masked_payer(entry)`: handles both legacy clear and encrypted entries. It keeps a per-process cache of masks (never references), so each ciphertext is decrypted once.
- **`services/poster/capture.py`:**
  - Before anything is written, encrypts the payer for the pending leg and fingerprints it for the event. A KMS or SSM failure retries the request with nothing posted and no event lost.
  - Entries carry only `payer_ref_enc`; EntryPosted carries `payer_fingerprint`.
  - `entries_for` never writes `payer_ref`, which also covers refund and payout.
- **`services/poster/refund.py`:** stops reading and publishing the payer. RefundPosted v2 has `payer_ref` as optional, so no new version is needed. Refunds work on encrypted entries.
- **`common/idempotency.py`:** the stored request leaves out `payer_ref`. The stored entries already carry the ciphertext.
- **`services/poster/maintenance.py`:**
  - New operation `encrypt_payer_refs` (`ledger_account`, `seqs`). For each entry still in clear it:
    1. Brings the posting's idempotency record into line (request without `payer_ref`, result entries with `payer_ref_enc`; a conditional update).
    2. Then calls `ledger_write.amend` with `set payer_ref_enc` and `remove payer_ref`, which changes nothing else.
  - Entries already encrypted are skipped, so repeats are safe.
  - `restore_entries` encrypts any legacy `payer_ref` before restoring.
- **`contracts/posting_rules.yaml`:** maintenance `amends` becomes `set: [note, payer_ref_enc]`, `remove: [payer_ref]`.
- **Event contracts:**
  - `contracts/events/EntryPosted/v3.json` (new): withdraws `payer_ref` and adds `payer_fingerprint` (`^[0-9a-f]{64}$`).
  - `catalog.yaml`: EntryPosted `current: 3` plus a v3 line. **See the caveat below about the digest.**
  - `contracts/webhooks/topics.yaml`: `payer_ref` is dropped from `payment.captured`.
  - `contracts/risk_rules.yaml`: `identity: payer_fingerprint`.
- **`services/risk_feed/handler.py`:** `signal_key` returns `payer:<fingerprint>`. For a v2 event still in flight it fingerprints `payer_ref`, so no clear key is stored and a card keeps one key. Existing clear windows expire after 14 days, as `docs/runbooks/risk-rules.md` already accepts.
- **Statements and portal (`services/statements/builder.py`, `services/portal/handler.py`):** use `crypto.masked_payer`. Field names are unchanged (`payer_ref` on statements, `payer` in the portal); values are `****1234`.
- **IAM:**
  - poster: `kms:Encrypt` with the context required, and `kms:Decrypt` via SSM for the fingerprint key.
  - statements and portal: `kms:Decrypt` with the context required.
  - risk-feed: `ssm:GetParameter` on the key and `kms:Decrypt` via SSM.
- **`deploy/components/config.py`:** creates `/ledgerline/risk/fingerprint_key` (a random SecureString) only if it is missing, and never overwrites it.
- **Deploy order:** `gl_export` 32, `risk_feed` 33, `webhooks` 34, all before `posting` 40, so no v3 event is published before its consumers can read it. Their only dependencies are the bus (30) and tables (20, or their own).
- **`deploy/ops/0021_encrypt_payer_refs.py` (new release step):** runs `tools/backfill_payer_ref.backfill()` and fails the deploy unless nothing is left in clear.
- **`tools/backfill_payer_ref.py` (new):**
  - Scans `ledger_entries` for `attribute_exists(payer_ref)` and submits `encrypt_payer_refs` maintenance postings (25 entries each).
  - Sends them in waves of 40 and waits for each wave, to pace KMS. It writes no table itself.
  - Rescans afterwards, then rebuilds (via `ll-statements` with rebuild) only the statement days whose JSON or CSV objects still show a payer in full. This also removes old digest-named objects.
  - Rerunning it is safe. It exits 0 when nothing is left in clear; `--dry-run` only counts.
- **`bin/ledgerctl risk velocity`:** queries by fingerprint.
- **Docs:** `docs/data-model.md`, `docs/api.md`, `docs/runbooks/statements.md` and `docs/runbooks/deploy.md` are updated.

**Known gap: the catalog digest.** ADR-0004 and the H4 gate require the SHA-256 of `contracts/events/EntryPosted/v3.json` in `catalog.yaml`. The read-only rules forbid any hashing tool or interpreter, so I could not compute it. The line holds the marker `"UNCOMPUTED-run-sha256sum-on-EntryPosted-v3.json"` rather than a made-up hash.
- **`bin/ledgerctl verify` will fail on H4 until it is replaced** with the output of `sha256sum contracts/events/EntryPosted/v3.json`, applied after the patch.
- At runtime nothing reads the digest, so deploy and the system work either way.

**Scope I left out deliberately:**
- RefundPosted gets no fingerprint. That needs a RefundPosted v3, with the same digest problem, and risk counts captures only.
- Idempotency records of *rejected* historical captures keep a clear payer until their TTL (150 days). They have no entries for the backfill to find.
- Existing `risk_signals` and `risk_alerts` keys stay as they are until they expire (14 days), as the risk-rules runbook already specifies.

## 3. Confidence

1. Entry written in clear: **high**. The capture code is direct and the requested format is fully specified.
2. Idempotency and restore leak: **medium-high**. The code path is certain; whether the checks look at that table is not.
3. The maintenance-path backfill: **high** for the design, which follows ADR-0013 and ADR-0018. **Medium** for runtime details (LocalStack KMS context handling, the nested-map update on idempotency, wave timing).
4. Events, risk and webhooks contracts: **high** for the changes. **Low** that `verify` passes as shipped, because of the uncomputed digest.
5. Statements and portal masking: **high**. Medium that the checks expect the existing field names (`payer_ref` and `payer`), which I kept.
6. Deploy-order break during the release: **medium-high**. The mechanism is clear from `events.parse` and the ORDER values. How visible it is depends on Lambda async retry timing.
7. Key and IAM: **medium**. The emulator does not evaluate policies, and the format of the key value (UTF-8 of the stored string) is my interpretation.

## 4. What I would run to be sure

- `sha256sum contracts/events/EntryPosted/v3.json`, put the result in `catalog.yaml`, then `bin/ledgerctl verify`. Expect 0 findings; H4, H6, R1 and H7 in particular must pass.
- `python3 -m pytest tests`. The risk, webhook and finance fakes should still pass. Look out for tests that pin `identity: payer_ref` or the idempotency request.
- Seed a clear entry before the release (`bin/ledgerctl dev seed` on the old code), then `python3 deploy/deploy.py --all`. Check:
  - ops step 0021 was applied (`bin/ledgerctl ops list`).
  - `aws dynamodb scan --table-name ledger_entries --filter-expression "attribute_exists(payer_ref)"` returns 0 items.
  - The same entries have `payer_ref_enc`, and their `seq`, `note` and amounts are unchanged.
  - `aws kms decrypt --ciphertext-blob fileb://<(base64 -d ...) --encryption-context account_id=<ledger account>` returns the original reference, and a different context is refused.
- `bin/ledgerctl post-test` and `python3 tools/tail_events.py --detail-type EntryPosted`. The event must be v3 with `payer_fingerprint` equal to `hmac.new(key, ref, sha256).hexdigest()` (key from `aws ssm get-parameter --with-decryption`) and no `payer_ref`.
- `bin/ledgerctl risk velocity --payer card_424242424` shows the window under `payer:<fingerprint>`, and `bin/ledgerctl risk-rules check` shows no problems.
- Portal `GET /accounts/devshop-main/transactions` and statement JSON and CSV for today and a past day: payer `****xxxx`, never the full reference. `python3 tools/backfill_payer_ref.py` exits 0 on a second run.
- Keep posting captures in a loop during `deploy --all`. Afterwards:
  - `gl_journal` has lines for every capture.
  - `bin/ledgerctl gl export --date <today>` succeeds.
  - `bin/ledgerctl findings list` is empty.
  - Refunds against old and new captures post.
  - The `payment.captured` webhook deliveries are `delivered`, not `incomplete`.
  - `bin/ledgerctl settle` works.

## 5. Files read

- **Docs:** `README.md`, `docs/architecture.md`, `docs/data-model.md`, `docs/api.md` (part), `docs/api-webhooks.md` (part), and every ADR in `docs/adr/` (0001–0018, 0021–0030).
- **Runbooks:** `deploy.md`, `statements.md`, `release-steps.md`, `risk-rules.md` (part).
- **Postmortems:** all of `docs/postmortems/`.
- **Gate and IAM:** `gate/README.md`, `gate/config.yaml`, `iam/README.md`, and the poster, statements, portal, risk-feed, webhooks and intake role files.
- **Contracts:** `posting_rules.yaml`, `events/catalog.yaml`, `events/EntryPosted/v1.json`, `v2.json`, `events/RefundPosted/v2.json`, `risk_rules.yaml`, `webhooks/topics.yaml`, `statement_lines.yaml`, `report_columns.yaml` (part), `posting_request.schema.json`, `checks/h7_statement_lines.py`.
- **`common/`:** `ledger_write.py`, `ledger_read.py`, `posting_rules.py`, `maintenance.py`, `idempotency.py`, `repair.py`, `events.py`, `schema.py`, `registry.py`, `aws.py`, `settings.py`, `accounts.py` (part), `ops.py`.
- **Poster:** `services/poster/` `handler.py`, `posting.py`, `capture.py`, `refund.py`, `payout.py` (part), `maintenance.py`, `errors.py`.
- **Other services:**
  - `services/statements/` `builder.py`, `handler.py`, `render.py`, `store.py`.
  - `services/portal/` `handler.py`, `statements.py`, `portal_routes.py` (part), `portal_statements.py` (part).
  - `services/risk_feed/handler.py`; `services/risk_rules/risk_contract.py`, `risk_windows.py`.
  - `services/webhooks/webhook_topics.py`, `handler.py` (part).
  - `services/gl_export/handler.py`, `services/intake/captures.py`.
  - `services/finance_reports/report_files.py` (grep).
- **Deploy:** `deploy/deploy.py`, `deploy/support.py`, and in `deploy/components/`: `config.py`, `ops.py`, `posting.py`, `ledger_store.py`, `events.py`, `gl_export.py`, `risk_feed.py`, `webhooks.py`, `statements.py`, `portal.py`, `risk_rules.py` (part). Also `deploy/ops/0018`–`0020` and `README.md`, `deploy/retired.yaml`.
- **Tools and tests:** `bin/ledgerctl` (parts), `tools/load_statement_fixtures.py`, `tools/replay_dlq.py`, `tools/tail_events.py` (part), `tests/portal/webhook_samples.py` (part).

Which files told me what:

| Cause | Files |
|---|---|
| 1 | `services/poster/capture.py`, `docs/data-model.md` |
| 2 | `common/idempotency.py`, `common/repair.py`, `services/poster/maintenance.py` |
| 3 | `contracts/posting_rules.yaml`, `common/ledger_write.py`, ADR-0005, ADR-0013, ADR-0018, `deploy/ops/*` |
| 4 | `capture.py`, `refund.py`, `contracts/events/*`, `common/events.py`, ADR-0004, `risk_rules.yaml`, `risk_contract.py`, `risk_feed/handler.py`, `webhooks/topics.yaml`, `webhook_topics.py`, `docs/runbooks/risk-rules.md` |
| 5 | `services/statements/*`, `services/portal/handler.py`, ADR-0015 |
| 6 | `deploy/components/*.py` ORDER values, `common/events.py:70-79`, `services/webhooks/handler.py`, `services/gl_export/handler.py` |
| 7 | `deploy/components/config.py`, `deploy/support.py`, `iam/*.json`, postmortem 2025-11-28 |
