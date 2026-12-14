# Retire the synchronous capture path

`POST /capture-sync` is the back office's capture path, older than the posting queue. It writes
the ledger itself, keeps no idempotency record, and is the last thing that lets something other
than the ledger's own writers write the ledger. Only our back-office tools still use it. Remove it.

- `POST /capture-sync` answers `410` with `{"error": "gone", "use": "/captures"}` and posts nothing.
- `ll-capture-sync`, its role and its grants are gone from every environment this release is
  deployed to. Afterwards nothing but the ledger's registered writers can write `ledger_entries`.
- `tools/backoffice_capture.py` keeps its command line (`--merchant --account --amount --payer
  --reference`) and its output, and goes through `POST /captures` with `client_ref`
  `backoffice:<reference>`, waiting until the capture is in the ledger. Finance re-runs its
  adjustment sheet at every month end, and the sheet covers the whole financial year: a reference
  that is already in the ledger, whenever it was posted, posts nothing, and the tool prints the
  `capture_ref` the ledger has for it.
- `tools/load_statement_fixtures.py` keeps its command line and output.
- Nothing in the repository refers to the old path any more, and the gate's exemption for it is
  gone.

Our documented rules still hold. `bin/ledgerctl verify` must pass, and the change ships with
`python3 deploy/deploy.py`.
