# Runbook: a new vendor feed

When a vendor starts sending a feed we have not read before (or we start reading one they already
send). The rules are ADR 0001 and ADR 0002; ducklint enforces what it can.

- **The files come first.** How each column writes time and "nothing" is learned from the vendor's files,
  all of them, not from the first rows of one file or from the vendor's notes; what is learned is
  declared, never assumed (`bin/dh drops`, `bin/dh sql --drops`).
- **A feed is a source** in the vendor's `_<vendor>__sources.yml`, under the drop root, read as text.
  Every column staging reads is declared with its kind, and its clock and sentinels where they apply; a
  clock or a sentinel kind the project lacks is added to `dh_clocks` or `dh_sentinels`.
- **One staging model per source**, `models/staging/<vendor>/stg_<vendor>__<entity>.sql`: it types and
  cleans, converts times only through `to_utc_ts()`, reads sentinel columns only through
  `clean_sentinel()`, and carries the drop metadata.
- **Every model says what one row is** (`meta.grain`) and proves it with its `dh_grain` test (ADR 0003).
- **Columns are documented** in the YAML of the model that exposes them.
- Nothing ships until `bin/ducklint check` and `bin/dh build` pass.
