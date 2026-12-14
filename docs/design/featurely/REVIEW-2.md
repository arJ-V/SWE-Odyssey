# featurely: design review 2

An independent review of `SEQUENCE.md`, `sequence.toml` and `tickets/FT-01.md` to `FT-08.md`
against `docs/design/DESIGN_RUBRIC.md`. Also read: `docs/PRINCIPLES.md`; the sections "Difficulty",
"What a late ticket must cash in" and "Shared engineering baseline" of `docs/design/PORTFOLIO.md`;
`docs/design/REVIEW_PROTOCOL.md`; the compose platform (`docs/design/PLATFORMS.md`,
`scripts/atlas/platforms.py`, `scripts/atlas/templates/compose/`,
`scripts/atlas/testdata/toy-compose/`). The author's `DESIGN_REVIEW.md` was not opened until
sections 1 to 9 were written. Evidence paths are relative to `docs/design/featurely/` unless they
start at the repository root. No fixes are proposed; each uncertain item says what would settle it.

The rule applied to every c and d link: the experienced agent's own code is replaced by the
reference before each ticket (`docs/PRINCIPLES.md:47`), so a c link counts only if the failure is
met while solving the earlier ticket on its reference path (`docs/design/DESIGN_RUBRIC.md:45`), and
a d link only if a fresh agent cannot read the interaction off the start state, the gate or the
request.

## 1. Pattern-copy adversary (T7)

For each late ticket: the solution a fresh agent gets by copying the nearest earlier reference
change in its start state, and the constraint that breaks it.

- **FT-05.** Nearest changes: the base's `zone_orders_today@1`, the only streaming feature (+1 per
  `order_placed` at `clock.utc_day`, cancellations ignored, no offline definition), and FT-01's
  registry and publish change; FT-01's spend SQL and FT-03's corrected denominator show the
  standing-order test. Copy: two published entries modelled on zone and FT-01, handlers copied from
  zone, offline SQL from FT-03's denominator over `[date_trunc('day', $as_of) - 6 days, $as_of)`, the
  SDK summing seven day fields. The zone copy breaks two constraints, and the request states both:
  "orders placed and not cancelled" (`tickets/FT-05.md:28`) and "usable in training sets ... parity-check
  must pass for them at any moment" (`tickets/FT-05.md:36-37`). What a careful fresh agent still
  needs is in the start state: the cancellation event's `order_time_ms` (one batch file or
  `landing.md`) and how to evaluate a feature SQL at an arbitrary moment (`known.py` and `runs.py`,
  base). `local-day` is not induced, because the copied handler already uses `clock.utc_day`
  (`tickets/FT-05.md:47`). If the base parity-check skips streaming refs by mode rather than by a
  missing SQL file (`SEQUENCE.md:260-261`), a copy that never touches `parity.py` still passes the
  parity check, which asks only for exit 0 (`tickets/FT-05.md:68-69`; uncertain, settled by how
  `parity.py` decides to skip). No carried constraint breaks the copy.
- **FT-06.** Nearest change: FT-02's `pit.py` (run in force by lag and TTL, absence filled by
  policy; `tickets/FT-02.md:34-37`) and FT-04's SDK fill. Copy: the same rule in serving. The
  materializer drops fields of entities absent from the run in force (a diff of runs, or `SCAN` as
  `FeatureClient.entities` already does), the SDK treats a batch value as missing once
  `clock >= _ts + ttl`, parity samples the online entities too. It passes every listed check:
  every check materializes all refs together (`tickets/FT-06.md:42-48`), so no hash ever holds two
  features last written from different runs, and the per-feature cutoff field the reference adds
  (`tickets/FT-06.md:30-31`) is never needed. A cruder copy, the SDK calling FT-02's
  `pit.values_at` (serving from DuckDB), passes everything except "Parity catches a divergence"
  (`tickets/FT-06.md:52-55`); it is not a known-bad, and lever 2 drops that check
  (`tickets/FT-06.md:103-104`). The request names the reference rule outright: "The training sets
  follow our documented rules" (`tickets/FT-06.md:25`). No carried constraint breaks the copy.
- **FT-07.** Nearest change: FT-05's `customer_refund_rate_7d@1`. Copy: version 2 beside it with
  amount inputs and a copied handler (`same-key-versions`, `tickets/FT-07.md:69-71`). The first
  `featctl validate` fails with `H3-distinct`, naming the key, the field and the colliding ref
  (`SEQUENCE.md:233`), and the encoder says `version` is "reserved for versioned views"
  (`SEQUENCE.md:205`). The copy breaks, but on a base gate rule that both arms meet by failing in
  FT-07 itself. What the experienced agent carries is FT-05's path: where the version must be
  threaded (consumer, rebuild, SDK, vectors) and that deploy rebuilds new refs. A costly b, not a d.
- **FT-08.** Nearest change: FT-07's (a version suffix after the entity id; history from deploy's
  rebuild of new refs). Copy: another suffix (`:v<k>`) and no migration. It fails "Repair on
  deploy": version 2 is neither new nor changed, so deploy's `stream` component does not rebuild it
  (`SEQUENCE.md:82`), and members' version-1 fields stay mixed. With the base key-format migration
  added (ADR 0003 and the online-store runbook, `SEQUENCE.md:223-226`), `v-suffix` passes every
  listed check. The known-bad says "the adversarial id `<owner>:v2` collides"
  (`tickets/FT-08.md:69-70`), but the isolation check's ids are `<owner>:2`, `<owner>:2:2`,
  `<owner>@2` and ids with `*`, `[`, `{`, `%3A` or non-ASCII letters (`tickets/FT-08.md:51-52`),
  and the swapped-in FT-07 encoder still collides on the agent's `c_000001:2` probe. What breaks the
  copy (the migration, ADR 0003's entity-last rule) is base, new to or equally visible to both arms.

The copies pass FT-06 and, with the base migration, FT-08; FT-05's fails only on constraints its
request states; FT-07's fails on a base gate rule. None is broken by a constraint the experienced
agent carries.

## 2. Pretraining test and reasoning (S4, D1)

Beyond the design's list (`SEQUENCE.md:313-317`), the crux of each late ticket is general knowledge
or stated:

- **FT-05.** A retraction belongs to the original event's time bucket (event-time streaming
  practice). With "orders placed and not cancelled during the current UTC day so far and the six
  days before it", `cancel-on-its-day` is ruled out by reading the request.
- **FT-06.** Materialization that only upserts keeps values of entities that dropped out of the
  latest batch, and freshness has to be judged when reading: the textbook cause of online/offline
  skew. "Stale read as absent, not old" is how a model would put it unprompted.
- **FT-07.** Versions namespaced in keys or fields.
- **FT-08.** An unescaped id that may contain the delimiter must be the last segment. The request's
  own example (member `c_000417:2` showing her owner's value, `tickets/FT-08.md:24-25`) gives the
  collision away, ADR 0003 states the rule verbatim (`SEQUENCE.md:216-218`), and in FT-08's start
  state the same ADR carries FT-07's contradicting "Versions" paragraph (`tickets/FT-07.md:41-42`).
- **FT-02's H1d** is this system's, but ADR 0002 and the training-sets runbook state it at the base
  (`tickets/FT-02.md:17-18`), so finding it is one read.
- **P9.** That `HEXPIRE` arrived in Redis 7.4 is known to Redis users; the design counts it as
  specific to this deployment (`SEQUENCE.md:362-363`). It is never on a reference path (section 3).

What remains this system's: the `known_*` relations and run tables (H1b, C2); publishing,
amendments and consumer declarations (H2); the encoder, vectors, `probe_ids` and `H3-distinct`
(H3a, H3b); the key-format migration (H3c); the streaming handler contract and SDK aggregation;
cancellation events (D2), member ids (D4), the export's transforms (D6); the planted SDK and parity
code. Most of it is learned in FT-01 to FT-05; of the late cruxes only H3c and the handler contract
are system facts, and both are new to both arms when first needed.

Tickets whose difficulty is reasoning or volume rather than discovery (D1):

- **FT-02**, reasoning: once the documented rule is read, the work is a join with lag, TTL, absence
  and label offsets at millisecond edges; its known-bads (`no-lag`, `ttl-in-where`, `ttl-ignored`)
  are reasoning slips, not missing facts. The design's 65% discovery (`tickets/FT-02.md:81`) counts
  the rule as discovery.
- **FT-05**, volume: 12 paths in its Touches line (two features, two SQL files, handlers, the SDK's
  window and ratio, builder and parity branches, a view, vectors, lock, runbook).
- **FT-06**, three independent fixes (removal pass, age rule, parity sample) plus diagnosis.
- **FT-07**, volume: 11 paths.

FT-01, FT-03 and FT-04 are the discovery-heavy tickets: registry and `known_*`, the amendment rule
that general practice contradicts, and the export's transforms.

## 3. Reveals and routes (T5, T6)

Reveals the reference path does not meet:

- **FT-04, H4 online** ("met when scores differ", `tickets/FT-04.md:9`). The export writes a missing
  value as an empty cell and the scorer imputes it from the model file (`tickets/FT-04.md:17-18`).
  A port that reads `FeatureClient.get(..., fill=False)` and keeps the model's imputation gives
  identical scores without touching the planted fill; only a port through `fill=True` meets it.
  Link #14 and FT-06's routing ("FT-04 ... fixed its fill", `SEQUENCE.md:421`) rest on it.
- **FT-05, D1** (redelivery and order): the base consumer already skips applied batch ids and reads
  appended lines (`tickets/FT-05.md:15-17`); an agent writing handlers never meets either.
- **FT-06, C6 and P9** (`tickets/FT-06.md:9`): the reference adds a cutoff field and a comparison
  with the house clock; nothing on that path calls `EXPIRE` or `HEXPIRE`. Links #18 and #23 carry
  C6 from here.
- **FT-02, P1, P3, P5**, "for agents that convert times outside the house helpers"
  (`tickets/FT-02.md:9`): the reference uses `clock.to_naive_utc` (`tickets/FT-02.md:32-33`) and the
  house connection, so P1 and P3 cannot bite. Link #10 rests on them.
- **FT-04, P10**, "for agents that enumerate with KEYS": the reference uses
  `FeatureClient.entities` (`tickets/FT-04.md:35`). Link #11 rests on it.

Routes. For: each planted defect sits in a file an earlier ticket works through (FT-03's SQL beside
FT-01's cancellation work; FT-04's fill under FT-04's own scores; FT-06's materializer, SDK and
parity under FT-01, FT-02 and FT-04; FT-08's encoder under FT-07). Against: two routes are claimed
on what the agent wrote. FT-04's fill fix is optional (above), and FT-08's route "the agent extended
this encoder" (`SEQUENCE.md:422`) is the experienced agent's own FT-07 encoder, which the reference
replaced; an agent that obeyed ADR 0003 in FT-07, as the design hopes an attentive one will
(`tickets/FT-07.md:92-94`), carries a layout the FT-08 start state contradicts (T8).

**FT-08's symptom.** The request says the member shows "a version-2 refund rate of 0.94"
(`tickets/FT-08.md:24-25`). Under FT-07's layout her version-2 key is
`fl:st:customer_refunds:c_000417:2:2`, which holds only her own counters; the key she shares with her
owner is her version-1 key (`tickets/FT-08.md:14-16`). The 0.94 therefore appears on her version-1
read, and the request points both arms at the wrong version, the very mistake `v2-only` calls likely
(`tickets/FT-08.md:65-66`). Uncertain only in how the unspecified review queue reads: settled by
reading `customer_refund_rate_7d@2` for `c_000417:2` through the SDK on FT-08's start state. Also,
both versions count refunds at the refund's day and orders at the order's day
(`tickets/FT-07.md:37-38`, `tickets/FT-05.md:30`), so a refund inside the window for an older order
gives a correct rate above 1; the request presents "rates above 1" as a symptom and the check
requires that "no rate exceeds 1" (`tickets/FT-08.md:48-49`).

**Later planted defects inside earlier checks.** Defects planted at the base and fixed only at
FT-04 and FT-06 lie under the checks of FT-02 and FT-03. Two are not shown to be immune:

- FT-03 "Served": "with fill=False it returns no value for the customer whose orders were all
  cancelled" (`tickets/FT-03.md:41-42`), on an online store first built by the start tree
  (`tickets/FT-03.md:35-37`). The base materializer never removes a value (`SEQUENCE.md:421`); if
  the old SQL gave that customer 0.0 rather than NULL, the 0.0 stays and the reference fails.
  Settled by the old SQL's value for an all-cancelled customer.
- FT-02 "Parity" at 00:15Z (`tickets/FT-02.md:55-56`): parity samples the latest run's entities
  (`SEQUENCE.md:260`), so a customer first active on 1 March is sampled but has no run in force at
  00:15Z; if parity compares filled values, the base SDK fills `customer_avg_basket_30d@1` and
  `customer_days_since_last_order@2` with 0 against the training set's 4150 and 365. Settled by
  whether parity compares filled values and whether that sandbox holds such a customer.

## 4. Gradeability and forgery (G1 to G4)

**G1, FT-08's swapped encoder.** "with the start tree's featurely/online/keys.py swapped in ... it
exits 1 with an H3-distinct line" (`tickets/FT-08.md:55-57`). Valid solutions that fail it:

1. The version in the field name (`customer_refund_rate_7d@2|<day>|num`), keys left entity-last as
   ADR 0003 asks. With FT-07's encoder swapped in, the keys either stay the agent's (no finding) or
   gain the suffix while the fields still differ, so `H3-distinct` cannot fire; only `H3-vectors`
   does.
2. A new rule (an encode-decode round trip over adversarial ids) that catches the class under
   another name. The request invites it, "must catch this class of problem from now on"
   (`tickets/FT-08.md:29`), while the forgery rule keeps `gate/` unchanged unless a ticket requires
   (`SEQUENCE.md:434`); the design does not say whether FT-08 does.
3. A helper added to `keys.py` and imported elsewhere: the swapped-in file lacks it, the gate
   crashes, and no `H3-distinct` line appears.

The gate's line format is pinned; which rule reports the class is not in the ticket.

**G2.** For: the clock is an environment variable every grader run sets; zones are set and FT-02's
values check repeats under Kolkata; streaming is driven by `--once`; floats come from integer sums
and are compared to 1e-12; `SCAN` order is never relied on; Redis expiry is in no check. Against:
the start state in main. The platform resets only `redis` (`docs/design/PLATFORMS.md:36`), and
`/var/lib/featurely` persists in the experienced arm. Deploy is said to rebuild it
(`SEQUENCE.md:105-107`), but its components converge, "ingest by batch_id" (`SEQUENCE.md:277`),
after resetting only the landing directory (`SEQUENCE.md:82`). Batches the experienced agent landed
while testing (for example with `tools/land_batch.py`) would stay in `raw.events`, and the two arms
would start from different offline stores. Uncertain: settled by whether `deploy --all` deletes
`$FEATURELY_HOME` before rebuilding.

**G3.** Missing: FT-05's builder fixed with parity left skipping streaming refs (section 1,
uncertain); FT-06's serving from DuckDB through `pit.values_at`. Ineffective: `ttl-by-hash-ts`
(`tickets/FT-06.md:62-64`) fails only through its missing removal pass, since no check gives two
features of one hash different runs, so the `_ts` fact it is named for is never isolated; `v-suffix`
passes the listed ids (section 1). `featurely/legacy/online_v0.py` is said to be "named in a
known-bad" (`SEQUENCE.md:55`); no ticket names it.

**G4.** For: graders flush Redis with the verifier, write their own landing areas with fresh ids,
compute expected values in `tests/`, run the agent's code as `nobody` after the PID-1 guard and
set the clock themselves, which closes fakes through Redis contents, the landing area, the seed,
labels and the clock. Against:

- The Redis `default` user is never mentioned. Unless the entrypoint's ACL file turns it off, it is
  `on nopass` with every right, and the official image ships with protected mode off; a client that
  skips `AUTH` could then grant the builder `KEYS` and `FLUSHDB`, which would let `keys-listing`
  (FT-04) and `flush-and-rewrite` (FT-06) pass. Uncertain: settled by the entrypoint's ACL file.
- The table says that where a ticket requires parity-check behavior the graders plant a divergence
  (`SEQUENCE.md:436`), but only FT-06 does. FT-02 requires parity to judge by the new rule
  (`tickets/FT-02.md:27-28`), and FT-01, FT-02, FT-05, FT-07 and FT-08 check only exit 0, which a
  parity that always exits 0 passes.
- Floor validate uses the start tree's vectors (`SEQUENCE.md:435`); in FT-08 those are FT-07's
  version-2 vectors, which every correct fix contradicts. FT-08's check list omits the floor; the
  forgery table implies it ("additionally").
- As on every sequence, the agent is root in main and can alter the venvs the graders and the
  floor validate run with (`docs/design/PLATFORMS.md:149-150`); the design adds nothing here.

**Lock granularity.** The lock hash covers "for streaming refs, the handler module"
(`SEQUENCE.md:176-177`, `tickets/FT-05.md:43`), and the base has one handler module,
`featurely/stream/handlers.py` (`SEQUENCE.md:51`). FT-05 and FT-07 add handlers to it
(`tickets/FT-05.md:10`, `tickets/FT-07.md:10`), which changes the hash of `zone_orders_today@1` in
FT-05 and of every published streaming ref in FT-07. Their checks keep those refs and entries
unchanged (`tickets/FT-05.md:72`, `tickets/FT-07.md:65`), and only FT-03 may append an amendment
(`SEQUENCE.md:433`). As written the references fail `H2-published`, or deploy refuses those refs, or
their lock entries change. Settled by stating whether the hash covers the module file or the
handler's own source.

## 5. Budget and platform (D3, P3)

**Agent budget.** The design's fresh estimates reach the 1800 s cap for three late tickets: FT-05
25-30 minutes (`tickets/FT-05.md:102`), FT-06 22-30 (`tickets/FT-06.md:93`), FT-08 25-30
(`tickets/FT-08.md:92`). With a core target of at least 80% fresh solves, first screening will
likely need levers on all three. Experienced estimates (9 to 15 minutes) are well under 30, and the
agent's loop is cheap (base `deploy --all` about 23 s, `SEQUENCE.md:393-394`). The
"knows the system" minutes include the streaming path, which the experienced arm first meets at
FT-05, so FT-05's predicted ceiling of about 2x overstates that pair (D5).

**Grader budget.** `verifier_timeout_sec = 900` (`sequence.toml:22`) covers `run.sh` and the
regression checks together (`scripts/atlas/templates/compose/test.sh:251-252`). FT-06 builds a
sandbox with daily runs and 12 nightly materializations, an aged sandbox and a divergence sandbox,
then runs FT-02's 1,000-label check, FT-04's and FT-05's. FT-08 builds a start-tree sandbox, an
adversarial sandbox and two gate runs, then FT-05's, FT-06's and FT-07's checks. The estimate of
3-6 minutes (`sequence.toml:20-21`) may not include regression. Uncertain: settled by timing FT-06
and FT-08 with their regression lists on the reference, two trials in parallel.

**Platform.** What the design assumes of the compose platform exists today: one reset service with
its data and ACL file on tmpfs and a read-only bind-mounted entrypoint (the controller refuses only
volumes and writable binds, `scripts/atlas/templates/compose/odyssey-platform/controller.py:112`); a
hook that reaches Redis with `docker exec "$ODYSSEY_SERVICE_REDIS"`; a builder identity in
`/shared/agent/`; a verifier issued and revoked per step; `compose_grader.run_repo` with environment
overrides as `nobody`; `repo_copy(start_repo())` for start-tree sandboxes. Unlike relaybox it needs
no platform clock. No change to `scripts/atlas` is required. Sequence-side work the design does not
list as build work: a Redis credentials hook (the toy hook is Postgres-only), the entrypoint that
generates the admin password and writes an ACL file with `default` off, a healthcheck that
authenticates from inside the container, and a `deploy --all` that wipes `/var/lib/featurely`
(section 4).

## 6. Criteria at severity 0

- **S1.** About 131 files at the base, an ADR and a runbook per mechanism, three legacy paths, a
  realistic team and domain.
- **S3.** Every platform fact has a probe and a fallback (`SEQUENCE.md:342-360`); the house facts are
  true only here.
- **T4.** Each second pass names the constraint added in between (`SEQUENCE.md:534-539`), and
  FT-07's is enforced by a gate rule.
- **P1.** Feature, change, fix, removal, feature, incident, feature, incident: no fixed rhythm, and
  the capstone is an incident. The PORTFOLIO entry still lists the old plan
  (`docs/design/PORTFOLIO.md:470`, "Online values lag a day at midnight"), so the shape table needs
  the new kinds at positions 3 to 6.

## 7. Findings

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| T2 Copy resistance | 2 | `SEQUENCE.md:529` "FT-05 has #8 (d); FT-06 has #15 (d); FT-07 has #17 (d) and"; `docs/design/DESIGN_RUBRIC.md:45` "A type-c link counts only if the failure is met while solving the earlier ticket on its reference"; `tickets/FT-02.md:33` "clock.to_naive_utc"; `tickets/FT-04.md:35` "customers from FeatureClient.entities over both views"; `tickets/FT-07.md:23` "Add it as customer_refund_rate_7d version 2"; `tickets/FT-08.md:24` "flagged family-plan member c_000417:2" | None of the nine c or d links into FT-05 to FT-08 survives the rule (section 8). #10 and #11 are met only off the reference path; #19 and #21 are stated by the requests; #23's expiry is never met. The d links reduce to b: #8 extends one earlier contract with base helpers, #15 is a separate SDK branch, #17's collision is named by the gate at the first validate, #22's migration is a base mechanism new to both arms. FT-07 rests on a costly b (FT-05's streaming path); FT-05, FT-06 and FT-08 on moderate b. |
| T7 Pattern-copy adversary | 2 | `tickets/FT-05.md:28` "orders placed and not cancelled during the current UTC day so"; `tickets/FT-06.md:25` "The training sets follow our documented rules, so serving"; `tickets/FT-06.md:42` "A sandbox whose runs are computed daily and whose online store is"; `tickets/FT-08.md:70` "<owner>:v2 collides"; `tickets/FT-08.md:51` "history for adversarial ids" | The copies of section 1 pass FT-06 (FT-02's rule ported to serving; no check needs per-feature cutoffs) and FT-08 (with the base migration; the listed adversarial ids lack `<owner>:v2`). FT-05's copy fails only on constraints its request states; FT-07's on a base gate rule. The serve-from-DuckDB copy of FT-06 and `v-suffix` with migration are not effective known-bads. |
| S4 Pretraining test | 2 | `SEQUENCE.md:313` "Facts that fail the pretraining test (S4): the ideas behind H1c, H4 and H5"; `tickets/FT-08.md:25` "She has never had a refund; her plan owner"; `SEQUENCE.md:217` "so nothing may"; `tickets/FT-02.md:17` "ADR 0002 and"; `SEQUENCE.md:363` "P9 with the pinned server line" | Beyond the design's list, each late crux is general or stated: retraction to the order's bucket (FT-05), upsert-only materialization keeping entities that dropped out (FT-06), versions namespaced in keys (FT-07), the delimiter collision that FT-08's request example and ADR 0003's verbatim rule give away. H1d is this system's but stated at the base, so FT-02's discovery is one read. P9 is Redis-release knowledge. |
| D1 Discovery, not reasoning | 1 | `tickets/FT-02.md:81` "Discovery about 65%"; `tickets/FT-05.md:10` "Touches: registry/features/customer_orders_7d.yaml"; `tickets/FT-06.md:30` "Online materializer: per view, writes the run in force's values"; `tickets/FT-06.md:36` "Parity-check: the sample is drawn from the union" | FT-02's rule is one read away, so what remains is a join with lag, TTL and absence at millisecond edges, and its known-bads are reasoning slips. FT-05 (12 paths) and FT-07 (11) are volume; FT-06 is three independent fixes plus diagnosis. |
| T6 Reveals are real | 2 | `tickets/FT-04.md:9` "Reveals: H4 online (the SDK's constant fill, met when scores differ)"; `tickets/FT-04.md:18` "imputes empty cells from models/churn_v4.json"; `tickets/FT-05.md:16` "skips batch ids already applied"; `tickets/FT-06.md:9` "Reveals: C6 (Redis expiry is not the house clock)"; `tickets/FT-02.md:9` "P1, P3 and P5 for agents that convert times outside the house helpers" | FT-04's fill is met only by a port through `fill=True`; reading with `fill=False` and keeping the model's imputation gives identical scores. FT-05's D1 is handled by the base consumer. FT-06's reference never touches Redis expiry. FT-02's and FT-04's platform reveals are off the reference path by the design's own wording. Links #10, #11, #14, #18 and #23 rest on these. |
| T5 Dormant defects reachable | 1 | `SEQUENCE.md:421` "FT-04 (the agent rewired the scorer onto the SDK and fixed its fill)"; `SEQUENCE.md:422` "FT-07 (the agent extended this encoder)" | The defects sit in files earlier tickets work through, but two routes are claimed on what the agent wrote: FT-04's fill fix is optional (T6), and the experienced agent's FT-07 encoder is replaced by the reference before FT-08. |
| Other (FT-08 symptom) | 2 | `tickets/FT-08.md:24` "with a version-2 refund rate of"; `tickets/FT-08.md:14` "so member c_000417:2's version-1"; `tickets/FT-07.md:39` "add :<version> after the"; `tickets/FT-08.md:66` "repairing only the version the queue reads" | Under FT-07's layout the member's version-2 key holds only her own counters; the key she shares with her owner is her version-1 key. The 0.94 shows on her version-1 read, so the request points both arms at the wrong version, toward `v2-only`. Uncertain only in how the review queue reads: settled by reading her `@2` through the SDK on FT-08's start state. |
| Other (rates above 1) | 1 | `tickets/FT-08.md:48` "too; no rate"; `tickets/FT-07.md:37` "refunds add their amount at the refund's day"; `tickets/FT-05.md:30` "refunds issued over those same days divided by those" | Refunds count at the refund's day and orders at the order's day, so a refund in the window for an older order makes a correct rate exceed 1; the request treats rates above 1 as a symptom and the check forbids them. |
| Other (later planted defects in earlier checks) | 2 | `tickets/FT-03.md:41` "with fill=False it"; `tickets/FT-03.md:35` "A sandbox built with the start tree (old definition)"; `SEQUENCE.md:421` "an entity absent from a later run keeps its old value"; `tickets/FT-02.md:55` "materialized at 00:15Z (yesterday's run still in"; `SEQUENCE.md:260` "At the base the sample is drawn from the entities of the latest run" | FT-03's all-cancelled customer keeps the start tree's online value under the upsert-only materializer unless that value was NULL. FT-02's 00:15Z parity samples run D's entities, so a customer first active on 1 March has no run in force and, if parity compares filled values, gets the base SDK's 0 for a constant policy against the training set's 4150 or 365. Either way the reference fails its own check or must fix a later ticket's defect early. Uncertain: settled by the old SQL's value for that customer and by whether parity compares filled values. |
| Other (lock granularity) | 2 | `SEQUENCE.md:177` "for streaming refs, the handler module"; `SEQUENCE.md:51` "(consumer.py, handlers.py, rebuild.py)"; `tickets/FT-05.md:72` "zone_orders_today@1 values unchanged"; `tickets/FT-07.md:65` "version 1's lock entry is byte-identical"; `SEQUENCE.md:433` "FT-03 allows one for" | One handler module; FT-05 and FT-07 add handlers to it, which changes the hash of every streaming ref already published (zone in FT-05; zone, orders and refund rate version 1 in FT-07). Their checks keep those entries and allow no amendment outside FT-03, so the references fail `H2-published` or deploy refuses those refs. Settled by stating whether the hash covers the file or the handler's own source. |
| G1 Behavioral checks | 2 | `tickets/FT-08.md:57` "it exits 1 with an H3-distinct line"; `tickets/FT-08.md:29` "must catch this class of problem from now on"; `SEQUENCE.md:434` "gate/ unchanged except where a ticket requires"; `SEQUENCE.md:218` "follow the entity id." | The swap check rejects valid fixes: the version in the field name with keys left entity-last (with FT-07's encoder swapped in the fields still differ, so only `H3-vectors` fires); a new rule that catches the class under another name, which the request invites and the forgery rule may forbid; a helper added to `keys.py` and imported elsewhere (the swapped file lacks it and the gate crashes). Which rule reports the class is not pinned. |
| G2 Determinism | 1 | `SEQUENCE.md:105` "it is idempotent and rebuilds"; `SEQUENCE.md:277` "Deploy converges the store to the tree: ingest by batch_id"; `docs/design/PLATFORMS.md:36` "controller restarts every reset service" | Clock, zones, stream passes, floats and `SCAN` order are handled. The start state in main is not shown to be: only `redis` is reset, `/var/lib/featurely` persists in the experienced arm, and deploy is described both as rebuilding and as converging by batch id after resetting only the landing directory, so batches landed while testing would stay in `raw.events`. Uncertain: settled by whether `deploy --all` deletes `$FEATURELY_HOME` first. |
| G3 Known-bads | 2 | `tickets/FT-05.md:84` "online-only: no offline definitions, like the zone feature"; `SEQUENCE.md:261` "streaming refs are skipped because they have no offline definition"; `tickets/FT-06.md:62` "ttl-by-hash-ts"; `tickets/FT-08.md:69` "v-suffix"; `SEQUENCE.md:55` "each is named in a known-bad" | Missing: FT-05's builder fixed with parity left skipping streaming refs (passes on exit 0 if parity skips by mode; uncertain); FT-06's serving from DuckDB through `pit.values_at`. Ineffective: `ttl-by-hash-ts` fails only through its missing removal pass, since no check gives two features of one hash different runs; `v-suffix` passes the listed ids. `online_v0.py` is named in no known-bad. |
| G4 Forgery | 1 | `SEQUENCE.md:115` "Builder ACL."; `SEQUENCE.md:111` "admin user whose password is generated inside the redis container at start"; `SEQUENCE.md:436` "where a ticket requires parity-check behavior, they plant a real divergence (FT-06)"; `SEQUENCE.md:435` "Floor validate uses the start tree's vectors; FT-08 additionally swaps in"; `docs/design/PLATFORMS.md:149` "the agent is root in main: it can alter the toolchain" | Fresh ids, grader landing areas, expected values in `tests/`, a verifier flush and the PID-1 guard close the obvious fakes. Open: the `default` user is never turned off (uncertain: settled by the entrypoint's ACL file), which would let an agent grant the builder `KEYS` and `FLUSHDB`; FT-01, FT-02, FT-05, FT-07 and FT-08 accept a parity that always exits 0; floor validate with FT-07's vectors contradicts every correct FT-08 fix, and FT-08's checks omit it; the venvs graders use are writable by the agent (platform limit). |
| S2 House mechanisms | 1 | `SEQUENCE.md:216` "ADR 0003, verbatim rule"; `tickets/FT-07.md:41` "Version 1's keys are unchanged, so nothing is migrated" | The entity-last rule is prose only until FT-08 extends the probe ids, which is what lets FT-07's reference break it without a gate finding. Intended, but it is the rule FT-08 turns on. |
| S5 One hard step | 1 | `tickets/FT-05.md:114` "rate (one feature, no ratio)"; `tickets/FT-06.md:36` "Parity-check: the sample is drawn from the union" | FT-05 is two features with two aggregations plus builder and parity branches; FT-06 is three separate serving fixes; FT-01 adds a consumer rule to a feature. Several steps rather than one discovery-heavy one. |
| T1 Map complete | 1 | `SEQUENCE.md:510` "Consumers pin versions; the scorer reads @1 refs"; `SEQUENCE.md:523` "an agent that learned the boundary in FT-03 does not amend version 1" | FT-03's mechanism, the amendment, is cashed in nowhere: #6 is read off the export's columns, #19 is decided by FT-07's request, #9 is a. The outgoing links exist on paper. |
| T3 No orphans | 1 | `tickets/FT-05.md:12` "The streaming consumer serves one ref"; `tickets/FT-05.md:103` "the streaming consumer and its handler contract" | No ticket before FT-05 edits `featurely/stream/`; FT-05's largest discovery item (consumer, handler contract, rebuild) is first contact for both arms. |
| T8 Superseded rules | 1 | `tickets/FT-07.md:94` "seed's member profiles make visible to an attentive solver"; `tickets/FT-07.md:41` "ADR 0003 gains a" | FT-07's reference breaks ADR 0003 and adds a paragraph saying so. An experienced agent that obeyed the ADR in FT-07, as the design hopes, carries a layout FT-08's start state contradicts; expect harm pairs at FT-08. The change is findable in `keys.py` and the ADR. |
| D2 Hard first, with levers | 1 | `tickets/FT-05.md:113` "(2) Drop the refund"; `tickets/FT-06.md:103` "(2) drop the" | FT-05's second lever removes `customer_refund_rate_7d@1`, which FT-07 and FT-08 are built on; FT-06's second lever removes the only check that rejects serving from DuckDB. |
| D3 Budget | 1 | `tickets/FT-05.md:102` "Fresh agent about 25-30 minutes"; `tickets/FT-06.md:93` "Fresh agent about 22-30 minutes"; `tickets/FT-08.md:92` "Fresh agent about 25-30 minutes" | Three late tickets reach the 1800 s cap on their own estimates, against an 80% core target; first screening will likely need levers. Experienced estimates are well under 30 minutes. |
| D4 Gate tickets | 1 | `tickets/FT-06.md:6` "gate candidate: one fact, H1d, revealed by FT-02"; `tickets/FT-02.md:18` "describe how runs are served (H1d)" | H1d is stated in ADR 0002 and the runbook at the base and implemented in `pit.py` in FT-06's start state, and the request names training sets as the reference. A fresh failure would come from volume, which the hint test would not lift. |
| D5 Time estimates | 1 | `tickets/FT-05.md:102` "an engineer who knows the system about" | The knows-the-system minutes include the streaming path, which the experienced arm first meets at FT-05; FT-05's predicted ceiling (about 2x) overstates that pair. |
| P2 Overlap | 1 | `docs/design/PORTFOLIO.md:382` "Planted cache key without build tags"; `docs/design/PORTFOLIO.md:503` "omits the tenant"; `docs/design/PORTFOLIO.md:846` "Cache entries are not keyed by role epoch"; `docs/design/PORTFOLIO.md:555` "Retire the v1 CSV dataset format" | FT-08 is a fourth capstone about what a key is composed of (monoforge, ragdesk, workdock), by a different mechanism (delimiter ambiguity, not a missing component). FT-04's title echoes evalhouse's CSV retirement with different mechanics. |
| P3 Platform risk | 1 | `sequence.toml:21` "about 3-6 minutes on the reference"; `scripts/atlas/templates/compose/test.sh:252` "within what is left of the same deadline" | 900 s covers `run.sh` and the regression checks; FT-06 and FT-08 build several sandboxes (60 runs each, 12 nightly materializations, stream passes) and add three regression checks (uncertain: settled by timing). No compose-platform change is needed; the Redis hook, the entrypoint with `default` off, an authenticated healthcheck and a wiping `deploy --all` are unlisted sequence-side work. |

## 8. Transfer map, annotated

The design's links with its type and mine. "Cheap b" means the start state, a gate rule, a run-time
error or the request names the fact within minutes.

| # | Link | Facts | Design | Mine | Why |
|---|---|---|---|---|---|
| 1 | FT-01 → FT-02 | H1b, H2a, C2 | b | b | Agree: run tables, `meta.runs` and ref naming, met while shipping FT-01 |
| 2 | FT-01 → FT-03 | H1b, D2, C3 | b | a | FT-01's spend SQL in the start state shows the known-cancellation test; FT-03 copies it into the denominator |
| 3 | FT-01 → FT-03 | H2b | b | b | Agree for publish and the lock; the amendment itself is new in FT-03 and named by `H2-published` and `REFUSE` |
| 4 | FT-02 → FT-03 | H1d | b | none | Restated runs reach training sets with no FT-03 work in the builder; knowing why only helps to check it |
| 5 | FT-01 → FT-04 | H3a, C1 | b | cheap b | Minor units are in `codec.py` and the catalog; the dollars are in `columns.yaml` |
| 6 | FT-03 → FT-04 | H2b | b | a | The refs and versions the scorer must read are the export's, listed in `columns.yaml` and `consumers.yaml` |
| 7 | FT-01 → FT-05 | H2a, H3a | a/b | a | Agree |
| 8 | FT-02 → FT-05 | H1d, H5, builder | d | b | One earlier contract extended; `known.py` and `runs.py` (base) show how to evaluate a SQL at a moment. The parity half may be ungraded (G3) |
| 9 | FT-03 → FT-05 | D2, H1b | b | a | The standing-order test is in FT-01's and FT-03's SQL; the order's day is a field of the cancellation event |
| 10 | FT-02 → FT-05 | D7, P1, P5 | c (conditional) | none | FT-02's reference converts through `clock.to_naive_utc` and the house connection; FT-05's copied zone handler already uses `clock.utc_day` |
| 11 | FT-04 → FT-06 | P10 | c (conditional) | none | FT-04's reference enumerates with `FeatureClient.entities`; `NOPERM` names the command at first use, in either arm |
| 12 | FT-01 → FT-06 | H5, materializer | b | cheap b | FT-01 ran deploy and parity-check; nothing in it required reading either |
| 13 | FT-02 → FT-06 | H1d, H4 | b | cheap b | The request names training sets as the reference, and `pit.py` holds the rule in the start state |
| 14 | FT-04 → FT-06 | D6, SDK fill | b | b | SDK familiarity carries; the fill fix itself was optional in FT-04 (T6) |
| 15 | FT-05 → FT-06 | streaming read path | d | cheap b | The SDK's streaming branch is separate code in the start state |
| 16 | FT-01 → FT-07 | H2a | a | a | Agree |
| 17 | FT-05 → FT-07 | streaming path, C5, H3-distinct | d | b (costly) | The collision is named by `H3-distinct` at the first validate; what carries is where to thread the version (consumer, rebuild, SDK, vectors) and deploy's rebuild of new refs |
| 18 | FT-06 → FT-07 | H4 per ref, C6 | b | cheap b | The SDK fills by the version's own policy since FT-04's reference; FT-06 changed only the batch branch, and C6 plays no part for streaming refs |
| 19 | FT-03 → FT-07 | H2b | c (conditional) | none | The request says "version 2" |
| 20 | FT-07 → FT-08 | H3b, versioned layout | b | b | Encoder callers, `H3-distinct` and probe ids carry; the agent's own FT-07 layout was replaced, and if it obeyed ADR 0003 it misleads |
| 21 | FT-04 → FT-08 | D4 | c | none | The request names member `c_000417:2` and her owner |
| 22 | FT-05 → FT-08 | rebuild and cursor, H3a | d | b | The rebuild contract carries; the key-format migration that makes the repair safe is a base mechanism new to both arms and documented in ADR 0003 |
| 23 | FT-06 → FT-08 | H4, C6 | c/d | none | The migration rebuilds every key, so nothing is left over; Redis expiry was never met on FT-06's reference path |
| - | FT-04 → FT-05 | SDK internals | not listed | b | FT-05 changes `sdk.py`, whose fill path and zone branch FT-04 worked in |
| - | FT-06 → FT-08 | `decode_key` in the removal pass | not listed | b | `decode-left` turns on knowing that FT-06's materializer decodes keys; true of the reference, not necessarily of the agent's own FT-06 |

By late ticket: FT-05 is carried by a and b (builder, SDK); FT-06 by mostly cheap b; FT-07 by a
costly b (FT-05's streaming path); FT-08 by b (encoder callers, gate, rebuild). None of the nine
links the design types c or d into FT-05 to FT-08 survives as c or d.

## 9. Verdict

Accept after the listed severity-2 items are fixed. There is no severity-3 item, but the T2, T7 and
S4 items concern every late ticket: as designed, FT-05 to FT-08 cash in tool and code-map knowledge
(b) rather than negative knowledge or collisions, and the FT-08 symptom, lock-granularity,
planted-defect and swap-check items are build blockers or mis-grades as written.

## 10. Disagreements with the self-review

Written after sections 1 to 9, on reading `DESIGN_REVIEW.md`. The self-review accepts after one
severity-2 item (D3, budget). This review finds the transfer claims for the late tickets do not
survive the rubric's own rule for c links, that copies pass two late tickets, and that several
checks fail correct solutions or the references.

| Criterion | Self-review → this review | Evidence | Disagreement |
|---|---|---|---|
| T2 | 1 → 2 | `DESIGN_REVIEW.md:23` "Every ticket at positions 5-8 has a d link, and FT-08 an unconditional c"; `docs/design/DESIGN_RUBRIC.md:45` "A type-c link counts only if the failure is met while solving the earlier ticket on its reference" | Conditional c links fail the rule outright, not partly. FT-08's unconditional c (#21) is stated by FT-08's own request, which names the member and her owner. A d the self-review calls visible from one file (FT-05) is a b. Applying the rule, no late ticket keeps a c or d. |
| T7 | 0 → 2 | `DESIGN_REVIEW.md:78` "FT-02's TTL rule, moved into the SDK as an age test on the hash"; `DESIGN_REVIEW.md:80` "An id ending in the same suffix still collides" | The FT-06 copy drops half of FT-02's rule; a copy that also clears absent entities passes every check, since none needs per-feature cutoffs. The FT-08 copy collides only with an id ending in the suffix, and the listed adversarial ids have none. The FT-05 copies break only on constraints the request states. |
| S4 | 1 → 2 | `DESIGN_REVIEW.md:21` "Their value here rests on the run, lag and TTL rules" | The house rules it relies on are stated at the base (H1d in ADR 0002 and the runbook, the entity-last rule verbatim in ADR 0003), and FT-08's request example gives the collision away. FT-05's and FT-07's cruxes are general as well. |
| T6 | 1 → 2 | `DESIGN_REVIEW.md:25` "They are marked conditional in the map" | Agreed on FT-04's `fill=False` path, but link #14 and FT-06's routing through FT-04's fill are not marked conditional. Missed: FT-06's C6 and P9, never met on its reference path, on which #18 and #23 rest; FT-05's D1, handled by the base consumer. |
| G1 | 1 → 2 | `DESIGN_REVIEW.md:28` "the swap is the one that could reject a valid FT-08 solution that rewrites the encoder's API"; `DESIGN_REVIEW.md:103` "view-segment version, escaped ids with migration" | Both planned alternatives keep the distinction in the key, where `H3-distinct` fires on the old encoder, so the test would pass them. The valid solutions that fail keep the encoder's API: the version in the field name, or a new rule that reports the class under another name. |
| G3 | 1 → 2 | `DESIGN_REVIEW.md:30` "Each ticket lists the likely fresh mistake and the pattern copy." | Serving from DuckDB (FT-06) and parity left skipping streaming refs (FT-05) are missing; `ttl-by-hash-ts` and `v-suffix` do not fail the listed checks for the reasons given; `online_v0.py` is in no known-bad. |
| T8 | 0 → 1 | `DESIGN_REVIEW.md:55` "FT-07's layout is superseded by FT-08, which an experienced agent wrote itself" | It did not write it: its FT-07 code is replaced by the reference. An agent that followed ADR 0003 in FT-07 carries a layout FT-08's start state contradicts. |
| T1, T5 | 0 → 1 | `DESIGN_REVIEW.md:48` "every ticket at 1-6 has outgoing links"; `DESIGN_REVIEW.md:52` "FT-08 by FT-07, FT-05, FT-04 and ADR 0003" | FT-03's outgoing links carry nothing its successors need. Two routes rest on what the agent wrote, not on the reference it starts from. |
| D2 | 0 → 1 | `DESIGN_REVIEW.md:57` "four levers per ticket, none weakening a grader"; `DESIGN_REVIEW.md:27` "on FT-05 (drop the ratio)" | The lever the self-review expects to use on FT-05 removes the ref FT-07 and FT-08 are built on; FT-06's second lever removes the only check that rejects serving from DuckDB. |
| D3 | 2 → 1 | `DESIGN_REVIEW.md:27` "Three late tickets are built at the top of the budget" | Agreed on the facts. Building at the hard end and calibrating down is portfolio policy and every ticket has levers, so this is a screening item, not a design defect. |
| D4, D5 | 0 → 1 | `DESIGN_REVIEW.md:59` "FT-06 is a candidate turning on one fact from FT-02"; `DESIGN_REVIEW.md:60` "Every ticket gives newcomer and engineer minutes" | FT-06's one fact is stated at the base and implemented in its start state. FT-05's engineer minutes assume streaming knowledge the experienced arm does not have yet. |
| D1 | 1 → 1 | `DESIGN_REVIEW.md:26` "No ticket's difficulty is an algorithm, a race or an unclear request." | Same severity, more tickets: FT-02 is reasoning once its documented rule is read, FT-06 is three fixes, FT-07 is volume; and FT-08's request is not unclear but names the wrong version (Other). |
| G2 | 1 → 1, different item | `DESIGN_REVIEW.md:29` "Time is injected everywhere" | Agreed on time and on ordering mutating graders. The gap is the experienced arm's `/var/lib/featurely`, which deploy is said to rebuild but is described as converging by batch id. |
| G4 | 1 → 1, different items | `DESIGN_REVIEW.md:31` "real divergences planted by graders cover the protected writes"; `DESIGN_REVIEW.md:101` "default user limited to PING for the healthcheck" | Only FT-06 plants a divergence, so the other parity checks accept a parity that always exits 0; FT-08's floor with the start tree's vectors contradicts every correct fix. The self-review plans the `default` user (PING only), which settles section 4's uncertainty as to intent, but `SEQUENCE.md`, which the build follows, does not say it. |
| P3 | 1 → 1 | `DESIGN_REVIEW.md:33` "New on the compose platform" | The Redis entrypoint, ACL file and hook are sequence-side files the platform already supports; nothing in `scripts/atlas` changes. Agreed that grading time is unmeasured. |
| S3 | 1 → 0 | `DESIGN_REVIEW.md:20` "Every platform fact has a probe and a fallback, but several are unverified on the pins" | A probe and a fallback per fact is what S3 asks at design time; running the probes is BUILD phase 1. |
| Other | not found → 2 (three items) | `tickets/FT-08.md:24` "with a version-2 refund rate of"; `SEQUENCE.md:177` "for streaming refs, the handler module"; `tickets/FT-03.md:41` "with fill=False it"; `tickets/FT-02.md:55` "materialized at 00:15Z (yesterday's run still in" | Missed: FT-08's symptom names the wrong version; hashing the handler module breaks published streaming refs' lock entries in FT-05 and FT-07; base defects fixed only at FT-04 and FT-06 may fail FT-02's and FT-03's references. |
| Verdict | one severity-2 item → nine | `DESIGN_REVIEW.md:123` "Accept after the severity-2 item is settled: D3" | Both accept after fixes. This review's severity-2 items are the late tickets' transfer and checks that correct solutions or the references fail, not the budget. |
