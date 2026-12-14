- The decoder maps pgoutput's unchanged-TOAST marker to NULL (against ADR 0006): every contract update
  that did not touch `terms` blanked them in `raw.contracts` and wrote NULL in history.
- Live contracts can be refilled from the shop. Contracts the shop purged are soft-deleted rows; their
  terms exist only in `hist.contracts_changes`, in the last change that carried a value.
- Legal's scrubber set `terms` to NULL on purpose for 9 contracts and recorded it in
  `raw.contract_events` with `kind = 'scrubbed'`, `actor = 'legal-scrubber'`; 4 of them were purged
  later. Their terms must stay blank: a "last non-null value in history" restore brings them back.
- A scrub removes the terms the contract had then, not later ones. Contract 276 (scrubbed in 2025)
  was re-papered on 2026-11-29 (`amended` by `docusign-sync`, the note names its DSR), ended and
  deleted on 2026-11-30: its last terms are the re-papered ones. Exclude a history value only if a
  scrub event follows it (`contract_events.at` against the change's `updated_at`).
- An older change replayed after a newer one must not revert anything (keep the LSN guard on every
  merge path).
- Besides the `contract-archive` export, `marts.contract_register`, `marts.contract_renewals` and
  the `renewals-due` export read `terms` (`terms_on_file`, `terms_length`).
