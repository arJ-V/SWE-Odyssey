# LL-07: Encrypt payer references (probe answer)

**Known defect, stated first:** `contracts/events/catalog.yaml` needs the SHA-256 of the new
`contracts/events/EntryPosted/v3.json`. I could not compute it with the read-only commands I was
allowed (no `sha256sum`, no interpreters), so the patch records 64 zeros with a comment above the
line. Until someone runs `sha256sum contracts/events/EntryPosted/v3.json` and puts the result in that
line, `bin/ledgerctl verify` will fail `H4-event-catalog` on that one line. Nothing else in the patch
depends on it at runtime: deploy does not run verify, and `events.py` does not check digests.

## 1. Root causes

1. **The poster writes the payer in clear on the ledger entry.**
   `services/poster/capture.py:31-32`: `if request.get("payer_ref") and leg["role"] == "merchant_pending":` / `entry["payer_ref"] = request["payer_ref"]`.
   The idempotency record keeps clear copies too: the record's `request`
   (`common/idempotency.py:57`, `"request": request,`) and the entries in its `result`. The drift
   repair path would put a clear copy back from those records (`services/poster/maintenance.py:74`, `restored = ledger_write.restore(entries)`).
2. **The payer is published to everyone on `ledger-bus`.**
   - `services/poster/capture.py:97`: `"payer_ref": request["payer_ref"],` (EntryPosted).
   - `services/poster/refund.py:66-68`: `payer_ref = _payer_of(original)` … `detail["payer_ref"] = payer_ref` (RefundPosted).
   - The schemas allow it: `contracts/events/EntryPosted/v2.json:45` and `RefundPosted/v2.json:53` (`"payer_ref"`). v2 has `"additionalProperties": false`, so a `payer_fingerprint` field needs a new event version (ADR-0004).
3. **Risk's feed and its contract key on the clear reference.**
   - `services/risk_feed/handler.py:22`: `payer = detail.get("payer_ref")`.
   - `contracts/risk_rules.yaml:20`: `identity: payer_ref`.
   - `bin/ledgerctl:475`: `{":k": {"S": f"payer:{args.payer}"}}`.
   - The webhook contract copies the field to merchants: `contracts/webhooks/topics.yaml:26`, `fields: [... payer_ref, posted_at]`. If the field were taken off the event and left in the topic, every `payment.captured` delivery would be recorded as `incomplete` (docs/api-webhooks.md), and `webhooks check` would fail.
4. **Statements and the portal show the payer in clear.**
   - `services/statements/builder.py:77`: `"payer_ref": entry.get("payer_ref", ""),`.
   - `services/portal/handler.py:50`: `"payer": entry.get("payer_ref", "")})`.
   - Statement objects already stored in `s3://ll-statements` also contain the payer in clear.
5. **No way to change existing entries is declared, and nothing has the KMS permissions or the key.**
   - `contracts/posting_rules.yaml:49`: `set: [note]`. With only that, `ledger_write.amend()` refuses to set `payer_ref_enc` or remove `payer_ref`, and ADR-0005, ADR-0013 and ADR-0018 forbid any other writer.
   - No role can use `kms:Encrypt` or `kms:Decrypt` on the data key (`iam/ll-poster-role.json`, `ll-statements-role.json`, `ll-portal-role.json`).
   - Nothing creates `/ledgerline/risk/fingerprint_key` (`deploy/components/config.py:8-13`).
6. **The deploy order would break consumers during the release.** `deploy/components/posting.py:8` has `ORDER = 40`, so the poster would start publishing EntryPosted v3 before `gl_export` (77), `risk_feed` (78) and `webhooks` (82) have the new catalog. Until each of them is deployed, `events.parse` refuses v3 (`common/events.py:74`), so the finance export would lose journal lines for captures posted during the deploy.

## 2. The patch

- **`common/crypto.py` (new):**
  - `encrypt_payer_ref` / `decrypt_payer_ref`: KMS `Encrypt` / `Decrypt` under `alias/ledgerline-data` with context `{"account_id": <ledger account id>}`, stored as base64. Decrypted values are cached per process, because of the KMS throttling postmortem.
  - `payer_fingerprint`: hex HMAC-SHA256 of the reference, keyed with the UTF-8 bytes of the SSM value. The key is read through `settings.parameter(max_age=300)`.
  - `mask`: `****` plus the last four characters, or `****` alone for references of four characters or fewer.
  - `shown_payer`: decrypts and masks. It also masks entries still in clear, so statements and the portal work before and after the backfill.
  - `at_rest`: replaces a clear reference with its ciphertext.
- **`common/settings.py`:** adds `FINGERPRINT_KEY_PARAMETER`.
- **`services/poster/capture.py`:** the pending leg gets `payer_ref_enc`. EntryPosted carries `payer_fingerprint` and no `payer_ref`. The fingerprint is computed before the ledger write, so a missing key fails before anything is posted.
- **`services/poster/refund.py`:** removes `_payer_of`, so RefundPosted no longer carries a payer. It stays v2, where `payer_ref` was already optional.
- **`common/idempotency.py`:**
  - Records keep the request without `payer_ref` (`kept()`). Their result entries are written already encrypted.
  - `encrypt_payer(key, encrypt)` rewrites an older record's `request` and `result` with a conditional `UpdateItem`. The poster role already has `UpdateItem` on that table.
- **`services/poster/maintenance.py`:**
  - New operation `encrypt_payer_refs`. For `ledger_account` + `seqs` it does `amend("maintenance", …, set {payer_ref_enc}, remove [payer_ref])`, which changes nothing else on the entry and skips entries already encrypted. For `records` it calls `idempotency.encrypt_payer`.
  - A request holds at most 25 items, and each payer is encrypted once per request.
  - `restore_entries` passes entries through `crypto.at_rest`, so a restore can never bring back a clear payer.
- **`contracts/posting_rules.yaml`:** the maintenance rule now `set: [note, payer_ref_enc]`, `remove: [payer_ref]`.
- **`contracts/events/EntryPosted/v3.json` (new):** v2 without `payer_ref`, plus an optional `payer_fingerprint` (`^[0-9a-f]{64}$`). In `catalog.yaml`, `current: 3`; the digest still has to be filled in (see the top).
- **`contracts/risk_rules.yaml`:** `identity: payer_fingerprint`. **`services/risk_feed/handler.py`:** `signal_key` keys on `payer_fingerprint`, with the `payer:` prefix kept. The `risk_contract` check is satisfied. **`bin/ledgerctl risk velocity --payer`:** fingerprints the reference before querying.
- **`contracts/webhooks/topics.yaml`:** `payment.captured` no longer has `payer_ref`.
- **`services/statements/builder.py`, `services/portal/handler.py`:** show `crypto.shown_payer(entry)`. Field names are unchanged (`payer_ref` in statements, `payer` in the portal).
- **IAM:**
  - `ll-poster-role` gets `kms:Encrypt`, plus `kms:Decrypt` to read the SecureString fingerprint key.
  - `ll-statements-role` and `ll-portal-role` get `kms:Decrypt` (on `key/*`, the same form as `ll-webhooks-role`).
- **`deploy/components/config.py`:** creates `/ledgerline/risk/fingerprint_key` as a SecureString with a random value only if it is missing; `ensure_parameter` never overwrites it.
- **`deploy/components/posting.py`:** `ORDER = 85`, after every consumer of `ledger-bus` (consumers first, as ADR-0004 intends).
  - Until the poster is redeployed, entries stay in clear. Statements and the portal (55/60) already mask them.
  - The new risk feed does not count the old v2 events for those few minutes. `runbooks/risk-rules.md` already accepts undercounting across such a change.
- **`deploy/ops/0021_encrypt_payer_refs.py` (new release step, ADR-0013):**
  - Runs the backfill tool and fails the deploy if any entry is still in clear.
  - Then rebuilds every statement day already stored in S3 by invoking `ll-statements` with `{"accounts":[a],"dates":[…],"rebuild":true}`, so no stored statement shows a payer in clear.
- **`tools/backfill_payer_ref.py` (new):** reads only.
  - Scans `ledger_entries` (`attribute_exists(payer_ref)`) and the idempotency records, and submits `encrypt_payer_refs` maintenance postings grouped by merchant account.
  - Works in waves of 8 postings of up to 25 items, waiting for each wave's idempotency records, because of the KMS postmortem.
  - Runs up to 3 passes to catch anything an old poster instance wrote meanwhile.
  - Exits 0 when nothing is left in clear. Re-runs use fresh client references, so they are safe.
- **Docs and tests:** ADR-0031, plus updates to `data-model.md`, `api.md`, `runbooks/statements.md` and the `annotate.py` docstring. New `tests/library/test_lib_crypto.py`, with a fake KMS that enforces the encryption context.

## 3. Confidence

1. **Payer at rest:** high. These are the only places entries get `payer_ref` (`grep`). Medium that the grader's environment holds no older variant of the attribute; I could not see the data, and the backfill only looks for `payer_ref`.
2. **Events:** high on the producer side. As stated at the top, `verify` fails H4 until the v3 digest is filled in.
3. **Risk feed:** high. The contract, the feed and the CLI agree, and `risk_contract.identity_problems()` is satisfied by v3. Medium on the key encoding: I fingerprint with the UTF-8 bytes of the SSM string, as `webhook_signing` does with its secrets. A grader that hex-decodes the key would disagree.
4. **Masking:** high for new reads. Medium-high that rebuilding every stored statement day in step 0021 is what is expected, rather than only the days the schedule rebuilds.
5. **Backfill through the writer:** high on the design (maintenance path, amends declared, poster-only writes, idempotent, paced). Medium on the release-step number 0021: I cannot see `ledgerctl ops list` for the target environment.
6. **Deploy order:** medium. Moving posting to 85 is safe as far as I can read (nothing deployed between 40 and 85 needs `ll-poster` or the queue at deploy time), but it is a judgment call.

## 4. What I would run to be sure

- `sha256sum contracts/events/EntryPosted/v3.json`, put the result in `catalog.yaml`, then `bin/ledgerctl verify`. Expect 0 findings; this confirms or refutes H4, H5, H6, R1 and H7.
- `python3 -m pytest tests`. The new crypto tests should pass, and so should `test_risk_contract`, `test_webhook_topics`, `test_webhook_deliveries` and `test_lib_events` (catalog files).
- Seed a few clear-text entries with the old code, then run `python3 deploy/deploy.py --all`. Expect step 0021 to log its waves, and `python3 tools/backfill_payer_ref.py` afterwards to exit 0 with `left_in_clear` all zero.
- Then check the following:
  - `aws dynamodb scan --table-name ledger_entries --filter-expression "attribute_exists(payer_ref)"` returns nothing.
  - For each entry with `payer_ref_enc`, `kms decrypt --encryption-context account_id=<ledger account>` returns the original reference, and fails with another account's context.
  - Apart from the payer attributes, each entry has the same attributes as before.
- `bin/ledgerctl post-test --payer card_424242424`, with `tools/tail_events.py --detail-type EntryPosted`. Expect `version: 3`, `payer_fingerprint == HMAC-SHA256(ssm value, "card_424242424")` and no `payer_ref`. Also check that the `risk_signals` key is `payer:<fingerprint>` and that `ledgerctl risk velocity --payer card_424242424` finds it.
- A refund of that capture should post and emit RefundPosted without a payer. Settlement (`ledgerctl settle`), the reconciler (no findings), `ledgerctl gl export --date …` and the finance reports should all still succeed.
- `ledgerctl statement --rebuild` and the portal's `/transactions` should show `****4242`. `aws s3 cp` of older statement objects should show no clear references.

## 5. Files read

`README.md`, `docs/architecture.md`, `docs/data-model.md`, `docs/api.md`, `docs/api-portal.md`, `docs/api-webhooks.md`;
ADRs 0001, 0003, 0004, 0005, 0006, 0008, 0013, 0015, 0016, 0018, 0021, 0030;
`docs/postmortems/README.md`, `2025-11-28-kms-throttling.md`, `2026-01-22-statements-permission.md`;
`docs/runbooks/deploy.md`, `release-steps.md`, `risk-rules.md`, `statements.md`; `gate/README.md`, `gate/config.yaml`;
`common/{aws,settings,events,schema,registry,yamlish (part),idempotency,ledger_write,ledger_read,maintenance,repair,posting_rules,accounts,ops}.py`;
`services/poster/{handler,posting,capture,refund,payout (part),maintenance,errors}.py`, `services/intake/{captures,queueing}.py`,
`services/statements/{builder,render,handler,store}.py`, `services/portal/handler.py`, `services/risk_feed/handler.py`,
`services/risk_rules/risk_contract.py`, `services/webhooks/webhook_topics.py` (part), `services/gl_export/handler.py` (part),
`services/finance_reports/report_files.py` (part), `services/payout_returns/annotate.py` (part);
`contracts/posting_rules.yaml`, `posting_request.schema.json`, `events/catalog.yaml`, `events/EntryPosted/v1.json`, `v2.json`,
`events/RefundPosted/v2.json`, `risk_rules.yaml`, `webhooks/topics.yaml`, `statement_lines.yaml`, `report_columns.yaml` (part), `checks/*.py`;
`deploy/deploy.py`, `deploy/support.py` (parts), `deploy/components/{config,posting,statements,portal,risk_feed,gl_export,ops,decommission (part)}.py`, ORDER of all components,
`deploy/ops/README.md`, `0018` (part), `0019`, `0020`, `deploy/retired.yaml`;
`iam/README.md`, `iam/ll-poster-role.json`, `ll-statements-role.json`, `ll-portal-role.json`, `ll-risk-feed-role.json`, `ll-webhooks-role.json`;
`bin/ledgerctl` (parts); `tools/{replay_dlq,load_statement_fixtures,dev_fixture (part),__init__}.py`;
tests: `library/test_lib_events.py` (part), `library/test_lib_helpers.py` (part), `risk/test_risk_contract.py`, `portal/webhook_samples.py` (part),
`portal/test_portal_lists.py` (part), `finance/finance_fakes.py` (part), plus grep hits across `tests/`.

Per cause, the files that told me:

1. `services/poster/capture.py`, `common/idempotency.py`, `common/repair.py`, `services/poster/maintenance.py`, `docs/data-model.md`.
2. `services/poster/capture.py`, `refund.py`, `contracts/events/*`, ADR-0004, `common/events.py`.
3. `services/risk_feed/handler.py`, `contracts/risk_rules.yaml`, `services/risk_rules/risk_contract.py`, `docs/runbooks/risk-rules.md`, `bin/ledgerctl`, `contracts/webhooks/topics.yaml`, `docs/api-webhooks.md`.
4. `services/statements/builder.py`, `services/portal/handler.py`, ADR-0015, `docs/runbooks/statements.md`.
5. `contracts/posting_rules.yaml`, `common/ledger_write.py`, ADR-0005/0013/0018, `deploy/ops/0019`/`0020`, `iam/*`, `deploy/components/config.py`, `deploy/support.py`, KMS postmortem.
6. `deploy/components/*.py` ORDER values, `common/events.py:70-79`, ADR-0004.
