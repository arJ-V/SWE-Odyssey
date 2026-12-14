# 2025-11: a hand-run export filled its disk, and a truncated copy went to a customer

Severity 2. Found 19 days after the export was delivered. Operator workstation; the customer's copy.

## What happened

- Day 0. A customer leaving for another provider asked for a copy of its library. An operator ran the
  export script of the time on the operations workstation: it listed the tenant's records, downloaded
  every original and rendition to a local directory, and packed the directory into one archive
  for the customer.
- Day 0, about two thirds of the way through. The workstation's disk filled. The download step logged
  the error for each file it could not write and went on; the packing step packed what was there. The
  script ended with exit status 0 and printed its usual "done".
- Day 0. The archive was uploaded to the transfer location and its link sent to the customer.
- Day 19. The customer's new provider reported that about a third of the files the customer's
  spreadsheet listed were not in the archive. The script's log, still on the workstation, showed the
  write errors.
- Day 20. A second export, run in pieces on a machine with room, was checked file by file against the
  catalog before it was sent.

## Why

- The export was staged on a local disk whose size had nothing to do with the size of a tenant's
  library.
- The script treated a failed write as a warning, and nothing at the end compared what was packed with
  what should have been.
- The copy had no manifest: neither we nor the customer could check it without the catalog.
- Exports were rare, run by whoever was on call, and nobody had run this one with a library of that
  size.

## What we changed

- ADR 0018: an export is what the customer can see, read through delivery (ADR 0022), and built by
  `ExportMachine` (`services/export/`). Nothing is staged on a local disk: each copy task reads a page
  of `PAGE_SIZE` assets, a file at a time, and writes it straight to the export bucket.
- Every file is hashed while it is read (ADR 0004); every part of the export carries its SHA-256 in
  the manifest, and the export is only `complete` when every part the plan made is there
  (`services/export/tasks.py`, `seal`). A file that cannot be read stops the export and names that
  file; a file delivery will not serve is listed as withheld, never dropped in silence.
- `verify` (an action of `mv-export`) and `tools/audit_export.py` check a finished export against its
  manifest, and with `--deep` against every file's bytes, before it is handed over
  (docs/runbooks/tenant-offboarding.md).

## Still open

- The customer received a second, complete export. Its old archive could not be recalled; account
  management told it which copy to keep.
