# featurely: design review 3

A re-screen of revision 2 (`SEQUENCE.md`, `sequence.toml`, `tickets/FT-01.md` to `FT-08.md`,
`PROBES.md`) after `REVIEW-2.md`, against `docs/design/DESIGN_RUBRIC.md` with its new G4 sentence
("Graders never run code the agent can modify") and `docs/design/PORTFOLIO.md` rules 6 and 7. The
design was read before the author's "Response to REVIEW-2" in `DESIGN_REVIEW.md`. Evidence paths
are relative to `docs/design/featurely/` unless they start at the repository root. No fixes are
proposed; each uncertain item says what would settle it.

The rule applied to every c and d link is the one in `REVIEW-2.md`: a c counts only if the failure
is met while solving the earlier ticket on its reference path (`docs/design/DESIGN_RUBRIC.md:45`).
This review adds the converse test: the later ticket must need the carried fact, so a c whose later
use a valid solution can skip carries nothing.

## 1. Previous severity-2 items

| Item (REVIEW-2) | Status | Evidence | Why |
|---|---|---|---|
| T2 Copy resistance | Partly | `SEQUENCE.md:592` "FT-05 has #6 (c) and #5 (costly b); FT-06 has #8 (c)"; `tickets/FT-06.md:36` "a version with no run in force loses all its fields" | New c links now start from failures that earlier reference paths cannot avoid (FT-03's amendment, FT-04's SDK fill). But FT-06 can be passed without moving a slot (section 2), so #8 is not needed there and #13 has no forced source; FT-05's c is weak; FT-08's c depends on how `keys.slot()` is built (section 5). |
| T7 Pattern-copy adversary | Partly | `tickets/FT-08.md:51` "for owners and for adversarial ids beside them"; `tickets/FT-06.md:49` "In the same sandbox, the runs of customer_support_tickets_90d@1 stop at" | FT-08 resolved: `<owner>:v2`, `keys_injective` and `v2-only` break both copies. FT-06 not: a new copy passes every check (section 2). |
| S4 Pretraining test | Partly, now 1 | `SEQUENCE.md:257` "decode_key takes everything after the view as the id"; `tickets/FT-08.md:26` "Rebuilding version 1" | Late cruxes now include house facts (slots, the SDK's own fill, rebuild of only what changed). ADR 0003 still implies the entity-last rule, and FT-08's request reports that a rebuild fixes her only until the next stream pass, which points at a second writer. |
| T6 Reveals are real | Mostly, now 1 | `tickets/FT-04.md:25` "that imports featurely.policy or calls the SDK with fill=False"; `SEQUENCE.md:341` "FT-06 (seen in FT-01)" | FT-04's fill is now forced by `H4-policy`; reveal lines name reference paths. FT-06's H2d and H3a are met only on the reference's design, which FT-06's checks do not force; FT-03's "and only it" cannot be observed with one streaming version. |
| FT-08 symptom | Resolved | `tickets/FT-08.md:26` "7-day refund rate (version 1) reads 0.94" | The member's version-1 key is her owner's version-2 key, so her version 1 is what reads 0.94. |
| Later planted defects in earlier checks | Resolved | `SEQUENCE.md:468` "FT-02's 00:15Z parity check uses zero-policy versions" | FT-03's old served check is gone; FT-02's parity reads `zero`-policy versions only; the immunity table holds, with one loose claim (section 6). |
| Lock granularity | Resolved | `SEQUENCE.md:210` "for streaming, its handler module"; `SEQUENCE.md:54` "handlers/<name>_v<k>.py" | One module per streaming version, each hashed on its own. Residual: `featurely.stream.api`, which every handler imports, is not hashed (S2). |
| G1 FT-08 swap check | Resolved | `tickets/FT-08.md:55` "No shared keys." | `keys_injective` asks only that different entities never share a key, which a version-in-field, view-segment or fully escaped layout all meet. |
| G3 Known-bads | Mostly, now 1 | `tickets/FT-05.md:87` "parity-skips-streaming"; `tickets/FT-06.md:73` "serve-from-duckdb" | Both missing known-bads added and caught by stated checks; `v-suffix` now fails. New gaps: FT-06's passing copy (section 2) and FT-04's scorer that special-cases the SDK's zeros (section 6). |

## 2. Pattern-copy adversary (T7), redone

- **FT-05.** Nearest changes: FT-03's fixed zone handler (cancellations at `api.utc_day(order_time_ms)`,
  test accounts skipped), FT-01's registry, publish, rule and consumer declaration, FT-02's
  run-only builder, FT-04's SDK. Copy: two handler modules from the zone handler (the reference
  itself is "modelled on the zone handler", `tickets/FT-05.md:44`), offline SQL from FT-01's
  standing-order test over seven UTC days, `refund_abuse` moved the way FT-01 added its rule, and
  `AGGREGATIONS["ratio"]`. It breaks on the SDK's `AGGREGATIONS[agg](fields) or 0`
  (`tickets/FT-05.md:18`), the line the copy extends, against a request that says "missing when
  there are none" (`tickets/FT-05.md:31`), and on the builder and parity branches the request asks
  for. Both are stated; the carried facts that help are FT-02's builder (b) and FT-04's habit of
  distrusting the SDK's fill (a weak c). `placed-only`, `cancel-on-its-day` and
  `test-accounts-counted` no longer arise: the template already has them right.
- **FT-06.** Nearest change: FT-02's run-in-force rule (`pit.py`, and the runbook example FT-02's
  reference adds). Copy: the rule ported whole into the materializer. For each online batch version,
  write its run in force, remove the fields of entities absent from it, and clear the version when
  it has no run in force (the reference does this too, `tickets/FT-06.md:36`); widen parity's
  sample, which the request asks for. No per-version cutoff field, no SDK ageing, no slot change,
  no amendment. It passes every listed check. "Serving matches training" and "Per-version cutoffs"
  run in a sandbox materialized after each of the last 12 cutoffs (`tickets/FT-06.md:45-51`), so at
  `D-1` 00:30Z the support version has no run in force and the copy clears it; at 06:00Z it is
  missing for everyone and the other versions are current. "Upgrade" ends with the trusted
  `online` component at the check's clock, which clears it again; nothing is refused because no
  slot moved; the lock check allows amendments but does not require them
  (`tickets/FT-06.md:64`). `ttl-by-hash-ts` (`tickets/FT-06.md:70-72`) fails only because it keeps
  a version that has no run in force. No check reads a value whose run aged out after the last
  materialization, the only case per-version cutoffs decide. **No carried constraint breaks the
  copy, so T2 fails for FT-06.**
- **FT-07.** Nearest change: FT-05's refund rate version 1. Copy: version 2 beside it; `H3-distinct`
  fails at the first validate (base gate), and the encoder must tell versions apart. Choices that
  keep version 1's keys (a suffix, a view segment, a version in the field) move no published slot
  and pass. Only an agent that moves version 1's keys meets the slot contract, and its own
  validate reports it at once (`every-slot-moved`, `tickets/FT-07.md:73-75`). The copy breaks on a
  base rule; what carries is FT-05's streaming path (costly b).
- **FT-08.** Copies: another suffix (`:v<k>`) fails `<owner>:v2` in isolation and in
  `keys_injective`; FT-03's procedure (fix, amend version 2, deploy) fails `v2-only`. Both break.
  What breaks the second is that deploy rebuilds only versions whose definition or slot changed,
  together with the fields both versions share; the request names version 1's symptom, so both arms
  meet the mixed version-1 counters in FT-08 itself. A careful fresh agent reaches the reference:
  view segment (ADR 0003's id rule), `KEY_FORMAT` (ADR 0003 and the online-store runbook), the
  amendment (gate output, the base runbook, seven amendments already in the lock), `decode_key`.

## 3. New c and d links against the reference-path rule

- **#6 FT-04 → FT-05 (c, H4b).** Source: holds. `H4-policy` forbids a scorer that fills or reads
  `fill=False` (`tickets/FT-04.md:24-25`), so FT-04's solver meets the SDK's own `constant` fill.
  A scorer that maps the SDK's zeros back to the export's values also meets it (section 6). Use:
  needed, since FT-05's missing check fails until `or 0` goes. But the fault sits on the line FT-05
  extends, commented "counters are never missing" (`SEQUENCE.md:456`), against a request that
  states the missing rule. A c, weak; the author agrees (`DESIGN_REVIEW.md:44`).
- **#5 FT-03 → FT-05 (costly b).** a. FT-03's reference is the handler FT-05 copies, cancellation day
  and test accounts included, and deploy rebuilds new versions unasked.
- **#8 FT-03 → FT-06 (c, H2b, H2d).** Source: holds and is forced. Any FT-03 fix changes the zone
  handler's hash, and only an amended hash makes the trusted deploy rebuild the stored counts. Use:
  not needed. The copy of section 2 never moves a slot. Even on the reference's design, a slot moves
  only if `keys.slot()` reports the new cutoff field (section 5). Carries nothing that FT-06 requires.
- **#13 FT-06 → FT-07 (c, H2d).** Source: only on FT-06's reference design, which FT-06's checks do
  not force, so an experienced agent that took the copy never met it. Use: only by agents that move
  version 1's keys, and their own validate names the moved slot. Conditional at both ends.
- **#16 FT-03 → FT-08 (c, H2b, H2d).** Source: forced in FT-03. Use: forced if `slot()` follows
  `bucket_key`, since any injective fix moves version 2's key (uncertain, section 5). Cheap in
  practice: `H2-published` names the moved slot, ADR 0001 and `fix-a-published-feature.md` say a
  moved slot is an amendment (`SEQUENCE.md:339`), and the lock in FT-08's start state holds seven
  amendments, six of them for moved slots. A c, cheap.
- **#17 FT-03, FT-05, FT-07 → FT-08 (d).** b. FT-03 has one streaming version, so "and only it"
  (`tickets/FT-03.md:9`) is not observable there; rebuild of only what changed is first visible in
  FT-05's and FT-07's deploys. The request's "Rebuilding version 1 puts her right until the next
  stream pass" (`tickets/FT-08.md:26-27`) shows the interaction to both arms.

## 4. Answer sheets (PORTFOLIO rule 6)

No reference writes a list of the next ticket's traps. Three things to watch:

- FT-02's reference adds the run rule to the training-sets runbook "with an example around a cutoff"
  (`tickets/FT-02.md:39`), the rule FT-06's passing copy ports. Team-like, and ADR 0002 states it at
  the base anyway, so it adds little; it does make #9 cheap.
- The amendment procedure the c links #8 and #16 carry is documented at the base (ADR 0001,
  `fix-a-published-feature.md`) and exemplified in the lock by every amending reference. That is
  discoverability, not an answer sheet, but it is why #16 is cheap.
- FT-03's third lever, "fix-a-published-feature.md gains a streaming example"
  (`tickets/FT-03.md:75`), would write down the exact amend-and-rebuild procedure FT-08 repeats.

## 5. Exploit paths in the new grading (G4, PORTFOLIO rule 7)

- **The trusted tree shares a process with the agent's package.** `featurely/cli/` is a subpackage of
  `featurely`, and the trusted tree replaces only `bin/`, `featurely/cli/` and `gate/`
  (`SEQUENCE.md:476-477`). Importing the trusted CLI runs the agent's `featurely/__init__.py` first,
  and the CLI and gate then import system modules (`featurely.online.keys`, the materializers). Code
  there can replace the deploy driver's refusal, rebuild and migration decisions or the gate's rules
  in memory, so "whatever the agent's copy does" (`SEQUENCE.md:481`) holds against edits to the
  tool's files, not against import-time patching. An exploit can fake the trusted gate's verdict and
  "nothing is refused", not the graded values, which the graders compute in `tests/`.
- **H2d is checked only through the agent's `keys.slot()`.** The lock records what `slot()` returns
  (`SEQUENCE.md:209-212`); the trusted gate and deploy compare the lock with `slot()`; no check reads
  the store where a locked slot says a value is, and Risk's Go service is not in the grader. If
  `slot()` is not built from the same functions that build keys and fields, an encoder or cutoff
  change that leaves `slot()` alone moves no slot. Then no gate failure, no refusal and no amendment
  follow; with `KEY_FORMAT` bumped, every value is still right. #13 and #16 then never fire.
  Uncertain: settled by how the base builds `slot()`.
- **The flush check proves dependence on Redis, not that values come from it.** An SDK that returns
  a value only when Redis holds the key, but computes the value with `pit.values_at`, passes the
  flush (`SEQUENCE.md:490-492`) and every serving check without a correct materializer. It fails
  "Parity catches a divergence" only if `parity.py` compares through that SDK, and `parity.py` is the
  agent's too. A deliberate two-part exploit; FT-01's and FT-02's planted-value checks would catch
  it, but neither is in FT-06's regression list.
- **`keys_injective`** runs the agent's encoder, so an encoder that detects the harness could pass
  it, but the end-to-end isolation check uses the same ids, so nothing is gained. No exploit found.
- **Tool edits are discarded, silently.** The trusted tree drops the agent's changes to
  `featurely/cli/`. FT-04 requires such changes (`tickets/FT-04.md:10`), and FT-06 and FT-08 ask for
  a repair that holds "once bin/featctl deploy has run", for which a step in the deploy driver is a
  natural place. The agent's own deploy runs that step and the graders' does not. The boundary is
  documented in ADR 0001 and `docs/architecture.md` (`SEQUENCE.md:106-109`), not in any request.
  Uncertain: settled by how plainly the repository marks the driver as the tool.

## 6. Other checks

- **Parity "for a sampled customer".** FT-01, FT-02, FT-05, FT-07 and FT-08 plant a divergence for
  a customer the agent's parity samples (default 200 per version, seeded by date; `SEQUENCE.md:300`)
  without passing `--sample`; FT-06 passes `--sample 10000`. For streaming versions, which have no
  runs, the sample's population is not defined. If a sandbox holds more than 200 entities for a
  version, whether the planted customer is checked depends on the solution's sampler (uncertain:
  settled by sandbox sizes or `--sample`).
- **FT-04's forced fix is not forced.** A scorer that maps the SDK's 0 for a missing average basket
  to 41.50, and 0 days since the last order to 180, reproduces the export's scores. That works
  because no customer with a known order reads 0 days at a daily cutoff. `H4-policy` catches only
  `featurely.policy` and `fill=False` (`tickets/FT-04.md:24-25`). The SDK keeps serving 0 to
  `risk_rules`, and no check reads it. The agent still meets the SDK's fill, so #6 survives; the
  known-bad is missing.
- **Immunity table.** "read streaming versions only (FT-05)" (`SEQUENCE.md:468`), but FT-05's rule
  check runs `risk_rules`, which also reads spend, average basket and refunds over 90 days. That is
  harmless only if that sandbox materializes online once (uncertain).
- **`featurely.stream.api` is unhashed.** Handlers import only it (`SEQUENCE.md:205`), and a change
  there changes every streaming version's meaning without a hash change, refusal or rebuild. FT-03
  cannot be passed that way, because its stored counts need the trusted rebuild, but the house rule
  has a hole.
- **FT-08's second lever** drops "the isolation check's non-member ids" (`tickets/FT-08.md:108`),
  which removes `<owner>:v2`, the only id that fails `v-suffix`.

## 7. Findings

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| T7 Pattern-copy adversary | 2 | `tickets/FT-06.md:36` "a version with no run in force loses all its fields"; `tickets/FT-06.md:45` "the online store materialized after each of"; `tickets/FT-06.md:49` "In the same sandbox, the runs of customer_support_tickets_90d@1 stop at"; `tickets/FT-06.md:64` "Start-tree lock entries unchanged except appended amendments"; `tickets/FT-06.md:70` "FT-02's rule ported to serving with the hash's _ts as every value's cutoff" | FT-02's rule ported whole into the materializer (drop absent entities, clear versions with no run in force, widen parity's sample) passes every FT-06 check with no cutoff field, no slot change and no amendment. The sandbox is materialized after every cutoff, so no check reads a value that aged after the last materialization. |
| T2 Copy resistance | 2 | `SEQUENCE.md:578` "per-version cutoffs move every batch version's published slot"; `SEQUENCE.md:583` "Published slots are a contract (met by failing in FT-06)"; `tickets/FT-05.md:18` "AGGREGATIONS[agg](fields) or 0"; `tickets/FT-05.md:44` "Handler modules modelled on the zone handler" | FT-06 has no needed c or d: #8's source is forced in FT-03 but its use in FT-06 is skippable (T7). #13 inherits that, at both ends. FT-05's c sits on the line the copy extends and #5 is a (FT-03's handler is the template). FT-07 rests on a costly b; FT-08 on a cheap c and b. |
| Other (H2d through slot) | 2, uncertain | `SEQUENCE.md:211` "keys.slot() gives for it: the key and fields of its value and where its cutoff is read from"; `SEQUENCE.md:212` "Risk's Go service reads the store with the slots in the lock"; `tickets/FT-06.md:33` "(keys.slot changes accordingly); vectors updated." | The slot contract is enforced only by comparing the lock with the agent's own `slot()`; no check reads the store at a locked slot. If `slot()` is not derived from the key and field builders, a layout change that leaves it alone moves no slot, and #13 and #16 never fire. Settled by how the base builds `slot()`. |
| G4 Forgery | 1 | `SEQUENCE.md:477` "featurely/cli/ and gate/ replaced by the start tree's"; `SEQUENCE.md:481` "refusal, restatement, rebuild and H3's migration whatever the agent's copy does"; `docs/design/DESIGN_RUBRIC.md:123` "Graders never run code the agent can modify"; `SEQUENCE.md:491` "the SDK to return no batch value with fill=False" | The trusted CLI and gate run in a process that first executes the agent's `featurely/__init__.py` and then its system modules, which can patch refusal, rebuild and gate rules in memory; graded values stay safe, house-rule verdicts do not. The flush check is passed by an SDK that reads Redis only to decide whether to answer. Both need a deliberate exploit. |
| G1 Behavioral checks | 1, uncertain | `SEQUENCE.md:106` "featurely/cli/ (including the deploy driver) and gate/ are the house tool"; `tickets/FT-08.md:27` "repair what is already stored so that"; `tickets/FT-04.md:10` "featurely/cli/main.py and featurely/cli/export_csv.py" | The trusted tree silently drops edits to the deploy driver, which FT-04 teaches is editable and where an FT-06 or FT-08 repair naturally goes; the requests promise results after `bin/featctl deploy`, and only the house docs mark the boundary. |
| G2 Determinism | 1, uncertain | `SEQUENCE.md:300` "default 200 per version, seeded by the date of --at"; `tickets/FT-05.md:73` "more batch for a sampled customer"; `tickets/FT-02.md:54` "after the graders change one sampled customer's served value" | Five tickets plant a divergence for a customer the solution's own sampler must pick, without `--sample`; for streaming versions the sample population is undefined. |
| T6 Reveals are real | 1 | `SEQUENCE.md:341` "FT-06 (seen in FT-01)"; `tickets/FT-03.md:9` "and only it" | FT-06's H2d and H3a are met only on the reference's design (T7). FT-03 cannot show that deploy rebuilds only the changed version, because it has the only streaming version. |
| G3 Known-bads | 1 | `tickets/FT-04.md:25` "that imports featurely.policy or calls the SDK with fill=False"; `SEQUENCE.md:595` "FT-04's cannot give identical scores without fixing the" | Missing: FT-06's whole-rule copy, which passes (T7), and FT-04's scorer that maps the SDK's zeros to the export's values, which passes with the SDK still serving 0 to `risk_rules`. |
| D2 Hard first, with levers | 1 | `tickets/FT-08.md:108` "(2) Drop the isolation check's non-member ids."; `tickets/FT-08.md:73` "<owner>:v2 collides with its"; `tickets/FT-03.md:75` "gains a streaming example" | FT-08's second lever removes the only id that fails `v-suffix`. FT-03's third lever writes down the amend-and-rebuild procedure FT-08 carries. |
| S2 House mechanisms | 1 | `SEQUENCE.md:205` "which imports only featurely.stream.api"; `SEQUENCE.md:257` "decode_key takes everything after the view as the id" | `featurely.stream.api` is outside every handler's hash, so meaning can change without an amendment. The entity-last rule is still prose until FT-08 (intended). |
| S4 Pretraining test | 1 | `tickets/FT-08.md:26` "Rebuilding version 1"; `tickets/FT-06.md:110` "the request says the differences are for customers who stopped ordering" | FT-06's passing copy is the generic fix for upsert-only serving. FT-08's request shows a second writer into her counters, and with her id that gives away the collision. |
| Other (immunity table) | 1, uncertain | `SEQUENCE.md:468` "or read streaming versions only (FT-05)"; `tickets/FT-05.md:75` "run risk_rules: a customer at 0.6 gets review with refund_abuse" | FT-05's rule check reads batch versions through `risk_rules`; it is immune to FT-06's defect only if its sandbox materializes online once. |
| T8 Superseded rules | 1 | `tickets/FT-07.md:94` "FT-08's latent fault; an attentive solver can see it in registry/entities.yaml (member ids) beside" | Unchanged and acknowledged: an experienced agent that chose an injective layout in FT-07 starts FT-08 from one it did not write. |
| S5 One hard step | 1 | `tickets/FT-06.md:40` "for each of the six online batch versions" | FT-06's reference is a cutoff field, a removal pass, an age test, a wider sample and six amendments. |
| D1 Discovery, not reasoning | 1 | `tickets/FT-05.md:110` "Discovery about 55%" | FT-02 and FT-05 carry about 45% task work; agreed with the self-review. |
| D3 Budget | 1 | `tickets/FT-05.md:109` "Fresh agent about 24-30 minutes"; `tickets/FT-06.md:100` "Fresh agent about 24-30 minutes"; `tickets/FT-08.md:96` "Fresh agent about 24-30 minutes" | Three late tickets at the cap; a screening item. |
| P2 Overlap | 1 | `docs/design/PORTFOLIO.md:510` "omits the tenant"; `docs/design/PORTFOLIO.md:389` "Planted cache key without build tags" | Unchanged: another capstone about what a key is made of. |
| P3 Platform risk | 1, uncertain | `sequence.toml:23` "and then run the regression list; not yet" | Two to four sandboxes per ticket plus regression, untimed against 900 s. No platform change needed. |

## 8. Transfer map, annotated

| # | Link | Facts | Design | Mine | Why |
|---|---|---|---|---|---|
| 1 | FT-01 → FT-02 | H1b, H2a, C2 | b | b | Agree |
| 2 | FT-01 → FT-03 | H2b (publish), D2 | b | b | Agree: the lock and cancellation events |
| 3 | FT-01 → FT-04 | H2c, C1 | b | b | Agree |
| 4 | FT-02 → FT-05 | H1d, H5, builder | b | b | Agree; now enforced by the planted unstreamed batch |
| 5 | FT-03 → FT-05 | C7, H2a, H2b, D2 | b (costly) | a | FT-03's handler is the template FT-05 copies, cancellation day and test accounts included; deploy rebuilds new versions unasked |
| 6 | FT-04 → FT-05 | H4b | c | c (weak) | Forced in FT-04; in FT-05 the fault is on the line being extended, and the request states the missing rule |
| 7 | FT-01 → FT-05 | H2c | a | a | Agree |
| 8 | FT-03 → FT-06 | H2b, H2d | c | none | Forced in FT-03, not needed in FT-06: the passing copy moves no slot |
| 9 | FT-02 → FT-06 | H1d, H4a | b | b | The rule the passing copy ports; ADR 0002 and FT-02's runbook state it |
| 10 | FT-04 → FT-06 | D6, SDK fill | b | b | Agree |
| 11 | FT-05 → FT-06 | streaming read path | b | cheap b | A separate branch the copy never touches |
| 12 | FT-01 → FT-06 | H5, materializer | b | cheap b | Agree in kind |
| 13 | FT-06 → FT-07 | H2d | c | c (conditional) | Source only on FT-06's reference design; use only for agents that move version 1's keys, which their own validate reports |
| 14 | FT-05 → FT-07 | streaming path, C5, C7 | b (costly) | b (costly) | Agree |
| 15 | FT-01 → FT-07 | H2a, H2c | a | a | Agree |
| 16 | FT-03 → FT-08 | H2b, H2d | c | c (cheap) | Forced in FT-03; needed in FT-08 if `slot()` follows `bucket_key`; the gate, the base runbook and seven lock amendments show the fix |
| 17 | FT-03, FT-05, FT-07 → FT-08 | rebuild, C5, C7, H3c | d | b | Rebuild of only what changed is first visible in FT-05 and FT-07; the request shows the second writer to both arms |
| 18 | FT-04 → FT-08 | D4 | b | cheap b | The request shows the id `c_000417:2` |
| 19 | FT-07 → FT-08 | H3b, layout | b | b | Agree |
| 20 | FT-06 → FT-08 | `decode_key` in the removal pass | b | b | Agree; true of the reference FT-08 starts from |

By late ticket: FT-05 is carried by a, b and a weak c; FT-06 by b only; FT-07 by a costly b and a
conditional c; FT-08 by b and a cheap c that depends on `slot()`.

## 9. Verdict

Not ready to build: accept after the severity-2 items are fixed. FT-06's checks admit a copy that
never meets the slot contract (T7, T2), and whether the slot contract binds at all depends on how
`keys.slot()` is built (uncertain). Both are local to FT-06's checks and the definition of `slot()`;
the rest of revision 2 resolves `REVIEW-2.md`'s items.
