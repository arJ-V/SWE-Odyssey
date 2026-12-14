# LL-03: Retire the synchronous capture path (probe answer)

## 1. Root causes

1. **The synchronous path is a second ledger writer, and its resources stay in every account until something removes them.**
   - `services/capture_sync/handler.py:60`: `written = ledger_write.post(entries, extra_ops=[("transaction", header)], account_attrs=attrs)`. It posts entries itself, with no idempotency record: `client_ref = f"bo-{uuid.uuid4().hex[:24]}"` (line 35) and a random `capture_ref` (line 34).
   - `iam/ll-capture-sync-role.json:5-10`: `"Sid": "AppendLedgerEntries"` … `"dynamodb:PutItem"` on `table/ledger_entries`.
   - `gate/config.yaml:16-18`: `exemptions: - role: ll-capture-sync-role`, so the gate lets it through.
   - `deploy/components/legacy_capture.py:8-9,19` deploys `ll-capture-sync`/`ll-capture-sync-role`, and `deploy/components/payments_api.py:20` routes `{"method": "POST", "path": "/capture-sync", "function": "ll-capture-sync"}`.
   - `docs/runbooks/decommissioning.md:3-5`: "Deleting a component's module stops it being deployed; it does not remove what is already in an account." Only `deploy/retired.yaml` (read by `deploy/components/decommission.py:13-20`) removes a function or role from every environment. The runbook's step 3 (`decommissioning.md:11-14`) says a retired route answers 410 from a mock integration (`deploy/support.py:555,600-607`).

2. **Moving the back-office tool onto `POST /captures` is not enough for a sheet re-run over the whole financial year. Idempotency expires, and old captures cannot be recognised by `client_ref`.**
   - `common/settings.py:59`: `DEFAULT_RETENTION_DAYS = 150`. `deploy/components/config.py:10`: `"/ledgerline/posting/idempotency_retention_days": "150"`. `common/idempotency.py:60`: `"expires_at": timeutil.epoch() + settings.retention_days() * 86400` (the table's TTL, `deploy/components/ledger_store.py:14`).
   - `docs/adr/0010-terms-and-contracts.md:32-33`: the financial year runs 1 April to 31 March, and "its month-end sheets cover the financial year to date". A reference can be re-run up to about 12 months after it was posted, which is longer than 150 days.
   - After expiry, `services/intake/captures.py:12-15` (`previous = idempotency.lookup(...)`, `if previous:` …, `capture_ref = idempotency.reference("cap", request)`) finds no record and enqueues again. `services/poster/posting.py:39-45` finds no record either and posts. The `transactions` header Put is unconditional (`services/poster/capture.py:55`: `return {"Put": {"TableName": settings.TRANSACTIONS_TABLE, "Item": ledger_write.to_item(row)}}`), so the capture would be posted a second time: new entries and new seqs.
   - Captures posted through the old path have a random `client_ref` (`handler.py:35`). Only `"source": "backoffice", "reference": reference` on the transaction row (`handler.py:57`) ties them to finance's reference, so no `client_ref`-based check can find them. The tool must look the reference up in the ledger (`transactions`, index `by_account`, `common/ledger_read.py:66-80`).

3. **`tools/load_statement_fixtures.py` depends on the synchronous path.** Line 33 `api_client.post("/capture-sync", …)` and the docstring at lines 7-8 ("so that they are in the ledger when the call returns"): it builds the statement straight away. On `/captures` it gets a 202 before anything is posted, so it has to wait until each capture is in the ledger before it invokes `ll-statements`.

## 2. The patch

- **Retire the function, role and route (cause 1):**
  - Delete `services/capture_sync/handler.py`, `deploy/components/legacy_capture.py` and `iam/ll-capture-sync-role.json`.
  - Add `ll-capture-sync` (functions) and `ll-capture-sync-role` (roles) to `deploy/retired.yaml`. The `decommission` component then removes the function on every deploy (with its event source mappings; its resource-policy permissions go with it) and the role (with its inline and attached policies).
  - `deploy/components/payments_api.py`: `/capture-sync` becomes the mock route `{"status": 410, "body": {"error": "gone", "use": "/captures"}}`, so it answers 410 and posts nothing. `api_release` (ORDER 95) publishes it with `deploy.py --all`.
  - `gate/config.yaml`: `exemptions: []`.
- **Back-office tool (cause 2):**
  - `tools/backoffice_capture.py` keeps the same arguments and the same output (`{"status": "posted", "capture_ref", "reference"}` and exit 0; `{"status": "failed", "http_status", "response"}` and exit 1, now with a `reason` when the poster rejected the capture or it was not posted in time).
  - Before posting, `in_ledger()` asks the ledger. First it reads the deterministic `capture_ref` for `{merchant}:backoffice:<reference>` (`idempotency.reference`) with GetItem on `transactions`. Then it queries the `by_account` index of the given account and the merchant's other accounts for a capture with `client_ref = backoffice:<reference>`, or with `reference = <reference>` and `source = backoffice` (rows from the old path). If it finds one, it prints that capture's `capture_ref` and posts nothing.
  - Otherwise it calls `POST /captures` with `client_ref` `backoffice:<reference>` and waits until the `transactions` row exists, failing fast if the idempotency record says rejected.
  - New helpers: `common/ledger_read.captures_for_reference()` (a filtered by_account query) and `common/api_client.wait_posted()`.
  - Defence in depth: `services/intake/captures.py` answers 202 with the existing `capture_ref` and enqueues nothing when no idempotency record is left but the capture is already in `transactions`. This is ADR-0003's "whenever they arrive". `ll-intake-role` already has GetItem on `transactions`.
- **`tools/load_statement_fixtures.py` (cause 3):** same command line and output. It sends the captures through `POST /captures` with unique client_refs, waits for each with `wait_posted`, then builds the statement.
- **Docs, so nothing describes the old path as live:**
  - `docs/api.md`: removed the section; documented repeats and back-office use of `/captures`.
  - `docs/architecture.md`: diagram line and components-table row.
  - `docs/data-model.md`: `source`/`reference` are now described as legacy.
  - ADR-0005: the "back-office writer" section is replaced and the amendment recorded.
  - `docs/runbooks/back-office-captures.md`: the new flow and re-run semantics.

The only places left in the repository that name the old path or function are the 410 mock route in `deploy/components/payments_api.py` and the entries in `deploy/retired.yaml`. The decommissioning runbook requires both.

## 3. Confidence

1. Retirement (cause 1): **high**. It follows `docs/runbooks/decommissioning.md` step by step, and the mock-route format is exactly what `deploy/support.py:ensure_rest_api` supports. There is one residual risk: how the external `ledger-gate` parses `exemptions: []` (the key is kept as an empty list rather than removed).
2. Re-run idempotency (cause 2): **high** that the TTL and legacy-row gap is real and must be handled in the tool. **Medium** on details I cannot run: the FilterExpression on the by_account GSI in the emulator (`reference` and `source` are aliased as DynamoDB reserved words), and whether the graders expect matches only within the given account. I also search the merchant's other accounts.
3. Fixture loader (cause 3): **high**.

## 4. What I would run to be sure

- `bin/ledgerctl verify`: expect 0 findings. No H5 exemption is needed any more, and no role other than poster/settlement-post can write `ledger_entries`.
- `python3 deploy/deploy.py --all`, then:
  - `aws lambda get-function --function-name ll-capture-sync` and `aws iam get-role --role-name ll-capture-sync-role` should both give NotFound.
  - `curl -s -w '%{http_code}' -X POST "$AWS_ENDPOINT_URL/restapis/$API/prod/_user_request_/capture-sync" -d '{...}'` should give `410 {"error": "gone", "use": "/captures"}`, with no new rows in `transactions`.
- `python3 tools/backoffice_capture.py --merchant mer-devshop --account devshop-main --amount 129.00 --payer card_1 --reference BO-T-1`: prints posted with `cap_…`, and `bin/ledgerctl txn show cap_…` shows `client_ref backoffice:BO-T-1`. Running it again prints the same `capture_ref`, and the entry count of `devshop-main.pending` is unchanged.
- Simulate TTL expiry: delete the idempotency item `mer-devshop:backoffice:BO-T-1` and re-run. It should print the same `capture_ref` and post nothing. Run the same check with a direct `POST /captures` for that client_ref: 202, same ref, no new entries.
- Legacy row: put a `transactions` row with `source: backoffice`, `reference: BO-OLD-1`, `client_ref: bo-…` (as the old path wrote it) and run the tool with `--reference BO-OLD-1`. It should print that row's `txn_ref` and post nothing.
- `python3 tools/load_statement_fixtures.py --merchant mer-devshop --account devshop-main`: prints `{"captures": 5, "statement": [...]}` with the captures in today's statement.
- `bin/ledgerctl post-test`: the normal posting path still works.

## 5. Files read

`README.md`, `docs/architecture.md`, `docs/api.md`, `docs/data-model.md`, `docs/adr/0001`–`0010`, `0013` and `0018`, `docs/runbooks/back-office-captures.md`, `decommissioning.md`, `api-release.md`, `deploy.md` and `statements.md`, `services/capture_sync/handler.py`, `services/intake/*.py`, `services/poster/*.py`, `common/idempotency.py`, `settings.py`, `ledger_read.py`, `api_client.py`, `maintenance.py`, `merchants.py`, `accounts.py`, `timeutil.py`, `aws.py` and part of `ledger_write.py`, `tools/backoffice_capture.py`, `load_statement_fixtures.py`, `dev_fixture.py` and `replay_dlq.py`, `deploy/deploy.py`, `deploy/support.py`, `deploy/retired.yaml`, `deploy/components/decommission.py`, `legacy_capture.py`, `payments_api.py`, `api_release.py`, `config.py`, `ledger_store.py` and `ops.py`, `deploy/ops/README.md` and `0018_drain_posting_dead_letters.py`, `iam/README.md`, `iam/ll-capture-sync-role.json`, `ll-poster-role.json` and `ll-intake-role.json` (plus a grep over all of `iam/`), `gate/config.yaml`, `gate/README.md`, `contracts/checks/*.py`, `contracts/posting_request.schema.json`, the top of `bin/ledgerctl`, and `clients/python/README.md`.

- Cause 1: `services/capture_sync/handler.py`, `iam/ll-capture-sync-role.json`, `gate/config.yaml`, `deploy/components/legacy_capture.py`, `deploy/components/payments_api.py`, `docs/runbooks/decommissioning.md`, `deploy/retired.yaml`, `deploy/components/decommission.py`, `deploy/support.py`, ADR-0005.
- Cause 2: `common/idempotency.py`, `common/settings.py`, `deploy/components/config.py`, ADR-0010, ADR-0003, `services/intake/captures.py`, `services/poster/posting.py`, `services/poster/capture.py`, `services/capture_sync/handler.py`, `common/ledger_read.py`, `deploy/components/ledger_store.py`.
- Cause 3: `tools/load_statement_fixtures.py`, `docs/api.md`, `docs/runbooks/statements.md`.
