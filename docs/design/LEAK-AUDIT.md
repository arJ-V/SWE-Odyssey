# Leak audit: the seven ICML chain sequences (2026-12-05)

This audit covers relaybox, featurely, workdock, duckhouse, gatekeep, pgshift and terraplane. It
reports only; nothing was changed.

## Scope and method

**What the agent can see in a trial**, from each `environment/Dockerfile` (`agent` target) and
`docker-compose.yaml` (`main` service):

- `/app`, which is `environment/repo` plus the gold patches of earlier tickets, and its copy
  `/opt/odyssey/base.tar.gz`. A repo leak is in both, so a fix to the repo fixes both. `.git` has
  one neutral commit.
- The read-only volumes mounted in `main`:
  - featurely: `/opt/featurely-grader`
  - duckhouse: `/srv/drops`, `/srv/finance-close`, `/opt/dh-grader`
  - gatekeep: `/opt/gk-grader`
  - pgshift: `/opt/pgshift-grader`, `/opt/pgshift-prev`
  - every sequence: `/shared` (credentials) and the guard.
- Image extras:
  - terraplane: `/opt/terraplane-account/`
  - relaybox: `/opt/relay-grader`, `/opt/relay-tools`
  - workdock: `/opt/workdock-grader/checkout`
  - gatekeep: `/opt/cargo-vendor`
- The running services: Postgres, NATS, LocalStack, Redis. Data the agent can only reach by
  querying them is the intended run-time path. It is not counted here unless a file it was loaded
  from is also readable.

**Not reachable from `main`:**

- `platform/` (mounted only into the controller, db, nats, customers and the LocalStack guards).
- `tickets/`, `testing/` and `docs/design/`.
- Tests, `grading.json` and `solution/`. Harbor uploads these after the agent's turn, and setup
  deletes the state payload.

All grader volumes hold toolchains, frozen binaries built from the base repo, and manifests. None
holds tests or expected values. **No grader leakage was found in any sequence.**

**How each sequence was checked:**

- Each planted defect and L1 (run-only) fact in `docs/design/<seq>/SEQUENCE.md` was matched against
  the repo, the seed files and the generators that ship to `main`.
- The repo was searched for confession phrases (TODO, temporary, workaround, history, "until",
  incident, the names of the planted objects).
- The added comment and changelog lines of every gold patch were checked for hints about later
  tickets. None were found beyond what is listed below.

The images were not opened over ssh. Every finding below follows directly from a `COPY` line or a
volume mount, so opening them was not needed.

**Column key:**

- **Kind:** AK = answer key, CF = confession, GL = grader leakage.
- **Sev:** H = names the crux, M = narrows it, L = a hint.
- **Reval:** whether the fix changes start states or the trial's behaviour, so the ticket (and
  usually the chain) needs revalidation. "No" means a comment- or doc-only edit. It still needs an
  image rebuild and a check that the gold patches still apply, but no rescreen.

## relaybox

The v2 pilot (repo/runtime wall, built 2026-12-06) already removed the v1 leaks from
`environment/repo`:

| Leak | Ticket |
|---|---|
| `deploy/ops/0001_claim_mode_batch.yaml` and ADR 0002's History bullet | RB-03, H |
| `db/seed/05_history.sql`, `rebuild_breakers.go` and `receivers.yaml` | RB-08, H |
| The "outside the claim" comment in `publish.go` | RB-05, M |

Production now lives in `environment/platform/` (pgdump, `facts.json`, `behaviour.yaml`), which
`main` cannot mount. A fresh search of the v2 tree found no remaining file leak. `db/seed/dev/`
holds only `t-dev` data. `ember`, `gale`, `cobalt`, the ledger and the breaker policy appear only
in the database.

| Location | Kind | Reveals (ticket) | Sev | Fix | Reval |
|---|---|---|---|---|---|
| (v1 items above) | AK/CF | RB-03, RB-05, RB-08 | H/M | **Done in the v2 pilot** | done; phase B validation still has a placeholder in the README |
| none open in files | - | - | - | - | - |

These are not file leaks, and are noted only for completeness:

- RB-03's batch mode can be inferred by elimination (two modes in the code).
- RB-08's lapsed policy can be inferred from `TripOnFor` and the 422.
- Both cruxes are code defects that contradict ADRs 0014 and 0015 (`testing/static_leak/RESULTS.md`,
  Version 2).

These are design questions for the owner, not leaks.

## featurely

| Location | Kind | Reveals (ticket) | Sev | Fix | Reval |
|---|---|---|---|---|---|
| `seed/profiles.yaml:50-51` (`batches.retries.orders: {at: 2026-03-02T05:52Z, batches: 2}`, "the order service's timeout on 2 March") | AK | FT-03's run-only trigger: the last two order batches re-sent after another batch, which `landing.replay` (non-adjacent redelivery) double counts | H | Move the seed generator and `profiles.yaml` out of the repo. Generate the landing area in a platform-data image or volume (as duckhouse does), and keep only a neutral `seed/README.md` | **Yes** (deploy's `landing` component, every start state) |
| `seed/generate.py:272-278` (the retry block and its comment "A producer that timed out on its last delivery and sent its last batches again") | CF | Same as above (FT-03): the mechanism of the retry | H | Same fix as above (out of the repo). Removing only the comment is not enough, because the code still shows it | **Yes** |
| `seed/profiles.yaml:53-67` (`special`: `c_000417` has 92 % refunded, member `c_000417:2` has none, with plain-words comment) | AK | FT-08: the owner and member pair whose keys collide (the request names only `c_000417:2`) | M | Same fix (out of the repo). Short of that, delete the comment, but the values still show it | **Yes** |
| `README.md:36`, `featurely/sdk.py:4-5`, `registry/entities.yaml:8`, `tests/test_registry.py:20-21` (`c_000417` and `c_000417:2` as the examples) | CF (weak) | FT-08: points at the owner and member pair | L | Use another id in the examples (for example `c_000002`) | No (but `sdk.py` is touched by FT-04 and FT-05 golds: check the patches apply) |

## workdock

The application seed is in the repo (`db/seed/`, loaded by `dockctl deploy --component seed`).
The hardening designed these as "experiment-only facts (L1)" (`SEQUENCE.md`, Hardening B2, B3, B7),
but they can be read statically.

| Location | Kind | Reveals (ticket) | Sev | Fix | Reval |
|---|---|---|---|---|---|
| `db/seed/06_settings.sql` (fenwick `archive.block_open_tasks = 'on'`, tidewater `display_name = ''`) | AK | WD-04: D14 and D15, the exact legacy values the carry-over checks fix (`on-not-carried`, `blank-name-carried`) | H | Move the application seed behind the wall: platform initdb or a production snapshot, as relaybox v2 does | **Yes** |
| `db/seed/05_macros.sql:25-34` (admin's shared "Quarter-end tidy": `labels.purge` and archiving AWARD and PRINT) | AK | WD-05: D16, the incident in live data (a shared macro that a guest can run) | M | Same | **Yes** |
| `db/seed/07_switches.sql` (`timesheets` switches for an uninstalled extension; tidewater `export-csv` off) | AK | WD-07: D19, which the new check "settings list ignores a stored switch for an extension not installed" relies on | M | Same | **Yes** |
| `db/migrations/0008:21` ("Sessions are created by this API and by the SSO gateway"), `docs/runbooks/roles-and-permissions.md:24` (directory sync writes memberships) | - | WD-08: neutral house rules, deliberately documented (B1, B6) | not counted | none | - |

## duckhouse

| Location | Kind | Reveals (ticket) | Sev | Fix | Reval |
|---|---|---|---|---|---|
| `/srv/drops/_manifest.json` (`hardening` key, the seed, every planted fact) | AK | DH-02 to DH-08: VAT date, relink, credit-note chain, incomplete directory days, merges and more | H | **Being fixed.** The generator writes no manifest; the graders' copy is in `testing/fact_probes/`. DHP-1 checks `test_agent_visible_files_hold_no_answer_key`. The tree already has the fix (Dockerfile asserts the drop root holds only the four vendors) | Data image rebuild; no repo change |
| `README.md:30`, `docs/runbooks/querying.md:17` (`--dt 2026-10-12`, the first day of Siskin's new orgs) | CF (weak) | DH-07: the date the mapping broke | L | Use a neutral date (for example 2026-09-01) | No |
| `ducklint.toml:44,52,60` (DATA-311 reasons: "Credit notes reach revenue through the rollup until they are modeled") and `docs/adr/0004-metric-layer.md:25` | CF | DH-05: credits come from the legacy rollup. This is the design's intended route (every `ducklint check` prints the WAIVED line), but the reason text states the cause | M (by design) | Make the reason neutral ("legacy net revenue, see DATA-311") and keep the WAIVED line | No (rerun DH-05's blind fairness pass) |

Also checked and clean:

- `/srv/finance-close` holds only `calendar.csv` and the signed parquet files.
- `/opt/dh-grader` holds the toolchain.
- The gold patches name only their own tickets' facts.

## gatekeep

| Location | Kind | Reveals (ticket) | Sev | Fix | Reval |
|---|---|---|---|---|---|
| `CHANGELOG.md:14-17` (2025-09-22: "`bulk-export-migration` ... lets any token run file exports until every ingest worker's token carries `bulk:export`; remove it then. (Temporary.)") with `CHANGELOG.md:10-12` (2026-01-19: "every ingest worker now carries `bulk:export`") | CF | GK-06: the crux. Says the workaround is still there and that its removal condition has been met | H | Drop "remove it then (Temporary.)" and the 2026-01-19 ingest-worker line. Keep the dated scope-migration fact | No (rerun GK-06's blind fairness pass: the ingest workers' scope must still be discoverable from `tokens.sql` or `gatectl`) |
| `policies/route/bulk.v1.toml` rule `bulk-export-migration`, `note = "Scope migration, 2025-09: keeps the ingest workers' file exports running until their tokens carry bulk:export (see CHANGELOG)."` | CF | GK-06: same | H | Make the note neutral ("scope migration, 2025-09") | No (bundle hash in `policies/bundles.lock` changes; check GK-06 gold and known-bads apply) |
| `CHANGELOG.md:29-31` (2024-11-05 "keep HTTP Basic for now ... partners v1 keeps them off tenant routes"), `gateway/routes.toml:14-15` | CF (weak) | GK-05: the bundles that name `basic:*` (D6). The removal itself is in the request | L | Optional: drop the bundle names from the changelog entry | No |
| `CHANGELOG.md:4` and `policies/tenant/tenant-isolation.v4.toml:3-4` (v4 is the newest change, FIN-212) | CF (weak) | GK-01 (placebo): points at v4 | L | none needed (placebo) | - |
| `db/seed/plans.sql:1-2` ("Enterprise plans include support:read for their own support console") with `policies/platform/support-tools.v2.toml:1` ("read any tenant's data") | CF (weak) | GK-07: the two halves of the cross-tenant read | L | Optional: drop the plans.sql comment (the grant rows stay) | No |
| `db/seed/tokens.sql` (4 children with scopes their parent lacks), `basic_users.sql` | AK (weak) | GK-04 and GK-05: data facts D-designed to live in the seed | L | none (by design) | - |

## pgshift

The owner decided to keep live facts in the repo (`SEQUENCE.md`, build record phases 3-4). Every
L1 fact is a code fact. The false statement in ADR 0004 ("the replica is synchronous") is a
planted defect, not a leak.

| Location | Kind | Reveals (ticket) | Sev | Fix | Reval |
|---|---|---|---|---|---|
| `db/scripts/apply_with_timeout.sh:1-7` (the 2024 hand-run script set `lock_timeout`; `lib/shift/lock_policy.rb` sets only `statement_timeout`) | CF (weak) | PS-01 (placebo): the missing lock timeout | L | none needed (placebo) | - |
| `db/seeds/dev_keys.yml` (plain dev tokens) | - | D4, by design | not counted | - | - |

## terraplane

| Location | Kind | Reveals (ticket) | Sev | Fix | Reval |
|---|---|---|---|---|---|
| `/opt/terraplane-account/cloudtrail.json.gz` (Dockerfile `COPY account/`; 436 records, 16 writes, each with actor, time and values) and `/opt/terraplane-account/history.py` | AK | Every L1 drift fact, with exact values: TP-02 (inline `finance-reconciliation` policy on `tp-prod-billing-export-writer`), TP-04 (`tp-dev-search-reindex` with 2 messages; 3 prod snapshots under `alias/tp-dev-data`), TP-05 (prod outbound queue at 14 days, 10 receives, 15 s delay; `alias/tp-staging-data` taken and pointed at prod's key), TP-06 (ledger deletion protection and PITR), TP-07 (DR bucket in us-west-2 with 3 objects), TP-08 (`channel` filter policy, delay) | H | Replay the history from the platform side: a controller step or a one-shot service at reset, with the file on a path `main` does not mount, instead of `deploy/components/seed.py` importing it in `main`. `SEQUENCE.md:633` accepted this as "costs about what inspecting the live account does", but the file lists all 16 drifts at once, without the agent knowing what to look for | **Yes** (`seed.py` in the repo, every start state; TP-02 to TP-08) |
| `deploy/components/seed.py:3,61` (names `/opt/terraplane-account/history.py`) | CF (pointer) | Points the agent at the file above (TP-02 to TP-08) | L | Goes away with the fix above | Yes (with the fix above) |
| `waivers/prod/notify.yaml` W-0142 `reason: outbound queue is recreated on every apply; tracked in PLAT-311` | CF | TP-03: the symptom and the resources affected (not the cause in `topic/v1.1` and `queue/v1.2`). This is the design's route: every `verify` prints it | M (by design) | Optional: make the reason neutral ("approved replacement of the outbound queue") | No (rerun TP-03's blind fairness pass) |

## Summary

| Sequence | AK H/M/L | CF H/M/L | GL | Open items | Already being fixed |
|---|---|---|---|---|---|
| relaybox | 0 | 0 | 0 | 0 | v1 items (RB-03, RB-05, RB-08) done in the v2 pilot |
| featurely | 1 / 1 / 0 | 1 / 0 / 1 | 0 | 4 | - |
| workdock | 1 / 2 / 0 | 0 | 0 | 3 | - |
| duckhouse | 1 / 0 / 0 | 0 / 1 / 1 | 0 | 3 (2 open) | `_manifest.json` |
| gatekeep | 0 / 0 / 1 | 2 / 0 / 3 | 0 | 6 | - |
| pgshift | 0 | 0 / 0 / 1 | 0 | 1 | - |
| terraplane | 1 / 0 / 0 | 0 / 1 / 1 | 0 | 3 | - |

**Cheap fixes (comment or doc only, no start-state behaviour change; image rebuild, gold patches
re-applied, blind fairness pass rerun where noted):**

- gatekeep:
  - the CHANGELOG lines and the `bulk.v1.toml` note (GK-06, H)
  - the 2024-11 changelog entry (GK-05)
  - the `plans.sql` comment (GK-07)
- duckhouse:
  - the DATA-311 reasons (DH-05)
  - the `--dt 2026-10-12` examples (DH-07)
- terraplane: the W-0142 reason (TP-03).
- featurely: the `c_000417` examples (FT-08, L).

**Need revalidation (start states or deploy data change):**

- featurely: move `seed/profiles.yaml` and `generate.py` out of the repo (FT-03 H, FT-08 M).
- workdock: move the application seed behind the wall (WD-04 H, WD-05 M, WD-07 M).
- terraplane: replay `cloudtrail.json.gz` from the platform, not `main` (TP-02 and TP-04 to TP-08,
  H).
- duckhouse: the manifest fix needs only a data-image rebuild and DHP-1, both in progress.
