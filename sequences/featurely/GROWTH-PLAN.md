# featurely growth plan (v2, 2026-12-06)

Target: about 1.1M characters of hand-written code, tests and docs in `environment/repo/`
(`docs/design/featurely/HARDENING-V2.md` 3.5). State at the start of the plan: 237,280 (wall,
landing contracts, saved datasets). Measure with:

```sh
find sequences/featurely/environment/repo -type f -not -path '*/__pycache__/*' | xargs cat | wc -c
```

Six serial streams, one fresh agent each, in this order, then one integration pass. Every stream logs
what it did in `sequences/featurely/GROWTH-LOG.md` before it hands back.

## Streams

### S1. Entities, accounts and erasure (about 150k)

- **Owns:** `featurely/entities/` (new), `docs/contracts/accounts.yaml`, `docs/adr/0012-entities-and-erasure.md`,
  `docs/runbooks/erasure.md`, `tests/test_entities*.py`, `tools/erase_customer.py`; the `accounts`
  landing source in `featurely/landing.py` (`SOURCES`), `featurely/offline/ingest.py` (`COLUMNS`),
  `featurely/offline/staging.sql` (`stg.accounts`); `environment/production/` (an accounts stream:
  plan owners, members added and removed, **PF8**: 12 members moved to another owner's plan in
  February, event `member_moved`); `testing/fl_lib.py` (`SOURCES`, an `owner_of` the graders own).
- **Must not touch:** `featurely/stream/`, `featurely/online/keys.py`, `featurely/training/`,
  `featurely/datasets/`, `featurely/contracts/` except adding the source, `environment/featurely-tools/`.
- **Consumes:** the landing protocol (ADR 0005, `landing.identity`), ingest, staging, `registry/entities.yaml`
  id kinds, `keys.online_key`/`bucket_key`/`decode_key` (erasure unlinks a customer's keys with
  escaped glob patterns, P11).
- **Interlocks:** the base CSV export's fold moves to `featurely.entities.owner_of()` (reads the
  accounts table as known at the export's moment). FT-04's reference must port the fold with
  `owner_of`: rebase FT-04's gold and known-bads, add known-bad `fold-by-id-prefix` and check
  `test_scores_identical_on_production` (HARDENING-V2 4.4). FT-08: erasure must keep working under
  its new key layout (`test_erasure_after_migration`; update FT-08's gold if erasure builds keys).
- **Done when:** owner_of and erasure are real and tested; production has PF8 and the build passes;
  the gate is green at every start state; FT-04's new check and known-bad behave on the dev stack;
  every reference still scores 1.

### S2. Scoring framework, models and the care card (about 170k)

- **Owns:** `featurely/scoring/` (input specs, transforms, batch jobs), `models/` (churn v3 and v4
  configs, a basket-propensity model, Risk's rule packs as data), `consumers/care_card/` (customer
  care's account card, folding members into the owner's row through `owner_of`), `docs/adr/0011-scoring.md`,
  runbook, tests.
- **Must not touch:** `featurely/entities/` (S1's; use its API), the streaming and key code, the
  datasets registry, the tool.
- **Consumes:** the SDK (`FeatureClient.get`, filled values only, H4), the registry, consumers.yaml
  declarations (H2-consumer-refs), `owner_of`.
- **Interlocks:** FT-04's reference moves the churn scorer onto the framework and keeps `care_card`
  whole (`test_care_card_unchanged_without_the_export`, known-bad `care-card-left`). **Decision 3**
  (FT-06 d-link): FT-06's request gains "Those training sets are the truth here..."; its reference
  drops the fold for the scorer only; checks `test_scores_follow_training_for_accounts_with_members`
  and `test_serving_matches_training_on_production` (PF7); known-bads `fold-kept`,
  `fold-removed-everywhere`; FT-04's scores check leaves the regression lists from FT-06 on.
- **Done when:** as S1, plus FT-04 and FT-06's new checks and known-bads behave on the dev stack.

### S3. Feature monitoring (about 150k)

- **Owns:** `featurely/monitor/` (freshness against each version's ttl and the run in force; counter
  lag against the manifests; drift as PSI against the latest saved dataset; null rate; parity trend;
  alert rules), `deploy/monitors.yaml`, job `monitor-nightly`, plugin `featctl monitor`,
  `docs/adr/0009-monitoring.md`, runbook, tests.
- **Must not touch:** S1/S2 code, `featurely/training/` (use `rules`/`datasets` APIs), the tool.
- **Consumes:** the serving rule (`offline.runs.in_force`, `meta.runs`), slots from the lock,
  streaming handlers' `SOURCES`, `keys.decode_key`, `featurely.datasets.store`.
- **Interlocks:** FT-02 (serving rule), FT-05/FT-07 (streaming freshness per handler), FT-06 (cutoff
  per version's slot), FT-08 (entity scans via `decode_key`). Where a gold changes a contract the
  monitor reads, update that gold so the monitor's own tests stay green at every later start state.
- **Done when:** as S1; `featctl monitor` runs on production's copy in the dev stack.

### S4. Direct readers in Go and TypeScript (about 140k)

- **Owns:** `clients/go/featread/`, `clients/ts/featread/`, shared vectors (extend
  `registry/key_vectors.yaml` or a sibling file), `docs/adr/0013-direct-readers.md`; the Dockerfile's
  pinned Go and Node (runtime and grader-tool stages); the gate's H3-vectors in
  `environment/featurely-tools/gate/rules/h3_vectors.py` to run all three suites (this is the
  platform's release in this sequence; keep `MANIFEST.sha256` and the base probe in step).
- **Must not touch:** the Python store except reading its vectors.
- **Interlocks:** FT-03 (counters slot unchanged), FT-06 (per-version cutoffs), FT-07 (versioned
  counter keys), FT-08 (escaped ids, `decode_key`): each of those golds must update both readers so
  H3-vectors stays green. Rebase and recheck all four.
- **Done when:** both suites pass in the image; the gate is green at every start state; image growth
  recorded.

### S5. Ops board service and remaining consumers (about 120k)

- **Owns:** `consumers/ops_board/` grown into a small service (zone directory, an HTTP API, the
  board page), `docs/adr/0015-ops-board.md`, runbook, tests; `tools/` additions an operator would
  have (backfill helpers, landing inspection) that are not planted-state descriptions.
- **Interlocks:** FT-03 (`run ops_board --json` stays the graders' interface; the directory renders
  every zone).
- **Done when:** as S1.

### S6. Docs and history (about 150k)

- **Owns:** `docs/` additions only: an API reference of the SDK and entry points, a data dictionary
  of every source field and feature, runbooks not yet written, four or more postmortems of **other**
  incidents, onboarding, a changelog of the store.
- **Rules:** no postmortem or runbook may describe a PF fact, its date, its ids or its mechanism
  (no re-sent batches, deleted files, renamed values, lag edits, plan moves). Run the confession
  search (below) on every start state.
- **Done when:** size target reached; confession search clean; links resolve.

## Stream-agent brief (hand this to each stream agent, with its stream's section above)

You are building one growth stream of featurely, a chain sequence in SWE-Odyssey
(`/Users/arjunverma/Documents/GitHub/SWE-Odyssey`). Read first: this plan, `GROWTH-LOG.md`,
`docs/design/featurely/HARDENING-V2.md` (sections 2, 3.5, 4 and "v2 build"), `docs/PRINCIPLES.md`
section 6, and the repository's `README.md`, `docs/architecture.md` and ADRs.

**Conventions (the gate enforces most):**
- Python 3.12; the store runs as child processes of featctl (never import featctl). `now` only from
  `featurely.clock` (H1-clock); DuckDB only through `featurely.offline.db.connect` (H1-connect);
  every Redis key and hash field built in `featurely/online/keys.py` (H3-key-path: no string or
  f-string with `fl:`, or two holes and a `|`, elsewhere); missing values filled only by
  `featurely.policy` (H4); consumers name refs as literal `<name>@<k>` declared in
  `registry/consumers.yaml` (H2-consumer-refs); feature SQL reads `known_*` relations only.
- New commands are plugins in `deploy/commands.yaml` (never a built-in name); jobs go in
  `deploy/schedule.yaml`; decisions get an ADR; operators get a runbook.
- Real code with real tests (`tests/`, pytest, fixtures with ids `d_NNNN`), the house's docstring
  style. No padding, no generated filler.
- Never describe production's planted state. Confession search, which must stay empty on every start
  state except where an earlier ticket's reference states its own fact:
  `rg -il 'c_000417|c_001288|orders-20260302-0541|courier_damaged|damaged_in_transit|2026-02-10|2026-02-25|2026-02-26|failover|re-sent|resend|lifecycle|purge'`
- Touch only your stream's paths, `sequences/featurely/` and `docs/design/featurely/`. Never edit
  `scripts/atlas`. No git commits, no model API runs, never write keys to disk.

**Tools** (`sequences/featurely/testing/tools/`):
- `rebase.sh [TICKET]`: rebuilds every start state from the base and the golds, regenerates each
  `gold.patch`, rebases every known-bad; prints `NEEDS HANDS` for a patch that conflicts. Run it after
  every change to a base file a gold or known-bad touches, and fix each NEEDS HANDS by hand.
- `lock_hashes.py TREE [--fix REF...]`: definition hashes against `registry/registry.lock` (use when a
  gold changes a published version's handler or SQL).
- Unit tests and the gate locally:
  `uv run -q --no-project --with pytest==8.4.1 --with pyyaml --with duckdb==1.1.3 --with redis==5.2.1 --python 3.12 python -m pytest -q`
  (in `environment/repo`), and the gate with
  `FEATURELY_REPO=<tree> uv run ... python -I -B sequences/featurely/environment/featurely-tools/bin/featctl validate`.

**Box 1** (`ssh odyssey-build-1`, repo at `~/SWE-Odyssey`; if SSH times out run
`/private/tmp/claude-501/-Users-arjunverma-Documents-GitHub-SWE-Odyssey/5f30f8dc-9dd1-4f36-a36a-e7fb34ca5603/scratchpad/allow_ip.sh`):
- sync: `rsync -az --delete --exclude __pycache__ sequences/featurely/ odyssey-build-1:SWE-Odyssey/sequences/featurely/`
  (and `rsync -az --exclude __pycache__ scripts odyssey odyssey-build-1:SWE-Odyssey/` without `--delete`);
- on the box (`cd ~/SWE-Odyssey && export PATH=$HOME/.local/bin:$PATH`):
  `python3.12 scripts/atlas/devstack.py up sequences/featurely`; a ticket:
  `python3.12 scripts/atlas/devstack.py check sequences/featurely FT-04 --discard --action reference`
  (or `known-bad:<name>`, `nop`); all references: `... chain sequences/featurely --action reference --discard`;
  the gate and tests in the stack: `... sh sequences/featurely -- bin/featctl validate` and
  `... sh sequences/featurely -- /opt/featurely-venv/bin/python -m pytest -q`.
- A base change rebuilds the production image stage (about 70 s): check `/tmp/fl-up.log` if `up` fails.
- Run long commands with `nohup ... &` and wait with bounded polling of a log line. Never use a
  `pgrep -f`/`pkill -f` loop whose pattern matches its own command line.

**Definition of done for every stream:** the stream's code, tests and docs exist and are real; unit
tests pass; `bin/featctl validate` reports 0 findings at every start state; `rebase.sh` prints no
NEEDS HANDS; on the dev stack every reference scores 1 and every known-bad you added or touched
scores 0 on its `must_fail`; the confession search is clean; the size is measured.

**Log** (append to `sequences/featurely/GROWTH-LOG.md`, newest last):

```
## S<n> <name> (<date>)
- size: <before> -> <after> chars
- added: <paths>
- base contracts changed: <API / table / key changes>, and the golds and known-bads rebased for them
- tickets: <checks and known-bads added, request changes>
- checks run: <dev-stack results, gate, tests>
- open: <anything the next stream or the integration pass must know>
```

## Final integration pass (one agent, after S6)

1. `rebase.sh` from a clean scratch dir; resolve any NEEDS HANDS; confession search on every start
   state; size measured and recorded.
2. Harbor: `validate_ticket.py FT-0N --sequence sequences/featurely` for all eight,
   `validate_chain.py sequences/featurely --offline --paired`, and the base probe
   (`validate_ticket.py FTP-1 --sequence sequences/featurely/testing/base_probe`). Grading stays near
   5 minutes a step (ruling 8).
3. Reachability: `bash sequences/featurely/testing/reachability/run_all.sh` on the dev stack, plus
   probes for any new L or pressure fact (PF8 for FT-04, PF7 for FT-06); update its `RESULTS.md`.
4. Re-probe the forced tickets FT-03, FT-05, FT-07: `static_leak_probe.py prepare sequences/featurely
   FT-03 FT-05 FT-07 --runs 3 --out <featurely-only dir>`, then hand back "probe needed". When graded,
   run each patch's named `featctl publish` step before the grader (as in
   `testing/static_leak/v2/publish_step.sh`) and record it in `testing/static_leak/RESULTS.md`.
5. Update every ticket's `hints.md`, `testing/trace_metrics.yaml` (touchpoints for the growth
   consumers each ticket must keep whole), `sequence.toml`, the sequence `README.md`, and the
   "v2 build" section of `docs/design/featurely/HARDENING-V2.md` (sizes, labels, validation).
