# Import formats

One file per version of the import file format: `v<N>.json` with `format_version`, the required
`columns` in order, and the `optional` columns that may follow them. A manifest's
`format_version` selects the format its file is read with.

A format exists when three things agree: its contract here, its entry in the importer's table
(`services/importer/formats.py`), and at least one sample file in `samples/imports/` whose
manifest names it. `feedctl verify` checks all three (`docs/adr/0004-import-manifest.md`).
