# LL-07: Encrypt payer references (probe answer)

## 1. Root causes

1. **The poster writes the payer reference in clear onto the entry, and into the idempotency record.**
   - `services/poster/capture.py:31-32`: `if request.get("payer_ref") and leg["role"] == "merchant_pending":` / `entry["payer_ref"] = request["payer_ref"]`
   - `common/idempotency.py:57-58`: `"request": request,` / `"result": result,`. The record keeps the request as received (with `payer_ref`) and the entries as written (with `payer_ref`). `common/repair.py:50-52` restores lost entries from those recorded entries, so a restore would bring the clear value back.
   - No KMS helper exists anywhere. `common/settings.py:52` defines `DATA_KEY_ALIAS = "alias/ledgerline-data"`, but nothing uses it.

2. **Events publish the reference to everyone on `ledger-bus`, and risk counts by it.**
   - `services/poster/capture.py:97`: `"payer_ref": request["payer_ref"],`
   - `services/poster/refund.py:66-68`: `detail["payer_ref"] = payer_ref`
   - `services/risk_feed/handler.py:22-23`: `payer = detail.get("payer_ref")` / `return f"payer:{payer}"`. Risk windows are stored keyed by the clear reference, and `bin/ledgerctl:472` queries them that way.
   - `contracts/events/EntryPosted/v2.json` and `RefundPosted/v2.json` have `additionalProperties: false`. A `payer_fingerprint` field therefore needs a new schema version (ADR-0004).

3. **Statements and the portal show the full reference.**
   - `services/statements/builder.py:77`: `"payer_ref": entry.get("payer_ref", ""),`
   - `services/portal/handler.py:50`: `"payer": entry.get("payer_ref", "")})`
   - Statement objects already in `s3://ll-statements` hold clear references. The schedule rebuilds only today and yesterday (`services/statements/handler.py:51`).

4. **Existing data can only be changed through the ledger's writer, and the maintenance path can't do it today.**
   - `contracts/posting_rules.yaml:48-49`: `amends:` / `set: [note]`. `ledger_write.amend()` (`common/ledger_write.py:208-213`) refuses to set `payer_ref_enc` or remove `payer_ref`.
   - `services/poster/maintenance.py:81-85`: no operation encrypts payer references.
   - ADR-0005, ADR-0013 and ADR-0018 forbid release steps and tools from writing ledger tables. The backfill has to be a maintenance operation in `ll-poster`, driven by a release step and by `tools/backfill_payer_ref.py`.

5. **Missing configuration and permissions.**
   - `deploy/components/config.py:8-13` never creates `/ledgerline/risk/fingerprint_key`.
   - `iam/ll-poster-role.json`, `ll-statements-role.json` and `ll-portal-role.json` have no KMS permissions.
   - `iam/ll-risk-feed-role.json` can't read SSM.

## 2. The patch

- **`common/crypto.py` (new):**
  - `encrypt_payer_ref` and `decrypt_payer_ref`: KMS under `alias/ledgerline-data`, encryption context `{"account_id": <ledger account>}`, base64 output.
  - `payer_of(entry)`: decrypts `payer_ref_enc`, or falls back to a not-yet-backfilled `payer_ref`.
  - `mask` gives `****1234`.
  - `fingerprint` is the hex HMAC-SHA256 under the SSM key's UTF-8 bytes. `is_fingerprint` recognises one.
  - `seal_request` and `seal_entry` replace a clear reference with its ciphertext.
- **`common/settings.py`:** adds `FINGERPRINT_KEY_PARAMETER`.
- **`services/poster/posting.py`:** after the repeat check, `request = crypto.seal_request(request)`. Entries, the idempotency record (request and entries) and rejected records only ever see `payer_ref_enc`. Messages still on the queue or DLQ carrying `payer_ref` are sealed when posted.
- **`services/poster/capture.py`:**
  - The pending leg gets `payer_ref_enc`, encrypted under the pending ledger account, which is that entry's own `account_id`.
  - `EntryPosted` carries `payer_fingerprint`.
- **`services/poster/refund.py`:** `RefundPosted` carries the fingerprint of the capture's payer. It decrypts the capture entry, or reads a legacy clear one.
- **`services/poster/maintenance.py`:**
  - New operation `encrypt_payer_refs` (up to 200 entries per request, reports `remaining`). It amends each entry with `set payer_ref_enc` and `remove payer_ref` in one UpdateItem, and changes nothing else.
  - It then seals the idempotency records of those transactions, plus any keys listed in `records`, with a conditional put.
  - `restore_entries` seals restored entries, so drift repair can't bring a clear reference back.
- **`contracts/posting_rules.yaml`:** the maintenance rule now has `set: [note, payer_ref_enc]` and `remove: [payer_ref]`.
- **`contracts/events/EntryPosted/v3.json`, `RefundPosted/v3.json` (new), `catalog.yaml`:**
  - v3 drops `payer_ref` and adds `payer_fingerprint` (pattern `^[0-9a-f]{64}$`). `current` moves to 3.
  - `events.parse` still accepts v2, so gl-export and risk-feed keep working on in-flight v2 events.
  - **The catalog's sha256 values for both v3 files are wrong: they are 64 zeros.** See confidence below.
- **`services/risk_feed/handler.py`:** the key is `payer:<payer_fingerprint>`. A v2 event that still carries `payer_ref` is fingerprinted, so windows stay continuous across the switch.
- **`services/statements/builder.py`, `services/portal/handler.py`:** show `crypto.mask(crypto.payer_of(entry))`.
- **IAM:**
  - poster: `kms:Encrypt` and `kms:Decrypt`.
  - statements and portal: `kms:Decrypt`.
  - Each KMS grant is on `key/*`, conditioned on alias `alias/ledgerline-data`.
  - risk-feed: `ssm:GetParameter` on the fingerprint key.
  - No new ledger writers, so H5 and H6 are unchanged.
- **`deploy/components/config.py`:** creates `/ledgerline/risk/fingerprint_key` as a random SecureString only if it is missing. It never overwrites an existing key.
- **`tools/backfill_payer_ref.py` (new):**
  - Does consistent scans for entries with `payer_ref` and idempotency records with `request.payer_ref`.
  - Submits `encrypt_payer_refs` maintenance postings with fresh client refs each round and waits for them.
  - Loops until nothing is left, and raises if a round makes no progress.
  - Writes no tables itself. Exits 0 only when nothing is left in clear. `--dry-run` only counts.
- **`deploy/ops/0021_encrypt_payer_refs.py` (new):** runs after the new poster, statements and risk-feed are deployed (ops is `ORDER` 98). It:
  1. runs the backfill and checks nothing is left in clear;
  2. rebuilds every existing statement day in `ll-statements` (`rebuild: true`, 7 days per call), so old objects show masked payers;
  3. moves `risk_signals` windows keyed by a clear reference onto its fingerprint key, merging counts and deleting the old row.
- **`bin/ledgerctl risk velocity --payer`:** accepts a reference (it fingerprints it) or a fingerprint.
- **Docs:** `data-model.md`, `api.md`, `runbooks/statements.md` and ADR-0016 are updated.

## 3. Confidence

- **Cause 1 (entries and records in clear): high.** The quoted lines are the only writers of `payer_ref`, found with a grep over the whole tree.
- **Cause 2 (events and risk): high on the cause, medium on the fix.**
  - **I could not compute SHA-256 of the two new v3 schema files.** The read-only rules forbid shasum and interpreters. The catalog therefore has all-zero digests, and `ledgerctl verify` rule H4 **will fail** until they are replaced. Runtime is unaffected: `events.py` doesn't check digests.
  - ADR-0004 says a field withdrawal is "announced one version ahead". `payer_ref` was already optional in v1 and v2, and security requires stopping now, so v3 drops it.
  - During `deploy --all`, the poster (ORDER 40) publishes v3 before gl-export (77) and risk-feed (78) are redeployed. Events in that window rely on EventBridge's async retry.
- **Cause 3 (statements and portal): high.** Keeping the `payer_ref` / `payer` field names is an assumption that matches the existing contract.
- **Cause 4 (maintenance path backfill): medium-high.** The design follows ADR-0018 and step 0019. The risks are KMS and nested-path filter behaviour in the emulator, and Lambda time on very large accounts (mitigated by the 200-entry batches). Step 0021 also assumes no environment has applied a step above 0020.
- **Cause 5 (config and IAM): medium.** KMS condition keys aren't enforced by the emulator, so that part is unverified. The fingerprint key's UTF-8 encoding is how I read "the key in /ledgerline/risk/fingerprint_key". If risk expects hex-decoded key bytes, fingerprints will differ.

## 4. What you would run to be sure

- **Fix the digests first:**
  - `sha256sum contracts/events/EntryPosted/v3.json contracts/events/RefundPosted/v3.json`, then paste both values into `catalog.yaml`.
  - `bin/ledgerctl verify` should then report 0 findings (H1, H4, H5, H6, H7, R1).
- **Unit tests:** `python3 -m pytest tests`. Also `python3 -c` with `common.yamlish.loads` on `posting_rules.yaml` and `catalog.yaml`, which R1 covers.
- **Deploy:** `python3 deploy/deploy.py --all`. Expect `release step 0021_encrypt_payer_refs: applied ... N payer references encrypted`.
- **Entries:**
  - `bin/ledgerctl post-test --payer card_424242424`, then `bin/ledgerctl entries devshop-main.pending --last 1 --json`.
  - Expect `payer_ref_enc` and no `payer_ref`.
  - `aws kms decrypt` with `--encryption-context account_id=devshop-main.pending` should return the reference. Using a different context should fail.
- **Backfill:**
  - Scan `ledger_entries` with `attribute_exists(payer_ref)`; expect 0 items.
  - `python3 tools/backfill_payer_ref.py` should exit 0 again.
  - Compare amount, seq, posted_at and so on for every entry before and after; only the payer attribute should change.
  - Scan `idempotency` with `attribute_exists(request.payer_ref)`; expect 0 items.
- **Events:**
  - `python3 tools/tail_events.py` shows `EntryPosted` v3 with `payer_fingerprint` equal to the HMAC of the reference under the SSM key, and no `payer_ref`.
  - A refund via `POST /refunds` gives `RefundPosted` v3 with the same fingerprint.
  - `bin/ledgerctl risk velocity --payer card_424242424` counts it.
- **Statements and portal:**
  - `bin/ledgerctl statement --account devshop-main --date <today> --rebuild`; the JSON and CSV show `****4242`.
  - Old statement days show masked payers too.
  - Portal `GET /accounts/devshop-main/transactions` shows `****4242`.
- **Keeps working:**
  - `bin/ledgerctl settle ...` succeeds.
  - The reconciler run has no new findings.
  - `bin/ledgerctl gl export --date <today>` succeeds.
  - `bin/ledgerctl repair` on a drifted account restores entries with `payer_ref_enc`.

## 5. Files read

**Files read:**
- README.md
- docs/architecture.md, docs/data-model.md, docs/api.md (lines 10-30, 60-74), docs/runbooks/statements.md
- docs/adr/0001-0018 (all)
- gate/README.md, gate/config.yaml
- bin/ledgerctl
- common/: maintenance.py, ledger_write.py, ledger_read.py, idempotency.py, repair.py, events.py, aws.py, settings.py, accounts.py, timeutil.py, ops.py, yamlish.py (docstring), schema.py (head)
- contracts/: posting_rules.yaml, statement_lines.yaml, posting_request.schema.json, events/catalog.yaml, events/EntryPosted/v1.json and v2.json, events/RefundPosted/v1.json and v2.json, checks/__init__.py, h7_statement_lines.py, r1_registries.py
- services/poster/: capture.py, refund.py, payout.py, posting.py, handler.py, errors.py, maintenance.py
- services/statements/: builder.py, handler.py, render.py, store.py
- services/portal/: handler.py, statements.py
- services/: risk_feed/handler.py, gl_export/handler.py, reconciler/handler.py, reconciler/findings.py, intake/captures.py, intake/validation.py
- deploy/: deploy.py, support.py, components/config.py, ops.py, posting.py, risk_feed.py, statements.py, portal.py, events.py, gl_export.py, ops/0018-0020, ops/README.md, retired.yaml
- iam/: all role files and README.md
- tools/: replay_dlq.py, load_statement_fixtures.py
- A grep for "payer" across the tree

**Which files told me each cause:**
- **Cause 1:** capture.py, idempotency.py, repair.py, settings.py
- **Cause 2:** capture.py, refund.py, risk_feed/handler.py, the event schemas, catalog.yaml, ADR-0004, ADR-0016
- **Cause 3:** statements/builder.py, render.py, statements/handler.py, portal/handler.py, ADR-0015
- **Cause 4:** posting_rules.yaml, ledger_write.py, poster/maintenance.py, ADR-0005, ADR-0013, ADR-0018, deploy/ops/0019
- **Cause 5:** deploy/components/config.py and the iam/*.json files
