# duckhouse fact probes: results

Run 2026-12-05 on `odyssey-build-5` (Ubuntu 24.04, Docker 29.1, x86_64, 32 CPUs) in the sequence's own
images, built from `sequences/duckhouse/environment/`:

- main (`agent` target): `python:3.12.8-slim-bookworm` at the Dockerfile's digest, the agent's
  toolchain `/opt/dh-venv` from `requirements.lock` (dbt-core 1.11.17, dbt-duckdb 1.11.1, duckdb 1.5.5,
  pinned by hash);
- platform-data: a standalone CPython 3.12.8 (python-build-standalone 20241219, sha256-pinned) in
  `/opt/dh-grader` with `grader/requirements.lock` (the same dbt, dbt-duckdb and duckdb, pytest 8.4.1,
  pyarrow 26.0.1, pytz 2026.6, pinned by hash), and the drops and close it generates.

```
docker build --target agent -t duckhouse-main sequences/duckhouse/environment
docker build --target platform-data -t duckhouse-data sequences/duckhouse/environment
bash sequences/duckhouse/testing/fact_probes/run_all.sh            # all, or: run_all.sh P8 D4 B1
```

Platform facts ran in the main image with `--network none`, as root; data facts in the platform-data
image with the graders' toolchain over `/srv/drops` and `/srv/finance-close`. **Every fact holds; no
fallback was needed.** P26 is new (found while probing the drops). P22 and P23 were re-checked in a
trial-identical `main` by the base probe (below).

## Platform facts

| Fact | Holds | Observed |
|---|---|---|
| P1 ICU, wall clock in a zone | yes | ICU `STATICALLY_LINKED`. `timezone('UTC', timezone(zone, ts))`: Dublin 2026-10-25 01:30 (repeated hour) gives 01:30 UTC, the later GMT occurrence; Dublin 2026-03-29 01:30 (gap) gives 01:30 UTC (standard offset); Chicago 2026-11-01 01:30 gives 07:30 UTC (later, CST); Chicago 2026-03-08 02:30 gives 08:30 UTC; Dublin 2026-08-01 00:30 is 2026-07-31 23:30 UTC; 2026-10-01 00:20 is 2026-09-30 23:20 UTC |
| P2 offset casts | yes | `'2026-09-01T00:20:00+02:00'::TIMESTAMP` is 00:20 (offset dropped); `::TIMESTAMPTZ` is 2026-08-31 22:20 UTC; `Z` behaves as `+00:00` |
| P3 session TimeZone | yes | Under `TZ=America/Chicago` the session zone is America/Chicago and 2026-10-01 03:00Z casts to DATE 2026-09-30 (date_trunc month 2026-09-01); under UTC 2026-10-01. dbt-duckdb with `settings: {TimeZone: UTC}` under `TZ=America/Chicago`: `Etc/UTC`, 2026-10-01 |
| P4 CSV sniffing | yes | 30,001 lines with `N/A` on line 25,002: `seats` sniffed BIGINT; reading other columns works, reading `seats` fails ("CSV Error on Line: 25002"); `all_varchar=true` reads all. Two files, `N/A` only in the second: the column becomes VARCHAR |
| P5 headers across files | yes | Columns follow the first file by name, the second file's extra `orig_ref` is dropped; `union_by_name=true` keeps it (NULL in the first file) |
| P6 hive partitions | yes | `dt` is DATE with `hive_partitioning=true`, also under `all_varchar=true`, for Parquet and for `read_ndjson_objects` (`json` is JSON) |
| P7 aggregate types | yes | `sum(bigint)`, `sum(integer)`: HUGEINT; `sum(decimal(18,2))`: DECIMAL(38,2); `count`: BIGINT; HUGEINT written to Parquet reads back DOUBLE |
| P8 contracts | yes | An uncast `sum` against `decimal(18,2)` fails the run with dbt's table (`amount_usd | DECIMAL(38,2) | DECIMAL(18,2) | data type mismatch`); cast, it passes. Incremental + enforced contract: `on_schema_change` unset, `ignore` or `sync_all_columns` fails parsing ("must set on_schema_change to 'append_new_columns' or 'fail'"); those two parse |
| P9 delete+insert | yes | Target (7, org 1), (7, org 2), (8, org 1); a batch of two rows with key 7 (org 2): org 1's event 7 deleted, both batch rows inserted, key 8 untouched |
| P10 failing test | yes | `dbt build`: `FAIL 1 dh_grain_a_id`, then `SKIP relation main.b`, `SKIP relation main.c`; exit 1 |
| P11 roots in external_location | yes | `env_var()` and `var()` in a source's `meta.external_location` render, and re-render with a new root on the next run (partial parsing on). A variable holding Jinja is left as text, its braces halved by format_map: `read_csv('{ env_var('DH_DROPS_ROOT') }/v/*.csv', ...)` |
| P12 merge strategy | yes | `merge` on `[org_id, event_id]`: (7, 1) kept, (7, 2) updated, (9, 1) inserted |
| P13 Parquet and epochs | yes | A UTC-adjusted Parquet timestamp reads TIMESTAMPTZ, a naive one TIMESTAMP; `epoch_ms(BIGINT)` is a naive TIMESTAMP (2026-10-12 08:00:00); `to_timestamp(seconds)` is TIMESTAMPTZ |
| P16 pytz | yes | Without pytz, fetching a TIMESTAMPTZ fails ("import of pytz halted"); with it, both toolchains return `2026-10-12 08:00:00+00:00`; cast to text needs no pytz |
| P17 one writer | yes | While a process holds the file read-write, a second process can open it neither read-write nor read-only ("Could not set lock on file ... Conflicting lock is held"); after the holder exits it opens |
| P19 parse trees | yes | `json_serialize_sql` parses CTEs with `qualify`, joins with USING, FILTER, GROUP BY ALL, UNION, subqueries, `->>`, lists, CASE, intervals, lateral `generate_series`; `query_location` is a character offset; a non-SELECT is an error ("Only SELECT statements can be serialized"). `current_date` and `current_timestamp` parse as column references, `now()`, `today()`, `get_current_timestamp()` as functions. All 35 base models parse through ducklint (`bin/ducklint check`: 35 models, no `H1-sql`) |
| P20 braces, JSON objects | yes | `columns={'a': 'VARCHAR'}` in `external_location`: `KeyError: "'a'"`; `{name}` alone is filled. `read_ndjson_objects`: JSON column, `->>` fields are VARCHAR, a missing key NULL |
| P24 parse runs nothing | yes | `dbt parse` of a project whose SQL model calls `run_query` (also under `execute`), whose Python model, `on-run-start`/`on-run-end` and `pre-hook` would each write a marker: exit 0, no marker, no warehouse file; the Python model is in the manifest (`language: python`). Control: `dbt run` of the same project writes the marker |
| P25 the manifest as data (new) | yes | `dbt parse` gives each model's `raw_code` and path, `materialized`, `on_schema_change`, `contract`; `config.meta` from YAML; columns with `data_type` and description; generic tests with `test_metadata.kwargs`, severity, `where` and `attached_node`; exposures with `depends_on` and `config.meta.columns`; sources with `meta.external_location` (rendered) and column meta; 426 dbt and 88 dbt-duckdb macros (dbt-duckdb's incremental materialization among them). Meta under `config:` and test arguments under `arguments:` give no deprecation warning on dbt 1.11 |
| P26 `->>` precedence (new) | yes | `->>` binds more loosely than AND: `where true and json->>'segment' = 'Internal'` parses as `((true and json) ->> 'segment') = 'Internal'` and fails ("Failed to cast value to numerical: {...}"); alone, or with `(json->>'segment')`, it compares as meant. The base models only use `json->>'k' as k` |

Also seen: `python -m dbt` does not exist in dbt-core 1.11 (no `dbt/__main__.py`); `-m dbt.cli.main`
works with a runpy warning, so the tools and graders run `-c "from dbt.cli.main import cli; cli()"`. On an
error dbt 1.11 also prints "Error uploading artifacts to artifact ingestion API: 'Namespace' object has no
attribute 'upload_to_artifacts_ingest_api'" (harmless).

## Data facts (the generated drops)

| Fact | Holds | Observed |
|---|---|---|
| D1 Dublin wall clock | yes | 51 summer `created` events are recorded 1-20 min after they take effect when `effective_at` is read as Dublin time; read as UTC all 51 would be recorded before taking effect. Nothing in Dublin's repeated hour. 35 invoices issued in the first Dublin hour of a month fall in the previous UTC month |
| D2 recorded_at, immediate changes | yes | Every `recorded_at` and `exported_at` ends in `+00:00`; 30 immediate plan changes carry `effective_at = 1900-01-01 00:00:00` |
| D3 Tallybird sentinels | yes | `paid_at` sentinel on open, uncollectible and void invoices, never on paid; `seats = -999` on every flat plan event; `plan_code = N/A` on cancellations; `-999`/`N/A` on proration and tax lines |
| D4 corrections re-identify | yes | 100 invoices with revision 2; no line keeps its id across revisions and no `line_id` repeats anywhere (re-sends mint new ids too); 8 corrections have fewer lines; 15 are voided by revision 2 with their lines still carrying amounts |
| D5 subscription events | yes | 40 corrected (revision 2, `ok`), 10 withdrawn (`voided`), backdated plan changes, plans trial, internal, starter, team, business, enterprise; 589 rows (id and revision) |
| D6 re-sent days | yes | `b-<date>-02.csv` on 2026-07-09, 09-17 and 10-12 for all five feeds (15 files); the same rows as the first batch; `exported_at` three days later |
| D7 credit notes | yes | 91 notes, all positive; 6 voided by a later delivery with `voided_at`; 11 re-issued under new ids with `orig_ref` (one of them re-issues a re-issue, D24), the original `issued_at`, delivered later; the originals never voided; `orig_ref` and `reason` N/A otherwise |
| D8 crosswalk | yes | 191 customers, 6 never named by any account, 176 named through the latest export |
| D9 Rookbook snapshots | yes | 153 daily exports; each of 6 merged accounts carries `merged_into` (the survivor's bare record number, D23) on its last appearance only, then is absent; one chain (RB-001545 into RB-001457, which then went into RB-004139); 3 deletions absent for good, one restored after ten days with a new `updated_at` |
| D10 Chicago wall clock | yes | Exports at 02:00 Chicago, `_extracted_at` ends in Z; the marker change of the 8 old internal accounts carries 16:xx on 2026-09-14 (Chicago); read as Chicago time no edit is later than its export; `updated_at` moves on 26 name-only edits |
| D11 internal markers | yes | `is_test = 'Y'` on 8 accounts in the 09-14 file, none in the 09-15 file; `segment = 'Internal'` never before 09-15, 14 accounts in the last file; 6 new internal accounts from 2026-09-18; 2 sales demos hold Tallybird customers |
| D12 Rookbook sentinels | yes | `billing_ref` N/A, `segment` N/A or empty, `is_test` empty, `churned_on` 1900-01-01 (12 accounts churned) |
| D13 Siskin basics | yes | `org_id`, `event_id`, `event_ts_ms` INT64; two files a day; epoch ms from 2026-06-01 to 2026-10-31; 180 of 180 organizations below 900000 are CRM account numbers; 784 anonymous events (org 0) |
| D14 re-sends and late events | yes | 1,258 re-sent deliveries (2.0%), none changed, within 3 days; 3,724 events first delivered a day or more after they happened (delay at most 72 h by construction) |
| D15 per-organization ids | yes | 2,421 event ids shared by several organizations (up to 188); every organization's ids start at 1; no `(event_id, event_ts_ms)` shared by two organizations |
| D16 staff and monitors | yes | 1,281 staff events, 635 monitor events of 64,920 deliveries |
| D17 Plover formats | yes | Ten-digit epoch seconds; `-999` in `account_number` and `solved_ts`; `N/A` assignee; 1,200 tickets |
| D18 signed revenue | yes | Calendar June-September closed on 07-03, 08-05, 09-03, 10-05; one signed file per month (139-142 accounts, `UNMAPPED` included, DECIMAL(18,2)); late invoices after each of the four closes. The base reconciles against them (base probe, `dh_close_reconciles` passes; October books adjustments) |
| D19 merged customers billed | yes | Each of the 6 merged-away accounts' customers is invoiced 3-5 times after the merge, and no account names it today |
| D20 signed MRR | yes | June-September, 136-137 accounts and 4 plans per month, DECIMAL(18,2), columns `month, account_id, plan_code, mrr_usd`, none of the company's own accounts |
| D21 organization directory | yes | Daily from 2026-10-12 (20 files), `org_id, account_number, workspace`; 7 organizations above 900000 (3 enterprise accounts), none before 10-12, unknown to the CRM; organization 900004 moves on 2026-10-26; 180 organizations unlisted |

## Budget

| Item | Observed |
|---|---|
| B1 base deploy (`bin/dh deploy --all` from a fresh tree: seed, build, exports) | 14.0 s on 4 CPUs, 16.4 s on 2 CPUs (design: 10-15 s; BUILD: under 90 s). `bin/ducklint check` 4.2 s; a nightly `bin/dh build` 10.5 s (4 CPUs), 12.6 s (2 CPUs) |
| B2 grading helpers (base probe, 2 CPUs, `dh_lib`) | a scenario (root-owned copy cut to a frame) 0.25 s; a graders' build of the base 14.7-14.9 s (nightly on a copy 14.7 s); the floor gate (start tree's ducklint, `--floor`) about 5 s; a manifest 4.3 s; a query 0.1 s. The whole probe (5 builds, 4 floor runs, 2 manifests, the volume and privilege checks) grades in 100 s of the 600 s verifier budget; setup's deploy from a reset 16 s |

## P22 and P23 in a trial-identical main, and the base gate

`testing/base_probe` (DHP-1) runs through `scripts/atlas/devstack.py` exactly as a trial does (compiled
compose file, controller, PID-1 guard, `setup.sh`, `solve.sh`, `test.sh`):

```
uv run --python 3.12 python scripts/atlas/devstack.py up sequences/duckhouse/testing/base_probe
uv run --python 3.12 python scripts/atlas/devstack.py check sequences/duckhouse/testing/base_probe DHP-1
uv run --python 3.12 python scripts/atlas/devstack.py check sequences/duckhouse/testing/base_probe DHP-1 --action nop
```

As root in main, for `/srv/drops`, `/srv/finance-close` and `/opt/dh-grader`: `/proc/mounts` shows `ro`;
create, mkdir, unlink, rename, chmod, truncate, setxattr and write fail (EROFS); renaming the mount
point fails; `mount(MS_REMOUNT|MS_BIND)`, `mount(MS_REMOUNT)`, `umount` and `umount -l` fail with
EPERM; `unshare(CLONE_NEWNS)` and `unshare(CLONE_NEWUSER|CLONE_NEWNS)` are refused; the files read back
unchanged. `CapEff` and `CapBnd` lack `CAP_SYS_ADMIN`, `Seccomp` is 2.

Results: reference reward 1 (14 of 14 checks), no-op reward 0 (only the fail-to-pass
`test_reference_seed_is_in_the_graders_build` fails). The same run shows the floor gate passing at the
base with exactly DATA-311's five waived findings and failing on them without the exemptions; catching
a Python model, a materialization override, a source read outside staging, the wall clock, a raw sentinel
and an undeclared column without running any of them (no marker written); a manifest running no agent
code; a nightly run on a copy that differs from the rebuild (DH-04's planted defect, reachable); code
under test unable to read `/tests`, the oracles or a finished warehouse; and a `.pth` planted in
`/opt/dh-venv` plus a `dbt` first on PATH changing nothing graders do.

`testing/gate_mutations.py`: 18 of 18 cases as expected (a DH-01-shaped staging model passes; the design's
sample findings are printed with the right path and line).

## Rerun after hardening (2026-12-05)

The drops and closes were regenerated with the hardening facts (docs/design/duckhouse/SEQUENCE.md,
"Hardening (2026-12-05)", D22 to D28). Every probe was rerun on `odyssey-build-5` in rebuilt images:
all hold. D7 and D9 were updated to the new facts (a re-issue of a re-issue; `merged_into` as the record
number); every other probe passed unchanged. The new facts' own probes are the L1 reachability probes,
`../reachability/`.

