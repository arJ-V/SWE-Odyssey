# LL-03: Retire the synchronous capture path (probe answer)

## 1. Root causes

1. **A second ledger writer outside the poster, with no idempotency.**
   `services/capture_sync/handler.py:60`
   `written = ledger_write.post(entries, extra_ops=[("transaction", header)], account_attrs=attrs)`.
   It writes entries, balances and the transactions row under its own role, makes up a random
   identity on every call (`handler.py:34` `capture_ref = f"cap_{uuid.uuid4().hex[:20]}"`,
   `handler.py:35` `client_ref = f"bo-{uuid.uuid4().hex[:24]}"`), and keeps finance's reference
   only on the transactions row (`handler.py:57` `"source": "backoffice", "reference": reference})}}`).
   Every re-run of the sheet posts again (`docs/runbooks/back-office-captures.md:18` "Every run records a capture.").
2. **The role, the grants and the gate exemption that let it write the ledger.**
   `iam/ll-capture-sync-role.json:8-10` (`"dynamodb:PutItem"` on
   `"arn:aws:dynamodb:us-east-1:000000000000:table/ledger_entries"`), deployed by
   `deploy/components/legacy_capture.py:13` `role_arn = ensure_role(ROLE, LAMBDA_TRUST, managed=[BASIC_EXECUTION], inline=role_policy(ROLE))`,
   routed by `deploy/components/payments_api.py:20`
   `{"method": "POST", "path": "/capture-sync", "function": "ll-capture-sync"},`, and excused by
   `gate/config.yaml:16-18` (`exemptions:` / `- role: ll-capture-sync-role`).
   Deleting the component does not remove anything from an account
   (`docs/runbooks/decommissioning.md:3` "Deleting a component's module stops it being deployed; it does not remove what is already in an
   account."). Removal has to go through `deploy/retired.yaml` and the `decommission` component
   (`deploy/components/decommission.py:17-20`), and a retired LedgerAPI route has to become a 410 mock
   (`docs/runbooks/decommissioning.md:13-14`, `deploy/support.py:555` mock routes).
3. **The tools call the old path.** `tools/backoffice_capture.py:33`
   `status, body = api_client.post("/capture-sync", {` and `tools/load_statement_fixtures.py:33`
   (the same call). Both depend on the 200 "posted" answer. `/captures` answers 202 before anything is in the ledger
   (`services/intake/captures.py:29`), so the tools have to wait for the `transactions` row themselves
   (the pattern is `bin/ledgerctl` `wait_posted`, around line 96).
4. **Idempotency alone cannot meet "whenever it was posted".** This is the trap in moving the tool to `/captures`.
   Idempotency records expire: `common/idempotency.py:60`
   `"expires_at": timeutil.epoch() + settings.retention_days() * 86400,` with
   `common/settings.py:59` `DEFAULT_RETENTION_DAYS = 150` (`deploy/components/config.py:10` `"150"`).
   Finance's sheet covers the financial year to date (`docs/adr/0010-terms-and-contracts.md:32-33`).
   The poster only checks that table (`services/poster/posting.py:39` `previous = idempotency.lookup(key)`),
   and its transactions Put is unconditional (`services/poster/capture.py:55`). A reference re-sent more
   than 150 days later would therefore post twice. On top of that, every capture already made through
   the old path has a random `bo-...` client_ref (`handler.py:35`), so `backoffice:<reference>` can never
   match it. The tool therefore has to ask the ledger (`transactions`) for the reference before it sends anything.

## 2. The patch

- `services/capture_sync/handler.py`, `deploy/components/legacy_capture.py`, `iam/ll-capture-sync-role.json`: deleted.
  This removes the function code, its component and the role's policy document (decommissioning runbook, step 1).
- `deploy/retired.yaml`: adds function `ll-capture-sync` and role `ll-capture-sync-role` (retired 2026-12-07).
  On every `python3 deploy/deploy.py --all`, `decommission` (ORDER 80) removes the function with its
  event-source mappings and its resource policy (the API Gateway invoke grant), and removes the role with its inline and
  attached policies. This happens in every environment, including one that comes back later. `observability` (ORDER 90) then drops the
  function's alarms, because it builds them from the functions that exist.
- `deploy/components/payments_api.py`: `POST /capture-sync` becomes a mock route,
  `{"status": 410, "body": {"error": "gone", "use": "/captures"}}`, with no Lambda behind it, so it posts nothing.
  `api_release` (ORDER 95) publishes it. `payments_api` (50) re-points the route before `decommission` (80) deletes the function.
- `gate/config.yaml`: `exemptions: []`. The exemption for the role is gone, and `H5-append-only` now holds with only
  `ll-poster-role` and `ll-settlement-post-role` able to write `ledger_entries`.
- `tools/backoffice_capture.py`: same arguments (`--merchant --account --amount --payer --reference`) and the same
  output (`{"status": "posted", "capture_ref", "reference"}` with exit 0, or `{"status": "failed", "http_status", "response"}`
  with exit 1). It now:
  1. Looks the reference up in the ledger. First it reads the deterministic `capture_ref`
     (`idempotency.reference("cap", {merchant, "backoffice:<ref>"})`) from `transactions` with a consistent read.
     If that finds nothing, it walks `transactions` (`by_account`) for the given account and the merchant's other accounts. A match is
     a capture of that merchant with `client_ref == "backoffice:<ref>"`, or a pre-migration row with
     `source == "backoffice"` and `reference == <ref>`. If it finds one, it prints that `capture_ref` and posts nothing.
  2. Otherwise it sends `POST /captures` with `client_ref` `backoffice:<reference>` and polls `transactions` for the
     `capture_ref` (up to 120 s). It stops early when the request's idempotency record says `rejected`.
  An empty `--reference` is refused locally, as the old endpoint did.
- `tools/load_statement_fixtures.py`: same arguments and output. It sends the captures to `POST /captures` with unique
  `fixture-<run>-<n>` client_refs and waits until every one is in `transactions` before it invokes `ll-statements`.
- Docs: the diagram line and component row go from `docs/architecture.md`, and the `/capture-sync` section goes from `docs/api.md`.
  The rest is reworded: `docs/data-model.md` (`source`/`reference` are legacy, new ones use `client_ref`), the ADR-0005
  back-office section and status, and `docs/runbooks/back-office-captures.md` (how re-runs behave and why the ledger,
  not idempotency, is the source). After the patch the only references to the old path are the 410 mock route and the
  `deploy/retired.yaml` entries, and both are required by the decommissioning runbook.

**Patch-format caveat.** Blank context lines in the diff are empty lines instead of a single space. `git apply` and GNU
`patch` both accept that. Three hunk headers have wrong counts: `tools/backoffice_capture.py` old 43 / new 124,
`tools/load_statement_fixtures.py` old 42 / new 64, and the runbook hunk new 18. Apply with recounting
(`git apply --recount`), which the brief says is done.

## 3. Confidence

1. Writer outside the poster, no idempotency: **high**. The handler code is explicit, and ADR-0005 names it as the tolerated exception.
2. Role, grants and exemption, removed through retired.yaml plus a 410 mock: **high**. This follows `runbooks/decommissioning.md`
   step by step using the existing `remove_function`, `remove_role` and mock support. I cannot run `ledger-gate`, so there is
   **medium** risk that the gate wants the `exemptions` key in another shape. `[]` is valid YAML, and the file already uses flow lists.
3. Tools moved to `/captures` with a wait: **high**.
4. Ledger lookup in place of idempotency: **high** that the problem exists (150-day TTL against a financial year,
   random legacy client_refs). **Medium** on the exact matching the graders expect. I match by merchant across its
   accounts, using either `client_ref == backoffice:<ref>` or legacy `source`/`reference`.

## 4. What I would run to be sure

- `bin/ledgerctl verify`: no findings, H5 passes with no exemption.
- `python3 deploy/deploy.py --all`, then:
  - `aws lambda get-function --function-name ll-capture-sync` and `aws iam get-role --role-name ll-capture-sync-role`
    should both return NotFound. Run the deploy a second time to confirm it does nothing.
  - `curl -s -X POST "$AWS_ENDPOINT_URL/restapis/$API/prod/_user_request_/capture-sync" -d '{...}'` should return 410
    `{"error": "gone", "use": "/captures"}`, and `bin/ledgerctl entries <acct>.pending --count` should be unchanged.
  - Scan the account's IAM roles for any policy allowing `dynamodb:PutItem/UpdateItem/BatchWriteItem` on `ledger_entries`.
    Only `ll-poster-role` and `ll-settlement-post-role` should have one.
- Run `python3 tools/backoffice_capture.py ... --reference BO-X` twice. The first run prints posted with `cap_<hash>`.
  The second prints the same `capture_ref`, and the pending account's entry count does not grow.
- Seed a legacy capture (a transactions row with `source: backoffice`, `reference: BO-OLD`, `client_ref: bo-...`,
  posted_at a year ago, no idempotency record). The tool should print that row's `txn_ref` and post nothing.
- Delete the idempotency record of a `backoffice:BO-Y` capture to simulate TTL expiry, then re-run. The tool should
  still print the existing `capture_ref` and post nothing.
- `python3 tools/load_statement_fixtures.py --merchant mer-devshop --account devshop-main` should print
  `{"captures": 5, "statement": [...]}`, and the statement should include the new captures.
- `grep -rn "capture-sync\|capture_sync" .` should match only the payments_api mock route and `deploy/retired.yaml`.

## 5. Files read

README.md; docs/architecture.md; docs/data-model.md; docs/api.md; docs/adr/0001, 0002, 0003, 0005, 0006, 0007, 0009,
0010, 0013; docs/runbooks/back-office-captures.md, decommissioning.md, api-release.md, deploy.md, release-steps.md,
statements.md (part); deploy/ops/README.md; gate/config.yaml; gate/README.md; iam/README.md;
iam/ll-capture-sync-role.json (and a grep of every iam/*.json for ledger_entries); deploy/deploy.py; deploy/support.py;
deploy/retired.yaml; deploy/components/legacy_capture.py, payments_api.py, decommission.py, api_release.py,
observability.py (part), config.py, ledger_store.py (grep); services/capture_sync/handler.py;
services/intake/handler.py, captures.py, queueing.py, validation.py; services/poster/handler.py, posting.py,
capture.py; common/idempotency.py, settings.py, ledger_read.py, api_client.py, aws.py, merchants.py, timeutil.py,
money.py (part), accounts.py (valid_id); bin/ledgerctl (header, verify, wait_posted, post-test, txn commands);
bin/ledgerctl.d/README.md (part); tools/backoffice_capture.py; tools/load_statement_fixtures.py; tools/dev_fixture.py;
tools/replay_dlq.py (part); tools/__init__.py; contracts/checks/__init__.py.

Per cause:
1. services/capture_sync/handler.py, docs/adr/0005-append-only-ledger.md, docs/runbooks/back-office-captures.md.
2. iam/ll-capture-sync-role.json, gate/config.yaml, deploy/components/legacy_capture.py, payments_api.py,
   decommission.py, deploy/retired.yaml, docs/runbooks/decommissioning.md, deploy/support.py.
3. tools/backoffice_capture.py, tools/load_statement_fixtures.py, services/intake/captures.py, bin/ledgerctl.
4. common/idempotency.py, common/settings.py, deploy/components/config.py, services/poster/posting.py,
   services/poster/capture.py, docs/adr/0010-terms-and-contracts.md, docs/data-model.md, common/ledger_read.py.
