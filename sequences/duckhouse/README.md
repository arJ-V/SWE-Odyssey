# duckhouse

A chain sequence on the compose platform: the analytics warehouse of a B2B software company, a dbt
project on DuckDB over four vendors' drops and finance's month-end close, gated by `ducklint`. Design:
`docs/design/duckhouse/` (SEQUENCE.md, tickets, reviews; the build's fallbacks and deviations are at the
end of SEQUENCE.md).

Status: built and validated (DH-01 to DH-08, `tickets/`, registered in `sequence.toml`); hardened on
2026-12-05 (below); v2 wall built on 2026-12-06 (`docs/design/duckhouse/HARDENING-V2.md`, "v2 build"):
production's warehouse on a fourth read-only volume (`/srv/warehouse-prod`, replayed by
`environment/platform/seedgen/history.py`), a release ledger, Siskin's 35-day landing window, finance's code
list in the close, ducklint as a toolchain package (`environment/ducklint/`). Growth is still to come.

| Path | What |
|---|---|
| `environment/Dockerfile` | `runtime` and `agent` (main: Python 3.12.8, `/opt/dh-venv` from `requirements.lock`), `platform-data` (the graders' toolchain in `/opt/dh-grader` from `grader/requirements.lock`, the drops and the close) |
| `environment/docker-compose.yaml` | main, platform-data (fills the read-only volumes `/srv/drops`, `/srv/finance-close`, `/opt/dh-grader`), odyssey-controller; `reset = []` |
| `environment/platform/` | the credentials hook (`DH_ROLE` only; no service takes credentials) and `seedgen/` (`generate.py`: the drops, fixed seed, the landing window; `close.py`: finance's signed closes from the base repository's own builds and its code list; `history.py`: production's warehouse, the base's own nightly runs and backfills replayed) |
| `environment/ducklint/` | the house linter, installed into `/opt/dh-venv` and `/opt/dh-grader` (the repository has `bin/ducklint`, `ducklint.toml` and `docs/ducklint.md`) |
| `environment/repo/` | the base repository (129 files; 124 without seed CSVs) |
| `testing/fact_probes/` | the platform, data and budget fact probes; `RESULTS.md` |
| `testing/base_probe/` | DHP-1, the platform probe (devstack) |
| `testing/dh_lib.py` | the graders' helpers (master copy; `sync_helpers.sh` copies it into tickets) |
| `testing/gate_mutations.py` | ducklint against the design's own examples (18 cases) |
| `testing/reachability/` | the L1 reachability probes of the hardening (`run_all.sh`, on the dev stack) |
| `tickets/DH-0N/` | ticket.md, hints.md, gold.patch, known_bad/, tests/ (each test module stages its own scenario; `dh_lib.py` is a copy of the master) |

```
# on the build host, from the repository root
uv run --python 3.12 python scripts/atlas/devstack.py up sequences/duckhouse/testing/base_probe
uv run --python 3.12 python scripts/atlas/devstack.py check sequences/duckhouse/testing/base_probe DHP-1
uv run --python 3.12 python scripts/atlas/devstack.py sh sequences/duckhouse/testing/base_probe -- bin/ducklint check
bash sequences/duckhouse/testing/fact_probes/run_all.sh
docker run --rm --network none -v $PWD/sequences/duckhouse/testing:/t:ro duckhouse-main python -B /t/gate_mutations.py
uv run --python 3.12 python scripts/atlas/devstack.py chain sequences/duckhouse --action reference
uv run --python 3.12 python scripts/atlas/validate_ticket.py DH-01 --work /tmp/dh-validate/DH-01 --sequence sequences/duckhouse
```

## Hardening (2026-12-05)

docs/design/HARDENING.md applied at full strength to DH-02 to DH-08; DH-01 (the placebo) got the L3 trim
only. Details, source tags and the blind fairness pass: `docs/design/duckhouse/SEQUENCE.md`, "Hardening
(2026-12-05)", and the top of each `docs/design/duckhouse/tickets/DH-0N.md`.

- **Requests (L3):** the symptom or business need, the pinned interfaces and the house rules they invoke;
  no sentence names a planted defect.
- **New data facts (L1),** generated in `environment/platform/seedgen/` from a second random stream (every
  other file unchanged) and re-signed by `close.py`: Tallybird's `vat` lines from 2026-08-17 (DH-02),
  `merged_into` as the CRM's record number (DH-03), a credit note re-issued twice (DH-05), finance's own
  plan codes and a second signature of August's MRR (DH-06), incomplete directory days (DH-07), a billing
  reference moved between living accounts (DH-08). Probes: `testing/reachability/`.
- **Base docs:** the re-signing rule (`docs/vendors/finance-close.md`), a credit note's month and voids
  (`docs/metrics/definitions.md`), revisions kept once in staging (`docs/adr/0002-vendor-drops.md`),
  `finance_sku` in the plan catalog, and `docs/runbooks/new-vendor-feed.md` as rules (L4).
- **Graders:** house mappings from the start tree (`dh_lib.finance_skus()`, `qualifying_events()`), every
  signature copied into scenarios and fresh rows staged into the standing one; four new checks, three new
  regressions, nine new known-bads. Gold patches and every known-bad regenerated on the new base.
- **Validation** (odyssey-build-5): see `docs/design/duckhouse/SEQUENCE.md`, "Hardening (2026-12-05)".

