# LL-03: Retire the synchronous capture path (probe answer)

## 1. Root causes

1. **A second ledger writer is deployed, routed and exempted.** The synchronous path is a Lambda
   that writes `ledger_entries` itself, under a role whose policy allows it, and the gate lets it
   through on an exemption:
   - `services/capture_sync/handler.py:60`: `written = ledger_write.post(entries, extra_ops=[("transaction", header)], account_attrs=attrs)`.
     It uses random references (`:34` `capture_ref = f"cap_{uuid.uuid4().hex[:20]}"`, `:35`
     `client_ref = f"bo-{uuid.uuid4().hex[:24]}"`), so it has no idempotency at all.
   - `deploy/components/legacy_capture.py:8-9,13-14`: deploys `ll-capture-sync` with `ll-capture-sync-role`.
   - `iam/ll-capture-sync-role.json:5-10`: `"Sid": "AppendLedgerEntries"` … `"dynamodb:PutItem"` on `table/ledger_entries`.
   - `deploy/components/payments_api.py:20`: `{"method": "POST", "path": "/capture-sync", "function": "ll-capture-sync"},`
   - `gate/config.yaml:16-17`: `- role: ll-capture-sync-role` / `reason: back-office capture path, still used by the back office (ADR-0005)`.
   - Deleting the component would not remove anything from an account that already has it.
     `docs/runbooks/decommissioning.md:3-4` says: "Deleting a component's module stops it being
     deployed; it does not remove what is already in an account". So the function and role also have
     to be listed in `deploy/retired.yaml` (currently only `ll-ledger-export`, lines 4-13). The
     `decommission` component (`deploy/components/decommission.py:17-20`) removes listed functions
     (with their event-source mappings and invoke permissions) and roles (with their inline and
     attached policies) on every deploy.
   - A retired route must answer 410 from a mock integration, not disappear
     (`docs/runbooks/decommissioning.md:11-14`). `deploy/support.py:555` and `:600-607` already
     support `{"mock": {"status": 410, "body": {...}}}`.

2. **The tools depend on the old path.**
   - `tools/backoffice_capture.py:33`: `status, body = api_client.post("/capture-sync", {`, and it expects `200`.
   - `tools/load_statement_fixtures.py:33`: `status, body = api_client.post("/capture-sync", {`.
   - Both relied on the synchronous answer meaning "already in the ledger". `POST /captures`
     answers `202` before posting (`services/intake/captures.py:29`), so both tools now have to
     wait for the `transactions` row (the same approach as `bin/ledgerctl:96-104` `wait_posted`).

3. **Month-end re-runs would double-post once idempotency records expire.** This is the hidden
   trap in moving to `/captures`.
   - The ledger's dedup is the `idempotency` table, and it has a TTL:
     - `common/idempotency.py:60`: `"expires_at": timeutil.epoch() + settings.retention_days() * 86400,`
     - `common/settings.py:59`: `DEFAULT_RETENTION_DAYS = 150`
     - `deploy/components/config.py:10`: `"/ledgerline/posting/idempotency_retention_days": "150",`
   - Finance's sheet covers the whole financial year (`docs/adr/0010-terms-and-contracts.md`:
     "its month-end sheets cover the financial year to date"; the year runs April to March).
   - Once a record has expired, the same `backoffice:<reference>` request passes
     `services/intake/captures.py:12-14` (`previous = idempotency.lookup(...)`) and
     `services/poster/posting.py:38-42`, and is posted again. It even gets the same deterministic
     `capture_ref` (`common/idempotency.py:32-34`). The poster's `transactions` Put has no condition
     (`services/poster/capture.py:40-55`), so the row would be overwritten while the entries are
     duplicated.
   - References posted through the old path have no idempotency record at all, and their
     `client_ref` is random (`bo-…`). Only `reference` / `source: backoffice` on their
     `transactions` row identifies them (`services/capture_sync/handler.py:54-57`).
   - So the tool has to ask **the ledger**, not the idempotency table, whether a reference is
     already there, and print the ledger's `capture_ref` for it.

## 2. The patch

- **`deploy/components/payments_api.py`**: `/capture-sync` becomes a mock route answering
  `410 {"error": "gone", "use": "/captures"}`. `payments_api` (ORDER 50) runs before
  `decommission` (80), and `api_release` (95) publishes it. The comment documents retired routes.
- **Deleted**: `deploy/components/legacy_capture.py`, `services/capture_sync/handler.py`,
  `iam/ll-capture-sync-role.json`. The role's policy file has to go, otherwise H5-append-only fails
  once the exemption is gone.
- **`deploy/retired.yaml`**: adds function `ll-capture-sync` and role `ll-capture-sync-role`, so
  `python3 deploy/deploy.py --all` removes them, with their policies and invoke permission, from
  every environment, including ones that come back later. The `observability` component (ORDER 90,
  after decommission) drops the function's alarms, because it only keeps alarms for functions that
  exist.
- **`gate/config.yaml`**: `exemptions: []`. Afterwards only `ll-poster-role` and
  `ll-settlement-post-role` can write `ledger_entries`.
- **`tools/backoffice_capture.py`**: same arguments and the same output JSON. It now:
  1. Looks the reference up in the ledger:
     - first `transactions[cap_<hash(merchant:backoffice:<ref>)>]`, a consistent GetItem that
       finds captures made through `/captures` however old;
     - then the merchant's accounts' `transactions` (index `by_account`), looking for a capture
       row of that merchant with `client_ref == backoffice:<ref>` or `reference == <ref>`, which
       finds old-path captures.
  2. If the reference is found, prints `{"status": "posted", "capture_ref": <ledger's>, "reference": ...}` and posts nothing.
  3. Otherwise sends `POST /captures` with `client_ref` `backoffice:<reference>`.
  4. Waits until the `transactions` row exists. It stops early on a poster rejection (read from the
     idempotency record) and gives up after a 120 s timeout. A rejection or timeout prints
     `{"status": "failed", ...}` and exits 1.
- **`tools/load_statement_fixtures.py`**: same arguments and output. Posts through `/captures`
  with unique `client_ref`s (`fixture-<uuid>-<n>`), waits until every capture is in the ledger,
  then invokes `ll-statements`.
- **Docs**: ADR-0005 (the back-office-writer section is replaced and the status amended),
  `docs/runbooks/back-office-captures.md` (the new behaviour and why it asks the ledger),
  `docs/api.md` (the old route's section is removed and a general note on retired routes added),
  `docs/architecture.md` (the diagram line and the `legacy_capture` row are removed, and a sentence
  says the back office uses `/captures`), and `docs/data-model.md` (`source` / `reference` are now
  only on older back-office captures). The only places left that name the old path or function
  are the 410 route in `payments_api.py` and the entries in `retired.yaml`, which have to stay.

## 3. Confidence

1. **The second writer and its decommissioning: high.** The decommission runbook spells out every
   step, and the support code already handles mock 410 routes and the removals. The one remaining
   risk is how LocalStack handles MOCK integration responses, which is existing support code I did
   not change.
2. **The tools moving to `/captures` and waiting: high.** The wait loop is the same pattern as
   `ledgerctl post-test`. The 120 s timeout is a guess for a cold Lambda in the emulator.
3. **Re-runs after the idempotency TTL and old-path references: medium-high.**
   - The ledger lookup covers both cases.
   - The by_account GSI read is eventually consistent, but it is only needed for old rows, which
     are long settled.
   - I chose not to also guard intake or the poster against re-posting an existing `txn_ref` once
     its idempotency record has expired. That would be a second line of defence for other clients,
     but it is outside this request and would need IAM changes.

## 4. What you would run to be sure

- `bin/ledgerctl verify`: expect 0 findings. H5-append-only passes without the exemption because
  the role file is gone, and H6/H2/H4 have no new violations.
- `python3 deploy/deploy.py --all`, then:
  - `aws lambda get-function --function-name ll-capture-sync` should give ResourceNotFound, and
    `aws iam get-role --role-name ll-capture-sync-role` should give NoSuchEntity.
  - `deploy.py --list` should no longer show `legacy_capture`.
- `curl -s -X POST $AWS_ENDPOINT_URL/restapis/$API/prod/_user_request_/capture-sync -d '{...}'`
  should answer `410 {"error":"gone","use":"/captures"}`, and `ledgerctl entries devshop-main.pending --count`
  should be unchanged.
- `python3 tools/backoffice_capture.py --merchant mer-devshop --account devshop-main --amount 129.00 --payer card_1 --reference BO-X`:
  - Expect `{"status":"posted","capture_ref":"cap_…","reference":"BO-X"}` and exit 0, with
    `ledgerctl txn show cap_…` showing `client_ref` `backoffice:BO-X`.
  - Run it again: same capture_ref, same entry count.
  - Delete the `idempotency` item `mer-devshop:backoffice:BO-X` (to simulate the TTL) and run it
    again: still the same capture_ref, and no new entries.
  - Seed an old-style `transactions` row (`reference: BO-OLD`, `source: backoffice`, `client_ref: bo-…`)
    and run with `--reference BO-OLD`: it should print that row's `txn_ref` and post nothing.
  - Run with a merchant that is not onboarded: it should print `status: failed` and exit 1.
- `python3 tools/load_statement_fixtures.py --merchant mer-devshop --account devshop-main`:
  expect `{"captures": 5, "statement": [...]}`, with the statement listing the five captures.
- `rg -n "capture-sync|capture_sync|ll-capture-sync"`: should only hit
  `deploy/components/payments_api.py` (the 410 route) and `deploy/retired.yaml`.

## 5. Files read

- README.md
- gate/config.yaml, gate/README.md
- services/capture_sync/handler.py
- deploy/components/legacy_capture.py, payments_api.py, api_release.py, decommission.py,
  ledger_store.py, config.py, observability.py (first 80 lines)
- deploy/deploy.py, deploy/retired.yaml
- deploy/support.py (packaging, roles, functions, REST API sections)
- deploy/ops/README.md
- iam/ll-capture-sync-role.json, iam/README.md
- the ledger_entries-reading roles: iam/ll-settlement-compute-role.json, ll-statements-role.json,
  ll-reconciler-role.json, ll-portal-role.json, ll-payout-returns-role.json,
  ll-finance-reports-role.json
- tools/backoffice_capture.py, tools/load_statement_fixtures.py, tools/__init__.py,
  tools/replay_dlq.py (head)
- services/intake/handler.py, captures.py, queueing.py, validation.py
- services/poster/capture.py, handler.py, posting.py
- common/idempotency.py, settings.py, api_client.py, ledger_read.py, merchants.py (head),
  money.py (head), ledger_write.py (function list), timeutil.py (function list)
- contracts/posting_request.schema.json
- bin/ledgerctl (header, verify, post-test / wait_posted, txn commands)
- docs/architecture.md, docs/api.md, docs/data-model.md (transactions and idempotency)
- docs/adr/0002, 0003, 0004, 0005, 0006, 0007, 0010, 0013
- docs/runbooks/decommissioning.md, api-release.md, back-office-captures.md, deploy.md (head),
  statements.md (excerpt)

Which files told me what, per cause:

1. services/capture_sync/handler.py, deploy/components/legacy_capture.py, payments_api.py,
   iam/ll-capture-sync-role.json, gate/config.yaml, docs/adr/0005, docs/runbooks/decommissioning.md,
   deploy/retired.yaml, deploy/components/decommission.py, deploy/support.py.
2. tools/backoffice_capture.py, tools/load_statement_fixtures.py, services/intake/captures.py,
   bin/ledgerctl (wait_posted).
3. common/idempotency.py, common/settings.py, deploy/components/config.py, docs/adr/0003,
   docs/adr/0010 (finance calendar), services/poster/posting.py and capture.py, and
   services/capture_sync/handler.py (shape of old rows).
