# LL-03: Retire the synchronous capture path

## 1. Root causes

1. **A second ledger writer still exists and is still wired up.** `POST /capture-sync` is a Lambda proxy route to its own function, and that function writes `ledger_entries`, `balances` and `transactions` itself, under its own role.
   - `deploy/components/payments_api.py:20`: `{"method": "POST", "path": "/capture-sync", "function": "ll-capture-sync"},`
   - `services/capture_sync/handler.py:60`: `written = ledger_write.post(entries, extra_ops=[("transaction", header)], account_attrs=attrs)`. It keeps no idempotency record: `client_ref = f"bo-{uuid.uuid4().hex[:24]}"` (line 35) and `capture_ref = f"cap_{uuid.uuid4().hex[:20]}"` (line 34) are random on every call.
   - `deploy/components/legacy_capture.py:8-9,13`: `FUNCTION = "ll-capture-sync"`, `ROLE = "ll-capture-sync-role"`, `ensure_role(ROLE, ...)`.
   - `iam/ll-capture-sync-role.json:5-10`: `"Sid": "AppendLedgerEntries"` … `"dynamodb:PutItem"` on `table/ledger_entries`.
   - `gate/config.yaml:16-18`: `exemptions:` / `- role: ll-capture-sync-role` / `reason: back-office capture path, still used by the back office (ADR-0005)`.

2. **Deleting the component would not remove anything from an account.** The function and role would stay in every environment that already has them, and so would their grants (the inline policy, the API Gateway invoke permission). Removal has to go through `deploy/retired.yaml`, and the route has to become a 410 mock.
   - `docs/runbooks/decommissioning.md:3-4`: "Deleting a component's module stops it being deployed; it does not remove what is already in an account."
   - `docs/runbooks/decommissioning.md:12-14`: "A retired endpoint answers `410` from a mock integration rather than disappearing … `{"method": ..., "path": ..., "mock": {"status": 410, "body": {...}}}`".
   - `deploy/components/decommission.py:17-20` removes only what `deploy/retired.yaml` lists, and `deploy/retired.yaml:4-13` lists only `ll-ledger-export*`.
   - `deploy/support.py:551-557,600-607`: `ensure_rest_api` supports `"mock"` routes. Any route it is not given is deleted, which would make callers see 403 "Missing Authentication Token" rather than 410.

3. **Switching the tool to `POST /captures` alone would double-post finance's year-to-date re-runs.** API idempotency is kept for 150 days, but finance re-runs a sheet covering the whole financial year (1 April to 31 March). Older back-office captures have no idempotency record at all, and their `client_ref` is random.
   - `common/settings.py:59`: `DEFAULT_RETENTION_DAYS = 150`. `common/idempotency.py:60`: `"expires_at": timeutil.epoch() + settings.retention_days() * 86400`. `deploy/components/ledger_store.py:14`: `ensure_table("idempotency", "key", ttl="expires_at")`.
   - `docs/adr/0010-terms-and-contracts.md`: "Finance's financial year runs from 1 April to 31 March. … its month-end sheets cover the financial year to date."
   - After a record expires, `services/intake/captures.py:12-15` finds no `previous`, recomputes the same deterministic `capture_ref` and enqueues the request again. `services/poster/posting.py:38-42` finds no record, and `services/poster/capture.py:55,88-91` puts the entries and an unconditional `transactions` row again. The money moves twice.
   - Captures from the old path carry the case number only as `reference` on the transaction (`services/capture_sync/handler.py:57`: `"source": "backoffice", "reference": reference`). Their `client_ref` is `bo-<random>`, so `POST /captures` with `backoffice:<reference>` would never recognise them.
   - So the tool must look in the ledger (`transactions`) itself, for both the new `client_ref` form and the old `source`/`reference` form, before it posts.

4. **The tools assume a synchronous 200.** `POST /captures` answers 202 before anything is in the ledger, so both tools must wait for the poster.
   - `tools/backoffice_capture.py:33,40`: `api_client.post("/capture-sync", …)` / `if status != 200:`
   - `tools/load_statement_fixtures.py:33,40`: the same. The statement is built right after the loop (line 43), so the captures must be in the ledger first.

5. **References to the old path remain in the docs.**
   - `docs/architecture.md:6,29`, `docs/api.md:50-54`, `docs/adr/0005-append-only-ledger.md:15-20`, `docs/runbooks/back-office-captures.md:17` ("The tool goes through `POST /capture-sync`"), `docs/data-model.md:37`.

## 2. The patch

- **`deploy/components/payments_api.py`**: the `/capture-sync` route becomes a mock: `{"status": 410, "body": {"error": "gone", "use": "/captures"}}`. Nothing is invoked, so nothing is posted. `api_release` (ORDER 95) publishes it.
- **`deploy/components/legacy_capture.py`, `services/capture_sync/handler.py`, `iam/ll-capture-sync-role.json`**: deleted.
- **`deploy/retired.yaml`**: adds function `ll-capture-sync` and role `ll-capture-sync-role`. On every deploy, `decommission` (ORDER 80, after `payments_api` at 50 has moved the route off the function) deletes:
  - the function, with its resource policy, which removes the API Gateway invoke grant;
  - the role, with all its inline and attached policies (`support.remove_role`).

  `observability` (ORDER 90) then drops the function's alarms. Entries stay in the file, so environments that are offline today lose the resources later.
- **`gate/config.yaml`**: `exemptions: []`. Only `ll-poster-role` and `ll-settlement-post-role` can write `ledger_entries`; I checked every remaining `iam/*.json` that names that table, and the others are read-only.
- **`common/api_client.py`**: new `wait_posted(merchant_id, client_ref, txn_ref, seconds)`. It polls `transactions` for `txn_ref` and returns the row. It returns the poster's reason when the idempotency record says `rejected` (for example `merchant_not_onboarded`), or `"not_posted"` on timeout. The import inside the function keeps module import light.
- **`tools/backoffice_capture.py`**: same command line, same success output (`{"status": "posted", "capture_ref", "reference"}`).
  - First it looks for an existing capture: `transactions[idempotency.reference("cap", {merchant, "backoffice:<ref>"})]`, then a scan of the `by_account` index over the given account and the merchant's other accounts. A row matches when it is a capture of that merchant and either `client_ref == "backoffice:<ref>"` or `source == "backoffice" and reference == ref`. If it finds one, it prints that `capture_ref` and posts nothing.
  - Otherwise it calls `POST /captures` with `client_ref` `backoffice:<reference>`, expects 202, and waits with `wait_posted`.
  - Failures print `{"status": "failed", "http_status", "response"}` and exit 1, as before.
- **`tools/load_statement_fixtures.py`**: same command line and output. It posts through `/captures` with a unique `client_ref` per run (`fixture-<epoch>-<uuid8>-<n>`), waits for every capture, then invokes `ll-statements`.
- **Docs**:
  - architecture diagram and components table;
  - `api.md`: the section is removed, and `/captures` notes the back-office `client_ref`;
  - ADR-0005: the back-office writer section is replaced and the status amended;
  - the back-office runbook is rewritten, including the year-to-date re-run rule;
  - `data-model.md`: `source`/`reference` are now described as legacy rows.

  After the patch, `/capture-sync` appears only in the 410 mock route, and `ll-capture-sync` only in `deploy/retired.yaml`. Both are what the decommissioning runbook prescribes.

## 3. Confidence

1. Second writer: **high**. The code, the IAM policy, the gate exemption and ADR-0005 all say so.
2. Removal via `retired.yaml` plus the 410 mock: **high**. The decommissioning runbook and `support.ensure_rest_api` describe exactly this mechanism. One gap: I could not check the exact mock-integration response shape against the emulator.
3. Year-to-date re-runs after idempotency expiry: **high** that the problem is real (150-day retention against a financial year, unconditional `transactions` put, random `client_ref` on old rows). **Medium-high** on the fix: it relies on scanning `transactions` through `by_account`, which is projected ALL by default in `ensure_table`, so `source`/`reference`/`client_ref` are available.
4. Tools waiting for the poster: **high**.
5. Docs and the gate: **high** for the edits. **Medium** that `ledger-gate` accepts `exemptions: []`. I could not run the gate; I kept the key rather than deleting it.

The patch is hand-written. I could not run `git apply --check`, and the rules forbade re-reading the patch file. The architecture-diagram hunk depends on exact space counts, which I measured with grep before writing (62, 62, 51 and 66 leading spaces).

## 4. What I would run to be sure

- `git apply --check patch.diff`, then `bin/ledgerctl verify`. Expect 0 findings: no `H5-append-only` finding, and no complaint about the exemptions list.
- `python3 deploy/deploy.py --all`, then:
  - `aws lambda get-function --function-name ll-capture-sync` → `ResourceNotFoundException`;
  - `aws iam get-role --role-name ll-capture-sync-role` → `NoSuchEntity`;
  - `aws cloudwatch describe-alarms --alarm-name-prefix ll-alarm-ll-capture-sync` → empty.
- `curl -s -i -X POST "$AWS_ENDPOINT_URL/restapis/$API/prod/_user_request_/capture-sync" -d '{"merchant_id":"mer-devshop",...}'` → `410 {"error": "gone", "use": "/captures"}`. Then `bin/ledgerctl show-account devshop-main` shows no new entries.
- `python3 tools/backoffice_capture.py --merchant mer-devshop --account devshop-main --amount 129.00 --payer card_1 --reference BO-X`:
  - first run → `{"status":"posted","capture_ref":"cap_…","reference":"BO-X"}`, and `bin/ledgerctl txn show` shows `client_ref` `backoffice:BO-X`;
  - second run → same `capture_ref`, entry count unchanged;
  - delete the idempotency record `mer-devshop:backoffice:BO-X` (simulating TTL expiry) and run again → same `capture_ref`, no new entries.
- Seed a legacy back-office transaction (`source: backoffice`, `reference: BO-OLD`, `client_ref: bo-…`, `posted_at` ten months ago) and run the tool with `--reference BO-OLD` → prints that legacy `capture_ref`, posts nothing.
- Run the tool for a merchant that is not onboarded → `{"status":"failed",…,"error":"merchant_not_onboarded"}`, exit 1.
- `python3 tools/load_statement_fixtures.py --merchant mer-devshop --account devshop-main` → `{"captures": 5, "statement": [...json, ...csv]}`, with the statement including the five captures.
- `grep -rn "capture-sync\|capture_sync\|ll-capture-sync" .` → only `deploy/components/payments_api.py` (the 410 route) and `deploy/retired.yaml`.
- `python3 -m unittest discover -s tests` still passes. I did not read `tests/`.

## 5. Files read

README.md, docs/architecture.md, docs/api.md, docs/data-model.md, docs/adr/0003-idempotency.md, docs/adr/0005-append-only-ledger.md, docs/adr/0006-sequence-allocation.md, docs/adr/0007-api-releases.md, docs/adr/0009-posted-at.md, docs/adr/0010-terms-and-contracts.md, docs/adr/0013-release-steps.md, docs/runbooks/decommissioning.md, docs/runbooks/back-office-captures.md, docs/runbooks/api-release.md, docs/runbooks/deploy.md, docs/runbooks/posting-queue.md, docs/runbooks/statements.md (excerpt), gate/README.md, gate/config.yaml, iam/README.md, iam/ll-capture-sync-role.json, iam/ll-poster-role.json, iam/ll-settlement-post-role.json, iam/ll-finance-reports-role.json, iam/ll-payout-returns-role.json, iam/ll-portal-role.json, iam/ll-reconciler-role.json, iam/ll-settlement-compute-role.json, iam/ll-statements-role.json, services/capture_sync/handler.py, services/intake/{handler,captures,refunds,validation,queueing}.py, services/poster/{handler,posting,capture}.py, common/{idempotency,settings,ledger_read,ledger_write,api_client,merchants,aws,timeutil}.py, common/money.py (excerpt), contracts/posting_request.schema.json, contracts/currencies.yaml, contracts/checks/{__init__,r1_registries}.py, deploy/deploy.py, deploy/support.py, deploy/retired.yaml, deploy/components/{legacy_capture,payments_api,decommission,api_release,ops,observability,ledger_store}.py, deploy/ops/README.md, bin/ledgerctl (verify, post-test, txn commands), tools/{backoffice_capture,load_statement_fixtures,dev_fixture,replay_dlq,__init__}.py, tools/dev_fixture.yaml.

Per cause:
1. services/capture_sync/handler.py, deploy/components/legacy_capture.py, deploy/components/payments_api.py, iam/ll-capture-sync-role.json, gate/config.yaml, docs/adr/0005.
2. docs/runbooks/decommissioning.md, deploy/components/decommission.py, deploy/retired.yaml, deploy/support.py, deploy/components/observability.py.
3. common/settings.py, common/idempotency.py, deploy/components/ledger_store.py, services/intake/captures.py, services/poster/{posting,capture}.py, docs/adr/0010, docs/runbooks/posting-queue.md, services/capture_sync/handler.py.
4. tools/backoffice_capture.py, tools/load_statement_fixtures.py, docs/api.md, bin/ledgerctl (wait_posted pattern).
5. grep over the tree; docs/architecture.md, docs/api.md, docs/adr/0005, docs/runbooks/back-office-captures.md, docs/data-model.md.
