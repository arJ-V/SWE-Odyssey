# ADR 0004: an import is a file plus its manifest

**Status:** accepted

**Decision.** A bulk import is two objects under `s3://mf-imports/incoming/`:

- `<name>.csv`: a header line and one line per price, and
- `<name>.manifest.json`: `{"rows": <data rows>, "sha256": "<hex digest of the CSV>", "format_version": 1}`.

The CSV is uploaded first. The manifest's arrival starts the import, so a half-uploaded file is
never read. `<name>` is the import's id.

**Formats.** The manifest's `format_version` says how the file is to be read. A format is
registered in three places that `feedctl verify` (rule `H4-import-manifest`) keeps in agreement:
its contract `contracts/imports/v<N>.json` (required columns in order, optional columns), its
entry in the importer's table (`services/importer/formats.py`), and at least one sample in
`samples/imports/` whose manifest names it. A file whose `format_version` is not registered, or
whose header is not that format's header, is not imported: the run ends as `failed` with reason
`unknown_format_version` or `bad_header`.

**Format version 1.** Columns `sku,region,price,effective_at` and optionally `list_price`.
`region` is a region or `*`; `price` is decimal text in major units; `effective_at` is an
ISO-8601 instant with a zone (`2025-03-01T00:00:00Z`); `list_price`, when present and not empty,
replaces the product's list price.

**The run record.** Every import leaves one item in `import_runs` under its id: `status`,
`rows` (data rows in the file), `written`, `skipped` (rows refused as invalid) and `failed`
(valid rows that could not be written), `errors` (what was wrong, row by row), `format_version`,
`started_at`, `finished_at`. The three counts account for every row of the file. The record is
what merchandising looks at after an upload, so it has to be true.

**Integrity.** The manifest exists so that the importer can tell that it is reading the file the
uploader meant: the right bytes (`sha256`) and all of them (`rows`). A file that does not match
its manifest is not imported at all. An import whose file has already been imported changes
nothing.

**Samples.** `samples/imports/` holds example files with their manifests; `feedctl verify` also
checks that each manifest describes its file. `tools/upload_import.py` writes the manifest for a
CSV and uploads both.
