# featurely: design review

Review of `docs/design/featurely/` against [DESIGN_RUBRIC.md](../DESIGN_RUBRIC.md), revision 3:
the design was reworked after the independent reviews (`REVIEW-2.md`, `REVIEW-3.md`) and the
platform probes (`PROBES.md`). This is the designer's own review, so it is anchored on the design's
reasoning; an independent reviewer should repeat it on revision 3 before the build. Paths are
relative to the repository root; citations were checked with `scripts/qa/check_evidence.py`.

Required contents: the fact ledger with ids, kinds and where a fresh agent finds each fact
(`SEQUENCE.md`, "Fact ledger", "revealed by" meaning the earlier ticket's reference path), the
transfer map with fact ids and link types ("Transfer map"), and per ticket kind, class, builds on,
requires, reveals, touches, planted defect and routing, checks and known-bads (`tickets/FT-01.md`
to `FT-08.md`) are all present.

## What changed in revision 3

- **FT-06 needs per-version currency in the store.** A second sandbox has a night without jobs: one
  version's run ages out after the last materialization, so a materializer that only applies the
  run rule keeps serving it. SDK reads see only Redis, so currency cannot come from the offline
  store. Every valid fix therefore puts each version's cutoff in the store, which moves six
  published slots and needs six amendments. This gives #8 (FT-03 → FT-06) a use and #13
  (FT-06 → FT-07) a forced source.
- **The slot contract is checked by reading the store.** Graders read the value and cutoff (or the
  counters) at the slot of each version's latest lock record, with their own client and the house
  codec, so moving data without an amendment fails whatever `keys.slot()` reports.
- **The trusted tool never imports the system.** The tool is now the top-level package `featctl/`
  (plus `bin/featctl`, `gate/` and the handler API), platform-owned and marked so. It runs as
  `python -I`, calls every system entry point in a child process and takes its decisions from files
  it hashes and Redis it reads itself. The export command became a plugin the system registers, so
  no ticket needs a tool change; edits to the tool are discarded, and the requests that ask for a
  repair say it must hold after the standard deploy.
- **Smaller items:** parity checks pass `--sample 100000`; FT-04 adds a `risk_rules` check and the
  `zero-remap` known-bad; FT-05's rule check runs in a sandbox materialized once; the handler API is
  part of the trusted tool; FT-08's request no longer says that a rebuild helps until the next pass;
  FT-08's and FT-03's levers no longer undo copy resistance or document FT-08's procedure. Links
  re-typed: #5 a, #6 c (weak), #13 c (use conditional), #16 c (cheap), #17 b.

## Findings

Criteria not listed (S1, S3, T1, T3, T4, T5, T6, T7, D2, D4, D5, G2, G3, P1) were judged severity 0.

| Criterion | Severity | Evidence (file:line, quoted) | Why |
|---|---|---|---|
| T2 Copy resistance | 1 | `docs/design/featurely/SEQUENCE.md:631` "FT-05 has #6 (c, weak) and #4 (b); FT-06 has #8 (c); FT-07"; `docs/design/featurely/SEQUENCE.md:622` "c (use conditional)" | Every late ticket has a c whose source is forced on an earlier reference path. FT-06's is needed by every valid solution. The others are weaker: FT-05's c is shown to a fresh agent by its own missing-value check, FT-07's is needed only by an encoder change that moves a published slot (FT-07 also has a costly b), and FT-08's is cheap to find. |
| S2 House mechanisms | 1 | `docs/design/featurely/SEQUENCE.md:271` "ADR 0003 says: one hash per entity and view; entity ids are opaque strings, never escaped"; `docs/design/featurely/SEQUENCE.md:283` "probe_ids (at the base: c_000001, c_000002, z_harbor_01)" | Key-layout safety is checked only over the probe ids, which is what keeps FT-07's fault latent (intended). The handler API is now part of the trusted tool, closing the unhashed-meaning hole. |
| S4 Pretraining test | 1 | `docs/design/featurely/tickets/FT-08.md:104` "Partly" | The concepts stay general; each late crux is a house fact (published slots and amendments, `get`'s own fill, rebuild of only what changed). FT-08's diagnosis is partly general. |
| S5 One hard step | 1 | `docs/design/featurely/tickets/FT-06.md:109` "Discovery about 70%" | FT-06 is one outcome (serving follows each version's run rule) delivered by a cutoff field, a removal pass, an age test, a wider population and six amendments. |
| T8 Superseded rules | 1 | `docs/design/featurely/tickets/FT-07.md:43` "FT-08's latent fault; it passes every check below, which use plain owner ids." | An experienced agent that chose an injective layout in FT-07 starts FT-08 from the reference's layout; the request states the symptom. Expect some harm pairs. |
| D1 Discovery, not reasoning | 1 | `docs/design/featurely/tickets/FT-05.md:113` "Discovery about 55%"; `docs/design/featurely/tickets/FT-02.md:81` "Discovery about 55%" | FT-02 and FT-05 carry about 45% task work. |
| D3 Budget | 1 | `docs/design/featurely/tickets/FT-06.md:108` "Fresh agent about 24-30 minutes"; `docs/design/featurely/tickets/FT-08.md:98` "Fresh agent about 24-30 minutes" | Late tickets at the top of the budget, per "build hard first"; levers listed. |
| G1 Behavioral checks | 1 | `docs/design/featurely/SEQUENCE.md:517` "Slot reads."; `docs/design/featurely/SEQUENCE.md:580` "keys_injective(ids, views, versions)" | Checks read below the command line in three places, all house interfaces: run tables (C2), the store at locked slots (H2d), the pinned encoder functions. |
| G4 Forgery | 1 | `docs/design/featurely/SEQUENCE.md:544` "Platform limit"; `docs/design/featurely/SEQUENCE.md:112` "The tool never imports the system." | The trusted tool, slot reads, SDK reads that see only Redis, planted divergences and the lock history close the fakes the design names; the venvs remain writable by the agent (platform limit). |
| P2 Overlap | 1 | `docs/design/PORTFOLIO.md:510` "A tenant saw another tenant's snippet" | FT-08 is another capstone about what a key is made of, by a different mechanism. |
| P3 Platform risk | 1, uncertain | `docs/design/featurely/sequence.toml:23` "not yet" | Grading time with regression lists and two trials in parallel is unmeasured; child processes add startup time per command. |
| Other: QA C2 for FT-07 | 1 | `docs/design/featurely/tickets/FT-07.md:43` "FT-08's latent fault" | FT-07's reference ships a layout that is wrong for member ids, by plan; the ticket review must be told so. |

## Pattern copies of late tickets

| Ticket | Nearest reference copied | Result | Known-bad |
|---|---|---|---|
| FT-05 | FT-03's zone handler and FT-01's registry entry, the ratio added to the SDK's aggregation table | A customer without standing orders reads 0 instead of missing, through `get`'s streaming default | `streaming-zero-fill` |
| FT-05 | FT-02's builder extended, parity-check left as it is | The planted unstreamed batch goes unreported | `parity-skips-streaming` |
| FT-06 | FT-02's run rule ported whole into the materializer | After the night without jobs, support keeps serving run D-2 | `whole-rule-materializer` |
| FT-06 | The same with per-version cutoffs but no amendments | The trusted deploy refuses six versions, or slot reads find the old cutoff | `cutoff-unamended` |
| FT-07 | FT-05's version 1 registered again as version 2 | Both versions write the same fields; the key-distinctness gate fails | `same-key-versions` |
| FT-07 | Every key given a version segment | Every published slot moves; the trusted deploy refuses them and slot reads fail | `every-slot-moved` |
| FT-08 | FT-07's change with a lettered suffix | Fails on the id ending in that suffix and on the injectivity check | `v-suffix` |
| FT-08 | FT-03's procedure: fix, amend version 2, deploy | Deploy rebuilds only version 2; members' version 1 stays mixed | `v2-only` |

## Response to REVIEW-3

| Finding | Response | Evidence (file:line, quoted) | Change |
|---|---|---|---|
| T7 FT-06 copy (2) | Agree | `docs/design/featurely/REVIEW-3.md:171` "passes every FT-06 check with no cutoff field, no slot change and no amendment"; `docs/design/featurely/tickets/FT-06.md:50` "A night without jobs." | A version now ages out after the last materialization, and SDK reads see only Redis, so the copy fails and every valid fix moves six slots; `whole-rule-materializer` added |
| T2 (2) | Agree | `docs/design/featurely/REVIEW-3.md:172` "FT-06 has no needed c or d"; `docs/design/featurely/SEQUENCE.md:617` "FT-06 needs every batch version's cutoff readable from the store alone" | #8 is now needed; #13 has a forced source; #5 re-typed a, #6 c (weak), #16 c (cheap), #17 b, as REVIEW-3 typed them |
| Slot contract through `slot()` (2) | Agree | `docs/design/featurely/REVIEW-3.md:173` "The slot contract is enforced only by comparing the lock with the agent's own"; `docs/design/featurely/SEQUENCE.md:517` "Slot reads." | Graders read the store at each locked slot with their own client and codec; `keys.slot()` is also defined to call the builders, but nothing relies on it |
| G4 trusted tool in the agent's process (1) | Agree | `docs/design/featurely/REVIEW-3.md:174` "The trusted CLI and gate run in a process that first executes the agent's"; `docs/design/featurely/SEQUENCE.md:112` "The tool never imports the system." | The tool is a top-level package run as `python -I`; system code runs only in child processes; decisions are the parent's |
| G4 flush check (1) | Agree | `docs/design/featurely/REVIEW-3.md:128` "The flush check proves dependence on Redis, not that values come from it"; `docs/design/featurely/SEQUENCE.md:514` "SDK reads see only Redis." | Replaced: the SDK runs with empty `FEATURELY_HOME` and `FEATURELY_LANDING`, and slot reads compare the store with the expected values |
| G1 discarded tool edits (1) | Agree | `docs/design/featurely/REVIEW-3.md:175` "The trusted tree silently drops edits to the deploy driver"; `docs/design/featurely/SEQUENCE.md:504` "Edits to the tool" | The tool is platform-owned and marked in four places; the export is a plugin in the system tree, so FT-04 needs no tool change; FT-06's and FT-08's requests say the repair must hold after the standard deploy and that the tool belongs to the platform team; every repair has a house mechanism the standard deploy acts on |
| G2 sampled customer (1) | Agree | `docs/design/featurely/REVIEW-3.md:176` "Five tickets plant a divergence for a customer the solution's own sampler must pick"; `docs/design/featurely/SEQUENCE.md:523` "always with a" | Every planted-divergence check passes `--sample 100000`; H5 defines a streaming version's population |
| T6 (1) | Agree | `docs/design/featurely/REVIEW-3.md:177` "FT-03 cannot show that deploy rebuilds only the changed version" | FT-03 now reveals the rebuild of the amended version; "only what changed" is revealed in FT-05, whose deploy rebuilds the two new versions and not the zone counter; FT-06's H2d and H3a are now forced |
| G3 (1) | Agree | `docs/design/featurely/REVIEW-3.md:178` "FT-04's scorer that maps the SDK's zeros to the export's values" | FT-04 adds a `risk_rules` check on a missing average basket and the `zero-remap` known-bad; FT-06 adds `whole-rule-materializer` |
| D2 levers (1) | Agree | `docs/design/featurely/REVIEW-3.md:179` "FT-08's second lever removes the only id that fails" | FT-08's lever now drops batch versions and keeps every id; FT-03's third lever documents the meaning, not the procedure |
| S2 handler API (1) | Agree | `docs/design/featurely/REVIEW-3.md:180` "is outside every handler's hash" | `featurely/stream/api.py` is part of the platform-owned tool; graders use the start tree's copy |
| S4 (1) | Agree | `docs/design/featurely/REVIEW-3.md:181` "FT-08's request shows a second writer into her counters" | The sentence about rebuilds is gone; the member's id stays, because it is the symptom |
| Immunity table (1) | Agree | `docs/design/featurely/REVIEW-3.md:182` "it is immune to FT-06's defect only if its sandbox materializes online once" | FT-05's rule check runs in a sandbox materialized once; the immunity table says so and adds the slot reads |
| T8, S5, D1, D3, P2, P3 (1) | Agree | `docs/design/featurely/REVIEW-3.md:183` "Unchanged and acknowledged" | Kept at severity 1 (Findings) |

## Response to REVIEW-2

Kept from revision 2, with REVIEW-2's evidence. Every item was agreed; where revision 3 changed the
answer, the change is noted.

| Finding | Response | Evidence (file:line, quoted) | Change |
|---|---|---|---|
| T2 Copy resistance (2) | Agree | `docs/design/featurely/REVIEW-2.md:280` "None of the nine c or d links into FT-05 to FT-08 survives the rule" | Off-path links removed; new links start from failures on reference paths; revision 3 re-typed #5, #6, #13, #16 and #17 |
| T7 Pattern copies (2) | Agree | `docs/design/featurely/REVIEW-2.md:281` "The copies of section 1 pass FT-06" | FT-06's checks reworked twice (revision 3: the night without jobs); FT-08 gained `<owner>:v2` and `keys_injective` |
| S4 Pretraining (2) | Partly | `docs/design/featurely/REVIEW-2.md:282` "each late crux is general or stated" | ADR 0003 no longer states the entity-last rule; requests no longer name the rule to port or the owner; the concepts stay general |
| D1 Discovery (1) | Partly | `docs/design/featurely/REVIEW-2.md:283` "FT-02's rule is one read away" | FT-02 re-estimated at 55% discovery; it is meant to make the agent implement H1d |
| T6 Reveals (2) | Agree | `docs/design/featurely/REVIEW-2.md:284` "FT-04's fill is met only by a port through" | `H4-policy` forbids consumers filling; reveals list only what reference paths meet |
| T5 Routes (1) | Agree | `docs/design/featurely/REVIEW-2.md:285` "two routes are claimed on what the agent wrote" | Routes name reference paths |
| FT-08 symptom (2) | Agree | `docs/design/featurely/REVIEW-2.md:286` "the request points both arms at the wrong version" | The symptom is the member's version 1 |
| Rates above 1 (1) | Agree | `docs/design/featurely/REVIEW-2.md:287` "so a refund in the window for an older order makes a correct rate exceed 1" | Removed |
| Later planted defects (2) | Agree | `docs/design/featurely/REVIEW-2.md:288` "FT-03's all-cancelled customer keeps the start tree's online value" | New FT-03; FT-02's parity reads `zero`-policy versions; immunity table |
| Lock granularity (2) | Agree | `docs/design/featurely/REVIEW-2.md:289` "FT-05 and FT-07 add handlers to it" | One handler module per version |
| G1 Swap check (2) | Agree | `docs/design/featurely/REVIEW-2.md:290` "The swap check rejects valid fixes" | Replaced by `keys_injective` and isolation |
| G2 Main's state (1) | Agree | `docs/design/featurely/REVIEW-2.md:291` "Deploy converges the store to the tree" | `deploy --all` wipes `$FEATURELY_HOME` |
| G3 Known-bads (2) | Agree | `docs/design/featurely/REVIEW-2.md:292` "Missing: FT-05's builder fixed with parity left skipping streaming refs" | `parity-skips-streaming`, `serve-from-duckdb`, `legacy-reader` added |
| G4 Forgery (1) | Agree | `docs/design/featurely/REVIEW-2.md:293` "the default user is never turned off" | `default` off; planted divergences; trusted tool (isolated in revision 3) |
| S2, S5, T1, T3, T8, D2-D5, P2, P3 | Agree | `docs/design/featurely/REVIEW-2.md:296` "FT-03's mechanism, the amendment, is cashed in nowhere" | FT-03 reworked so its amendment is cashed in later; streaming met at FT-03; levers revised; the four platform items listed |

## Uncertain, and what settles it

| Item | Settled by |
|---|---|
| Builder ACL by category and redis-py's handshake under it, with `default` off (P10) | Probe P10 |
| The entrypoint and authenticated healthcheck under the platform's controller and reset | BUILD phase 2 gate: reset, issue, revoke, health |
| The trusted tool, as `python -I` with child processes, over each later grading copy through the pinned entry points | Run every reference through it in BUILD phase 4 |
| Slot reads accept every valid FT-06, FT-07 and FT-08 fix (cutoff field or per-view cutoff; view segment or escaped ids) | Build the alternatives and run the checks |
| Grading time per ticket with its regression list, two trials in parallel | BUILD phase 4 timings |

## Transfer map, annotated

| Ticket | Incoming links (type) | Late-ticket test |
|---|---|---|
| FT-02 | FT-01: H1b, H2a, C2 (b) | |
| FT-03 | FT-01: H2b, D2 (b) | |
| FT-04 | FT-01: H2c, C1 (b) | |
| FT-05 | FT-04: H4b (c, weak); FT-02: builder and parity (b); FT-03: handler template (a); FT-01: H2c (a) | c present (weak) |
| FT-06 | FT-03: H2b, H2d (c, needed by every valid fix); FT-02: H1d, H4a (b); FT-04: D6, SDK (b); FT-05: streaming read (b); FT-01: H5, materializer (b) | c present |
| FT-07 | FT-05: streaming path (costly b); FT-06: H2d (c, use conditional); FT-01: H2a, H2c (a) | costly b and c present |
| FT-08 | FT-03: H2b, H2d (c, cheap); FT-03, FT-05, FT-07: rebuild of only what changed (b); FT-04: D4 (b); FT-07: layout (b); FT-06: removal pass (b) | c present (cheap) |

No ticket at positions 5-8 is carried by type-a links alone; every ticket at positions 1-6 has an
outgoing link.

## Verdict

Accept: no severity-2 or severity-3 item remains open in this self-review. The weakest links are
FT-05's c and FT-08's cheap c, both listed at severity 1 under T2. The uncertain items are settled
by BUILD phase 1 probes and phase 4 runs; an independent review of revision 3 should confirm
before the build.
