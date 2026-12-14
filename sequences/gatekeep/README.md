# gatekeep

An API gateway in Rust (Axum, Tower, tokio-postgres) in front of six internal services, on the
compose platform (Postgres 17 reset at every step). Design: `docs/design/gatekeep/` (`SEQUENCE.md`,
`tickets/GK-0N.md`; each ticket file's "Hardening" section records its request, its checks with
source tags, its L1 facts, known-bads and blind fairness pass).

| Path | What |
|---|---|
| `environment/` | Dockerfile (agent image, graders' read-only toolchain volume, production and the `db` image), compose file, platform hook and initdb, `repo/` (the base) |
| `environment/platform/production/` | The production generator (`build.py`, seeded): run by the image's `production` stage; restored at every initdb into the template `gatekeep_production` (`initdb/30-production.sh`). Never committed as data |
| `environment/platform/gatectl/` | The released house tool's source (outside the agent's tree since v2; the image builds it) |
| `tickets/GK-0N/` | `ticket.md`, `ticket.toml` (with `[[l_check]]` for the production cruxes), `gold.patch`, `hints.md`, `known_bad/`, `tests/` (the grader, a copy of `gk_lib.py`, `production.json`) |
| `testing/make_production_json.py` | Writes every ticket's `tests/production.json` (the graders' raw production credentials) from the generator |
| `testing/gk_lib.py` | The graders' master helper (`sync_helpers.sh` copies it into every ticket) |
| `testing/reachability/` | One probe per ticket GK-02 to GK-08: each L1 fact shown from the ticket's start state with house tools only (`run.sh`) |
| `testing/fact_probes/`, `testing/base_probe/` | BUILD phases 1 and 2 |

## The chain

| Ticket | Title |
|---|---|
| GK-01 | A broken policy bundle opened everything (placebo) |
| GK-02 | Rate limits by route tier |
| GK-03 | Encoded paths slip past route rules |
| GK-04 | Child tokens may only narrow |
| GK-05 | Retire the Basic-Auth fallback |
| GK-06 | A contractor ran a bulk export |
| GK-07 | Cross-tenant reads |
| GK-08 | Concurrency limits per tenant |

## Working on it

```
uv run --python 3.12 python scripts/atlas/devstack.py up sequences/gatekeep
uv run --python 3.12 python scripts/atlas/devstack.py check sequences/gatekeep GK-05 --action known-bad:bucket-per-bot-token
bash sequences/gatekeep/testing/reachability/run.sh GK-05
uv run --python 3.12 python scripts/atlas/validate_ticket.py GK-05 --work /tmp/gkval/GK-05 --sequence sequences/gatekeep --offline
uv run --python 3.12 python scripts/atlas/validate_chain.py sequences/gatekeep --offline --paired --work /tmp/gkchain
```

Setup unpacks the base with `tar -m` (platform), so a step's files are always newer than the Cargo
target left by the step before; the 2099 mtimes of v1 are gone. Version 2 (production, the wall,
the cruxes): `docs/design/gatekeep/HARDENING-V2.md`, "v2 build".

## Validation (2026-12-05, odyssey-build-3, 32 CPUs, two Harbor trials at once, offline)

`validate_ticket.py --offline` (each ticket from its start state in its own containers): doing
nothing scores 0 with every fail-to-pass check failing and every pass-to-pass and regression check
passing, the reference scores 1, and every known-bad scores 0 failing its `must_fail` checks.
Known-goods (`devstack.py check ... --action patch:`): GK-06 `workaround-narrowed-keeping-its-id` 1,
GK-07 `own-tenant-rule-keeps-the-id` 1.

| Ticket | Known-bads | Validation (min) | Chain: setup / grade, reference (s) | Grade, nothing done (s) | Fresh task: setup / grade (s) |
|---|---|---|---|---|---|
| GK-01 | 8 | 4.2 | 5.3 / 17 | 17 | 5.2 / 17 |
| GK-02 | 10 | 7.5 | 4.0 / 28 | 25 | 7.6 / 28 |
| GK-03 | 7 | 6.7 | 3.1 / 28 | 27 | 7.8 / 27 |
| GK-04 | 9 | 7.7 | 3.3 / 28 | 28 | 9.2 / 28 |
| GK-05 | 8 | 7.4 | 3.1 / 32 | 32 | 8.0 / 32 |
| GK-06 | 5 | 5.1 | 3.1 / 34 | 34 | 7.8 / 36 |
| GK-07 | 6 | 5.7 | 3.1 / 33 | 33 | 8.3 / 35 |
| GK-08 | 6 | 9.1 | 3.1 / 56 | 52 | 7.7 / 57 |

`validate_chain.py --offline --paired`: the reference 1 on all eight steps, doing nothing 0 on all
eight with clean failures, the reference 1 on every fresh task (run twice; see `SEQUENCE.md`). A
full grading run at GK-08 (grade-time reset, the grader-area check, trusted deploy, one allowlisted
build, its checks and nine regression checks) takes 56 s (B7: under 600 s). The trusted `gatectl`
(verify, deploy, audit-routes, check-policy, matrix-test) accepts every start state and grading
copy (B9): every grader runs it.

Reachability probes (`testing/reachability/run.sh --repeat 3`): every L1 fact of GK-02 to GK-08
shows from its ticket's start state in 1 to 6 s, three runs out of three.
