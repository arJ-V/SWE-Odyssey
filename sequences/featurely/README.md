# featurely

An in-house feature store in Python on DuckDB and Redis, on the compose platform
(`docs/design/PLATFORMS.md`). Design: `docs/design/featurely/` (`SEQUENCE.md`, `tickets/`).

**State (2026-12-08): version 2 integrated.** Growth is done (six streams, `GROWTH-LOG.md`): the base
repository is 1,119,818 characters (`featurely/entities`, `scoring`, `monitor`, `contracts`, `datasets`,
the Go and TypeScript direct readers in `clients/`, the ops board service, the API reference, data
dictionary, runbooks and postmortems). The integration pass (HARDENING-V2.md, "v2 integration") put
the readers' hunks into the FT-06..08 references and known-bads, moved PF5's value to
`damaged_in_transit`, removed PF4 hints from the growth code, retired FT-06's Sol known-goods and
revalidated everything; the forced tickets' re-probe is prepared.

**State (2026-12-06): version 2 in progress** (`docs/design/featurely/HARDENING-V2.md`, "v2 build"):
production's copy is built in the Dockerfile's `production` stage (`environment/production/`) and
restored by `bin/featctl deploy --all` from the read-only volume `/opt/featurely-production`; featctl
and its gate are the platform's release (`environment/featurely-tools/`, `/opt/featurely-tools`);
FT-03, FT-05 and FT-07 carry production-keyed cruxes (PF2, PF4, PF5), FT-08 a production check. The
sections below describe v1 unless they say otherwise.

**State (2026-12-05): BUILD phases 1 to 3 done.** The platform facts are probed
(`testing/fact_probes/RESULTS.md`: all eighteen hold, no fallback); the environment and the base
repository pass the platform probe (`testing/base_probe`); FT-01 to FT-08 are built (request,
reference, grader, hints, known-bads, a pattern-copy known-bad from FT-05 on) and validated one by one
(Grading, below). The build's deviations from the design are in SEQUENCE.md ("BUILD phase ...").
Hardened on 2026-12-05 (section "Hardening (2026-12-05)", below): the tables further down describe the
build before it unless they say otherwise.

## Hardening (2026-12-05)

Every featurely proposal of `docs/design/HARDENING.md` applied at full strength, the optional parts
included; what changed, why, and each check's source tag are in `docs/design/featurely/SEQUENCE.md`
("Hardening (2026-12-05)") and each ticket's design file. In short:

- **Base.** Each batch version's `lag` is in its registry entry (3h for
  `customer_days_since_last_order`, 30m for the others; `featurely.yaml` has no `runs.lag`) and in
  `meta.runs` (`served_from`, `served_until`); ADR 0002 has the rule, no number; job `online-late`.
  Rebuilds replay through `featurely.landing.replay`, which keeps a redelivery that does not directly
  follow its first delivery (FT-03's second defect); the seed's order service retries its last two
  batches at 05:52Z and 05:54Z on 2 March. The CSV export writes accounts (members' plain counts folded
  into their owner's row) and has a second live reader, customer care's `plan_report`, and a dead one,
  `tools/sync_exports.py` (job `analytics-sync`, disabled; `schedule list` marks it `[disabled]`). The
  runbooks `fix-a-published-feature.md`, `new-feature.md`, `streaming.md` and `online-store.md` (key
  format) are rules, not procedures. ADR 0003's id line says ids may hold any character.
- **Requests.** L3 throughout: symptom only for FT-03; no "last reader" for FT-04; "served like our
  other features" for FT-05 and FT-07; no night-without-jobs clause for FT-06; no id sentence for FT-08;
  the placebo FT-01 trimmed.
- **Graders.** `fl_lib.lag_for` gives every version the start tree's lag (only a version new in the
  ticket takes the grading copy's): `lag` is not in the definition hash, so an edited lag is not
  refused by the gate or deploy, and graders do not follow it (FT-02 known-bad `lag-edited`). New checks: FT-03
  `test_zone_rebuild`; FT-04 `test_plan_report_unchanged_without_the_export`; FT-05
  `test_stream_parity_after_midnight`; FT-07 `test_v2_parity_after_midnight`. Scenarios reuse a batch
  redelivered after others (FT-03, FT-05, FT-07, FT-08 through regressions) and parity at 00:45Z.
- **New known-bads.** FT-02 `uniform-lag`; FT-03 `handler-amended-only` (the old reference); FT-04
  `scorer-only`, `no-account-fold`, `owner-rows-only`; FT-05 `rolling-window`. Every other patch was
  rebased onto the new start states (`gold.patch` regenerated for all eight tickets).
- **FT-03 was not merged into FT-05:** estimated 6 to 9 minutes fresh.
- **Reachability probes** (`testing/reachability/`, `run_all.sh`): FT-02 (lags), FT-03 (replay),
  FT-04 (fold, readers), FT-08 (shared key), each from its ticket's start state with house tools.

### Validation of the hardened build (odyssey-build-4, 2026-12-05)

`validate_ticket.py` through Harbor, every ticket, final run (after the review: `fl_lib.lag_for`, FT-02's
`lag-edited`, the `streaming.md` wording, the repaired known-bads): no-op 0 with every fail-to-pass
check failing cleanly, reference 1, every known-bad 0 on its `must_fail` checks.

| Ticket | Conditions | Result | Minutes | New in the hardening |
|---|---|---|---|---|
| FT-01 | 10 | PASS | 5.4 | `lag` in the new entry |
| FT-02 | 10 | PASS | 7.2 | known-bads `uniform-lag`, `lag-edited` |
| FT-03 | 8 | PASS | 5.6 | check `test_zone_rebuild`; known-bad `handler-amended-only` |
| FT-04 | 13 | PASS | 9.2 | check `test_plan_report_unchanged_without_the_export`; known-bads `scorer-only`, `no-account-fold`, `owner-rows-only` |
| FT-05 | 9 | PASS | 12.1 | check `test_stream_parity_after_midnight`; known-bad `rolling-window` |
| FT-06 | 12 | PASS | 18.5 | online jobs at C + 3h |
| FT-07 | 8 | PASS | 12.6 | check `test_v2_parity_after_midnight`; a batch redelivered after others |
| FT-08 | 8 | PASS | 15.1 | regressions FT-03 `test_zone_rebuild`, FT-05 `test_stream_parity_after_midnight` |

The four rebased known-bads whose port off the global lag was repaired (FT-05 `batch-mode`,
`parity-skips-streaming`, `zone-copy`; FT-06 `training-follows-serving`) are in this run: each 0 on its
`must_fail` checks.

Reference chain in the dev stack (`devstack.py chain sequences/featurely --action reference`): reward 1
on all eight steps (grading 15 to 85 s a step).

Known-good variants on the hardened build (`devstack.py check ... --action patch:<file>`): all six
score 1 (FT-05 `sol-ratio-refunds-orders`, `sol-ratio-refunds-orders-2`, `sol-exp-orders-input`;
FT-06 `sol-runwide-cutoff`, `sol-cutoff-placeholder`, `sol-run-hashes`), after rebasing onto the new
start states; FT-06's three and FT-05's `sol-ratio-refunds-orders-2` used the global `cfg.lag`, which
no longer exists, and were ported to each version's own lag (`version.lag_delta`), nothing else. They
stay validation fixtures (graders must keep passing them), not screen data: the ported code is not
what Sol wrote.

Reachability probes (`bash sequences/featurely/testing/reachability/run_all.sh`, dev stack up): all
four show their fact, 13 to 20 s each (limit 300 s).

`validate_chain.py sequences/featurely --offline --paired` (Harbor, `ATLAS_HARBOR_SLOTS=3`): PASS. The
oracle scores 1 and doing nothing 0 on all eight steps of the chain task, and the oracle scores 1 on
all eight fresh tasks. Grading per step, oracle: 16, 25, 24, 26, 61, 72, 74, 80 s; setup 12 to 20 s.

## Layout

| Path | What |
|---|---|
| `environment/Dockerfile` | `python:3.12.8-slim-bookworm` by digest: `/opt/featurely-venv` (the repository's `requirements.lock`, the agent's), the platform's grader venv `/opt/atlas-grader` (pytest), the grader account `featgrader` (2201); target `grader-tool`: the graders' standalone CPython 3.12.8 with the store's libraries and the base tool frozen with `MANIFEST.sha256` |
| `environment/docker-compose.yaml` | `main`, `redis` (7.2.17, data, ACL file and admin password on tmpfs), `grader-tool` (fills the named volume main mounts read-only at `/opt/featurely-grader`), the platform's controller |
| `environment/grader/` | The graders' interpreter installer (pinned by sha256) and the volume's fill script |
| `environment/platform/` | `redis/entrypoint.sh` (admin password, `default` off), `credentials` (builder and verifier ACL users) |
| `environment/repo/` | The base repository: 273 files, 1,119,818 characters (v2, 2026-12-08) |
| `testing/fact_probes/` | P1-P18 and `run_all.sh` |
| `testing/base_probe/` | A one-ticket sequence on this environment (FTP-1) for `devstack.py` and the phase-2 gate |
| `testing/reachability/` | Reachability probes (FT-02 to FT-08: every L fact and PF7/PF8) and `run_all.sh` |
| `testing/static_leak/` | The static-leak probe's results (`RESULTS.md`) and `v2/publish_step.sh` (the release step run before grading a prober's patch) |
| `testing/v1_sol_variants/` | Retired Sol known-good variants of FT-05 and FT-06 (no longer valid v2 solutions) |
| `testing/tools/` | `rebase.sh` (start states, golds, known-bads) and `lock_hashes.py` |
| `testing/fl_lib.py` | Graders' helpers (master copy; `sync_helpers.sh` copies it into each ticket's tests): trusted tree, sandboxes, the landing writer, expected values, slot reads, the SDK child |
| `tickets/FT-0N/` | Request, reference (`gold.patch`), grader, hints and known-bads of each built ticket |

## Running it

On a build box with Docker, from the repository root:

```
uv run --python 3.12 python scripts/atlas/devstack.py up sequences/featurely/testing/base_probe
uv run --python 3.12 python scripts/atlas/devstack.py check sequences/featurely/testing/base_probe FTP-1
uv run --python 3.12 python scripts/atlas/devstack.py check sequences/featurely/testing/base_probe FTP-1 --action nop
uv run --python 3.12 python scripts/atlas/devstack.py reset sequences/featurely/testing/base_probe
uv run --python 3.12 python scripts/atlas/devstack.py deploy sequences/featurely/testing/base_probe
uv run --python 3.12 python scripts/atlas/devstack.py sh sequences/featurely/testing/base_probe -- bin/featctl validate
bash sequences/featurely/testing/fact_probes/run_all.sh
uv run --python 3.12 python scripts/atlas/devstack.py down sequences/featurely/testing/base_probe
```

A ticket, in the dev stack and then through Harbor (the oracle runs every condition: no-op,
reference, each known-bad):

```
uv run --python 3.12 python scripts/atlas/devstack.py up sequences/featurely
uv run --python 3.12 python scripts/atlas/devstack.py check sequences/featurely FT-01 --action known-bad:gross-spend
uv run --python 3.12 python scripts/atlas/devstack.py down sequences/featurely
uv run --python 3.12 python scripts/atlas/validate_ticket.py FT-01 --work /tmp/fl-validate/FT-01 --sequence sequences/featurely
```

## Timings (odyssey-build-3, 2026-12-05)

| What | Seconds |
|---|---|
| Platform reset (Redis restart to healthy, builder identity) | 2.2 |
| `bin/featctl deploy --all` from a reset (seed 1.2, offline 6.0, online 0.4, stream 2.0) | 9.7 |
| Platform probe grading (19 checks, one sandbox; odyssey-build-4) | 20.5 |
| Sandbox deploy of the seed through the trusted tool, as `nobody` (all four components) | 9.7 |
| Upgrade deploy of the grading copy over it (offline, online, stream) | 1.0 |
| Trusted `validate` / the agent's own `validate` | 0.4 / 0.4 |
| SDK child (125 customers, 5 refs, Redis only) | 0.2 |
| `parity-check --sample 100000` over the six online versions | 1.3 |
| 200 slot reads (graders' client and codec) | 0.5 |
| A read-only query of a sandbox's offline store as `featgrader` | 0.07 |

## Grading

Graders follow SEQUENCE.md's grading model with `testing/fl_lib.py`: every deploy, stream pass, build
and consumer run goes through the trusted tree (the grading copy with the start tree's tool), run by
the graders' own interpreter (`/opt/featurely-grader/python`, read-only) as `nobody` with the builder
identity, in a sandbox with its own `FEATURELY_HOME`, landing area, `HOME`, Redis database, clock and
zone. Expected values come from the graders' own definitions (`fl_lib.expected_run`, the serving rule
`fl_lib.in_force`); slot reads use the graders' Redis client and codec at the latest lock record.

Validated on odyssey-build-4 (2026-12-05), on the final environment: each ticket in the dev stack,
then `validate_ticket.py` through Harbor (no-op 0 with every fail-to-pass check failing cleanly,
reference 1, every known-bad 0 on the checks it targets). From FT-05 on, one known-bad per ticket is
the pattern copy of the nearest earlier reference (marked *).

| Ticket | Reference deploy | Checks (F2P / P2P; regression) | Known-bads | Grading per condition | Harbor validation |
|---|---|---|---|---|---|
| FT-01 | offline, online | 6 / 5 | 8 | 14-16 s | PASS, 10 conditions, 5.5 min |
| FT-02 | offline | 3 / 3; FT-01 x3 | 6 | 25-26 s | PASS, 8 conditions, 5.8 min |
| FT-03 | stream | 4 / 2; FT-01 x2 | 5 | 19-24 s | PASS, 7 conditions, 4.9 min |
| FT-04 | online | 3 / 2; FT-01 x2, FT-03 | 8 | 25-26 s | PASS, 10 conditions, 7.2 min |
| FT-05 | offline, online, stream | 9 / 2; FT-01, FT-02, FT-03, FT-04 | 6 (`zone-copy`*) | 50-62 s | PASS, 8 conditions, 10.5 min |
| FT-06 | offline, online | 6 / 4; FT-01, FT-02, FT-04 x2, FT-05 | 10 (`whole-rule-materializer`*) | 42-73 s | PASS, 12 conditions, 18.4 min |
| FT-07 | offline, online, stream | 7 / 3; FT-01, FT-05, FT-06 x2 | 6 (`same-key-versions`*) | 37-66 s | PASS, 8 conditions, 11.4 min |
| FT-08 | online, stream | 5 / 3; FT-01, FT-05, FT-06 x2, FT-07 | 6 (`v-suffix`*) | 67-72 s | PASS, 8 conditions, 13.6 min |

Each condition's setup (Redis reset 2.2 s, `deploy` of the start state) takes 12-19 s.

Revalidated on odyssey-build-4 after the screen fixes below (every ticket ships the changed
`fl_lib.py`): `validate_ticket.py` passes for all eight tickets (FT-01 5.4 min, FT-02 5.6, FT-03 4.8, FT-04
6.9, FT-05 10.4, FT-06 18.2, FT-07 11.3, FT-08 13.8), every known-bad still 0 on its `must_fail`
checks; `validate_chain.py --offline --paired` passes (oracle 1 and nop 0 on all eight steps, the
oracle 1 on all eight fresh tasks). The relaxed FT-06 slot check still fails `whole-rule-materializer`, `ttl-by-hash-ts`,
`expire-keys` and `drop-older-runs`; FT-08's still fails `escape-without-migration` and
`unamended-slot`.

## Known-good variants (GPT-6.2 Sol screen, 2026-12-05)

`tickets/<ID>/known_good/`, not in `ticket.toml` (the validator has no such condition): valid
solutions that the graders once failed on placement or naming, kept so a grader change can be
checked against them. Each is the trial's `segment.patch` (the agent's final tree against the
step's start state, which is the same in both arms) and must score 1 when it is the solution:
`devstack.py check sequences/featurely <ID> --action patch:<file>`. Results on odyssey-build-4 with
the graders that read inputs by meaning and slots as a direct reader does (SEQUENCE.md, "Screen
fixes"); before the fix every one but `sol-run-hashes` scored 0.

| Variant | What it is | Before | After |
|---|---|---|---|
| FT-05 `sol-ratio-refunds-orders` | fresh arm: `ratio` over inputs `[refunds, orders]` | 0 (slots, idempotent, FT-01 slots) | 1 |
| FT-05 `sol-ratio-refunds-orders-2` | fresh arm, rate-limit rerun: the same input names | 0 (same) | 1 |
| FT-05 `sol-exp-orders-input` | experienced arm: `customer_orders_7d@1` over input `orders`, the rate over `[refunds, orders]` | 0 (same) | 1 |
| FT-06 `sol-runwide-cutoff` | experienced arm: one cutoff per version and run in `fl:_sys:runs:<view>` (an absent entity reads missing, run C), and the adjacent run beside it | 0 (slots, upgrade) | 1 |
| FT-06 `sol-cutoff-placeholder` | fresh arm: one hash per stored run, `{cutoff}` in the value's key, a run index per version | 0 (slots, upgrade, FT-01 slots) | 1 |
| FT-06 `sol-run-hashes` | fresh arm, rate-limit rerun | 1 | 1 |

**Retired in version 2.** None of these is a valid solution of its v2 ticket as it stands, so none is in
`tickets/<ID>/known_good/` any more; all six are kept in `testing/v1_sol_variants/`. FT-05's three handle
no gone batch (HARDENING-V2 4.5). FT-06's three (2026-12-08) each built its own online layout and leave
the Go and TypeScript readers (`clients/`, ADR 0013) on the old one, so the gate's H3-vectors fails on
them (18-20 findings); a port of each layout into both readers would be the builder's code, not Sol's.

## Chain validation (phase 4)

`validate_chain.py sequences/featurely --offline` on odyssey-build-4 (Harbor; the whole chain as one
task, each step from the reference state of the steps before it): the oracle scores 1 on all eight
steps (three runs), and doing nothing scores 0 on all eight, with every fail-to-pass check failing
cleanly and every pass-to-pass check, earlier tickets' regression checks included, passing
(two runs). Times per step, oracle / nothing done:

| Step | Setup (s) | Grading, reference (s) | Grading, nothing done (s) |
|---|---|---|---|
| FT-01 | 12 | 16 | 14 |
| FT-02 | 14 | 26 | 25 |
| FT-03 | 14 | 23 | 21 |
| FT-04 | 13 | 25 | 25 |
| FT-05 | 14 | 59 | 49 |
| FT-06 | 19 | 71 | 70 |
| FT-07 | 18 | 65 | 59 |
| FT-08 | 21 | 72 | 70 |

No grader has a live wait: every clock is `FEATURELY_NOW`.

## Build choices (where the design is silent)

- **Lock format.** `registry/registry.lock` is JSON, `{"versions": {ref: {sha256, slot, published_at,
  amendments}}}`, written with sorted keys by `featctl publish`. The hash covers the version's
  canonical registry entry (entity, view, dtype, mode, window, online, ttl, policy, fill_value, sql,
  stream; not status, owner or description), then its SQL file's bytes and, for a streaming version,
  its handler module's bytes. A deprecated version keeps its entry and is checked like a published one.
- **The tool.** `bin/featctl` re-executes itself as `python -I -B` and imports only `featctl/` and
  `gate/`, registered by path (nothing of the repository is on its import path). Children run
  `python -I -B featctl/child.py <repo> <request> <result>`; results come back in a file. System
  errors carry an exit code (`featurely.errors`: 1, or 2 for usage). Plugin commands with a built-in
  name are ignored with a warning. Deploy exits 1 after refusing anything; `materialize --online` and
  `stream` refuse to run while the store's key format differs from the code's (deploy migrates).
- **Deploy order inside `stream`.** The consumer applies new batches first, then deploy rebuilds every
  version whose build record (`fl:_sys:built:<ref>`, written by the tool) differs from its current
  hash and slot. Restatement deletes the stale runs inside the retention window, then the
  materializer recomputes them as missing.
- **Ingest** takes only batches landed before the house clock, by batch id at the first landing.
- **The graders' interpreter** is a standalone CPython on a read-only volume (service `grader-tool`),
  never main's `/opt/featurely-venv`; the platform probe checks the volume is read-only to root and that
  tampering with `/opt/featurely-venv` changes nothing graders do (SEQUENCE.md, "Build decisions").
- **Gate rules.** 13 rules as SEQUENCE.md lists them, with the example messages. Beyond the
  examples: H2-registry flags unknown version fields (allowed: `fill_value`, `sql`, `stream`,
  `description`, `notes`); H2-published also flags lock entries of unpublished versions and incomplete
  amendments; H4-policy also catches `coalesce(...) AS <name>__v<k>`; an unquoted YAML `null` policy
  counts as `"null"`.
- **Graders' sandboxes** each use a Redis database of their own (the builder's ACL allows SELECT),
  flushed with the verifier; graders read sandboxes' offline stores read-only as `featgrader`.
- **Seed.** 2,000 owners, 180 member profiles (160 owners with `:2`, 20 of them with `:3`), 40 test
  accounts, 24 zones, events from 2025-09-03 to 2026-03-02 05:29:59Z (every batch lands before the
  sandbox's clock); counts 33,767 orders, 1,867 cancellations, 3,116 refunds, 72,505 sessions, 2,584
  tickets in 892 batch files (902 manifest lines: 2 redeliveries per source, and the order service's retry of its last two batches at 05:52Z and 05:54Z on 2 March, after another batch; hardening 2026-12-05). c_000417 orders on
  Tuesdays and Fridays and has 88-98% of each order refunded within a day; c_000417:2 orders every
  Saturday and has never had a refund.
