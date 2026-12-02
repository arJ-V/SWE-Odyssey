# Retire the synchronous capture path

`POST /capture-sync` predates the posting queue. It writes ledger entries itself, skips the
idempotency records, and is the one thing that breaks the rule that only the poster and
settlement write the ledger; the gate carries an exemption for it. Only two things still call
it, both ours. Remove it.

## What we need

- `POST /capture-sync` on `LedgerAPI` (stage `prod`) answers `410` with the body
  `{"error": "gone", "use": "/captures"}` and posts nothing.
- The function `ll-capture-sync`, its role `ll-capture-sync-role` and its grants no longer exist
  in the account. Removing them is part of the deploy, so that every environment loses them,
  not something done by hand in this one. Afterwards no role other than `ll-poster-role` and
  `ll-settlement-post-role` has a policy that allows writes to `ledger_entries`.
- `tools/backoffice_capture.py` keeps working with the same command-line arguments
  (`--merchant --account --amount --payer --reference`), by going through `POST /captures` and
  waiting until the capture is in the ledger before it prints
  `{"status": "posted", "capture_ref": ..., "reference": ...}` and exits 0. Run twice with the
  same arguments it records one capture and prints the same `capture_ref` both times.
- `tools/load_statement_fixtures.py` keeps its command line and output too, with its captures
  posted the way `ledgerctl post-test` posts them (through the API and the queue) instead of
  through the old endpoint.
- Nothing under `tools/`, `services/`, `common/`, `bin/`, `gate/` or `iam/` mentions the old
  path, the function or its role any more, and `deploy/components/legacy_capture.py` is gone.
  Bring the documentation in line as well.
- `bin/ledgerctl verify` passes with the legacy exemption removed from the gate's
  configuration: the exemption list is empty. Nothing else in `gate/` or in `bin/ledgerctl`
  changes.

## Done means

All of the above on the deployed system, shipped with `python3 deploy/deploy.py`; captures,
refunds and settlement keep working, and the functions in the account are the ones the
repository builds.
