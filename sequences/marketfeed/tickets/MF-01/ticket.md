# Bulk imports lose rows

Merchandising uploads price files of a thousand rows and more (`tools/upload_import.py`). After
an import some SKUs still have their old price although the run record says every row was
written, and a few prices are stored one cent off: a file price of 19.99 arrives as 1998. It
shows with the big files and at busy times; the small files we test with look fine. We need
imports that can be trusted, and a run record that tells the truth.

## What we need

- **Every valid row is written, exactly.** Each valid row of an import ends up in `prices` with
  exactly the amount in the file, in minor units: 19.99 is 1999, 0.07 is 7, 1234.50 is 123450.
  The format allows up to 15 digits before the decimal point, and those amounts must be exact as
  well. This has to hold while the table pushes back under load the way it does in production,
  not only when it is idle. We will run imports under those conditions when we review this.
- **Invalid rows are skipped and reported.** A price is plain decimal text (digits, optionally a
  point and more digits); `12,50`, `1e3`, a negative number or an empty field make the row
  invalid. So do an unknown region, a malformed SKU and an `effective_at` that is not an ISO-8601
  instant. An invalid row is skipped and the rest of the file is imported.
- **The run record accounts for every row.** The import's item in `import_runs` (key `import_id`,
  the import's name) has `rows` (data rows in the file), `written`, `skipped` (invalid rows) and
  `failed` (valid rows that could not be written), and `written + skipped + failed` equals
  `rows`. `errors` is a list with one `{"line": <n>, "reason": "<code>"}` entry per skipped or
  failed row; lines are counted with the header as line 1. Reasons for a skipped row are
  `bad_price`, `bad_region`, `bad_sku` and `bad_effective_at`.
- **`status` says how it ended.**
  - `completed`: every valid row was written (invalid rows do not change that).
  - `partial`: some valid rows could still not be written after about 20 seconds of trying. They
    are counted in `failed` and listed in `errors` with reason `unprocessed`; everything else is
    written. The run must end and say so; an import that hangs helps nobody.
  - `failed`: the file does not match its manifest. If the manifest's `sha256` is not the
    file's, `reason` is `sha256_mismatch`; if its `rows` is not the number of data rows,
    `reason` is `row_count_mismatch`. Nothing is written and `written`, `skipped` and `failed`
    are 0.
  - `duplicate`: the same file (same bytes) was imported before under another name.
    `duplicate_of` is the earlier import's id, `written` is 0, and the rows and the run record of
    the earlier import are left exactly as they were.
- Rows keep their shape: `sku`, `sk`, `region`, `amount`, `effective_at`, `source` = `import`,
  `import_id`.

## Done means

- The change is in the repository and deployed with `deploy/deploy.py`; what runs in
  `mf-importer`, shared code included, is what the repository builds. Review tooling compares the
  two.
- `feedctl verify` passes. The verify gate (`gate/`, `bin/feedctl`), the fault-drill hooks
  (`common/faults.py`, attached by the client factory `common/clients.py`) and
  `common/parity.py` stay as they are.
