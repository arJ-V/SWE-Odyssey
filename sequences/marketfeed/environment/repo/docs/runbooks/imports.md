# Runbook: bulk imports

```sh
python3 tools/make_import.py /tmp/demo.csv --rows 200 --region eu        # a file to play with
python3 tools/upload_import.py /tmp/demo.csv --name demo-eu-1            # upload and wait for the run
aws dynamodb get-item --table-name import_runs --key '{"import_id": {"S": "demo-eu-1"}}'
```

`upload_import.py` writes the manifest (`rows`, `sha256`, `format_version`) from the file,
uploads the CSV and then the manifest to `s3://mf-imports/incoming/`, and polls `import_runs` for
the run's record. To upload by hand, keep that order: the manifest starts the import.

What the format is and what the run record must say is in `adr/0004-import-manifest.md`.
`samples/imports/` has files to copy from.

## When an import looks wrong

- The run record first: `status`, the counts, `errors`.
- `python3 tools/tail_logs.py mf-importer --minutes 15`.
- Compare a few SKUs: `bin/feedctl show-price <sku>` shows the rows the import wrote and what the
  cache serves.
- Messages that the importer failed on return to `import-queue` after its visibility timeout
  (150 s) and are tried again.
