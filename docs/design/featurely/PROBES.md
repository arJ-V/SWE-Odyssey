# Platform probe results

Run 2026-12-04 on a build box in `python:3.12.8-slim-bookworm` with `--network none`, as `nobody`,
`TZ=America/Chicago`, duckdb 1.1.3 and pytz 2024.2 installed from downloaded wheels. Redis facts
(P10, P12, P13) and the rest are left for BUILD phase 1.

| ID | Result | Observed |
|---|---|---|
| P1 | holds | With `TZ=America/Chicago`, a new connection's `current_setting('TimeZone')` is `America/Chicago`. |
| P4 | holds | `ASOF JOIN` with one inequality works; a second inequality fails "Binder Error: Multiple ASOF JOIN inequalities"; `ASOF JOIN` drops the unmatched left row and `ASOF LEFT JOIN` keeps it with NULL. |
| P15 | holds | Without pytz, fetching a `TIMESTAMPTZ` fails "Required module 'pytz' failed to import"; with pytz it returns an aware datetime in the session zone (12:00 UTC came back as 06:00 America/Chicago). |
| P16 | holds | `COPY ... TO 'x.parquet'` works without pyarrow; a naive `TIMESTAMP` is written with `isAdjustedToUTC=0` and reads back as naive `TIMESTAMP`. |
| P17 | holds, with a condition | ICU is built into the 1.1.3 wheel: it reports loaded and installed, `SET TimeZone` and `TIMESTAMPTZ` work offline as `nobody`. **But only if `$HOME` exists.** With `HOME` pointing at a directory that does not exist, the ICU query fails "IO Error: Can't find the home directory ... Specify a home directory using the SET home_directory option". |

**New fact (P18, add to the design).** The compose platform's graders run as `nobody` with a fresh
home directory on every call. Every DuckDB connection the system or a grader opens must either
run with an existing `$HOME` or set `home_directory`; `featurely.offline.db.connect()` should set
it explicitly, and the grader harness should create the home directory it names.
