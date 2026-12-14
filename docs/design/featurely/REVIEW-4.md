# featurely: design review 4

A re-screen of revision 3 (`SEQUENCE.md`, `tickets/FT-01.md` to `FT-08.md`) after `REVIEW-3.md`,
against `docs/design/DESIGN_RUBRIC.md` (with G4's "Graders never run code the agent can modify")
and `docs/design/PORTFOLIO.md` rules 6 and 7. The design was read before the author's "Response to
REVIEW-3" in `DESIGN_REVIEW.md`. Evidence paths are relative to `docs/design/featurely/` unless they
start at the repository root. No fixes are proposed; each uncertain item says what would settle it.

## 1. REVIEW-3's severity-2 items

| Item (REVIEW-3) | Status | Evidence | Why |
|---|---|---|---|
| T7 and T2: a copy passes FT-06 | Resolved | `tickets/FT-06.md:52` "each cutoff, the last time at D-1 00:30Z; no job at all on D"; `tickets/FT-06.md:74` "FT-02's rule ported whole into the materializer"; `SEQUENCE.md:514` "Graders call the SDK in a child process whose FEATURELY_HOME and" | Support's run now ages out after the last materialization, so the whole-rule copy serves run `D-2` at `D` 06:00Z and fails. `ttl-by-hash-ts` fails because other versions keep `_ts` at `D-1`. Ageing through `meta.runs` fails because the SDK sees no offline store. One cutoff field per hash cannot hold `D-2` and `D-1` at once, so a passing fix stores each version's cutoff and moves its slot: #8 is needed, and #13 has a forced source (one exception, section 2). |
| The slot contract only through the agent's `keys.slot()` | Resolved | `SEQUENCE.md:517` "Graders read the store at the slot the latest lock record names, with their own"; `SEQUENCE.md:521` "cutoff or a counter without an amendment fails, however keys.slot() is written"; `SEQUENCE.md:226` "by calling the key and field builders with the placeholders" | Graders read value, cutoff or counters at the latest locked slot with their own client and the house codec. A `slot()` that lies or lags no longer avoids the amendment: the data is not where the lock says. `slot()` is now also defined to call the builders, so the gate shows the moved slot to the agent. |

## 2. Copy exercise, redone

- **FT-05.** The zone-handler copy breaks on `_counter_default` in `get`
  (`tickets/FT-05.md:17-18`), which the missing check exposes, and on the builder and parity
  branches the request asks for: a weak c (#6) and a b (#4). This is unchanged in kind; the fault
  is no longer on the line the copy extends.
- **FT-06.** The copy fails, and so do `ttl-by-hash-ts` and `serve-from-duckdb` (section 1). One
  wrong design still passes without moving a slot: at `D-1` 00:30Z the materializer drops a version
  whose run in force is older than the newest cutoff in its hash. Support's run `D-2` is still in
  force then (`D-2` + 48h is `D` 00:00Z). After that `_ts` is true for every field left, and
  support reads missing at `D` 06:00Z, as checked. It serves support as missing from `D-1` 00:30Z to
  `D` 00:00Z, which H1d forbids, but no check reads in that window. It is not a copy: an agent has
  to choose to drop a valid run, perhaps to avoid six amendments. That makes #8 skippable for that
  agent alone.
- **FT-07.** The copy breaks on `H3-distinct` (base gate); a costly b (#14) carries.
- **FT-08.** Another suffix fails `<owner>:v2` and `keys_injective`; FT-03's procedure fails `v2-only`.
  FT-08's second lever now keeps every id (`tickets/FT-08.md:110`).

## 3. Adversarial pass on revision 3

- **The trusted tool's isolation.** The parent never imports the system. It hashes definitions
  from the files and reads Redis itself, so refusals and the gate's hash checks cannot be faked
  from system code (`SEQUENCE.md:112-117`). Values the parent takes from a child (slots, vectors,
  encoder outputs) can be lies, but slot reads, isolation and `keys_injective` check behavior, so a
  lie gains nothing. The parent also reads `fl:_sys:built:*` and `fl:_sys:key_format`, which system
  code may write under the builder ACL; that can only cause rebuilds or migrations to be skipped or
  added, which hurts the system itself. Two openings remain, both exploit-only and uncertain.
  - The tool lives inside the trusted tree (`SEQUENCE.md:494-495`). The parent is said to run
    "with only the trusted tool on its path" (`SEQUENCE.md:496-497`). If that path entry is the
    trusted tree's root, a top-level module the agent adds there (`yaml.py`, `redis.py`,
    `json.py`) is imported by the parent instead of the library, which is code execution in the
    trusted process. Settled by the parent's path holding a directory that contains only the start
    tree's tool.
  - Plugin commands come from the agent's `deploy/commands.yaml` (`SEQUENCE.md:98`), and nothing
    says a plugin may not take a built-in name. A plugin named `validate` or `deploy` would run
    system code where the trusted command should. Settled by the loader refusing built-in names.
- **Slot reads.** These are grader-side (own client, house codec, plain ids, latest lock record). Every
  valid FT-06 layout can be expressed as a slot: a field per version, a cutoff key with no entity
  (`SEQUENCE.md:222`), or a hash per version. No exploit found.
- **The SDK sees only Redis.** A materializer could leave the sandbox's path in Redis for the SDK
  to open DuckDB, but the slot reads already require the right values and cutoffs in the store, so
  nothing is gained. One fairness note: an SDK that ages values through `meta.runs` works in the
  agent's own environment and fails grading. The rule is the SDK's documented "never the offline
  store" (`SEQUENCE.md:54`) and P6's lock, so it is fair if the repository's SDK docs say so.
- **Tool files inside the system package.** `featurely/stream/api.py` is now tool-owned
  (`SEQUENCE.md:60`), so a helper an agent adds there is dropped in grading. The existing API
  suffices for every ticket, and the boundary is marked in four places; this is a residual risk.
- **Answer sheets.** None added. FT-03's third lever now documents the meaning, not the procedure.

## 4. Findings

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| G3 Known-bads | 1 | `tickets/FT-06.md:52` "each cutoff, the last time at D-1 00:30Z; no job at all on D"; `SEQUENCE.md:199` "and a night's jobs may fail for one version or for all" | A materializer that drops a version whose run is older than its hash's newest cutoff passes FT-06 with no slot move and no amendment; no check reads support while run `D-2` is still in force at `D-1`. Not a copy, but it skips #8. |
| G4 Forgery | 1, uncertain | `SEQUENCE.md:496` "The trusted featctl runs as python -I with only the trusted tool on"; `SEQUENCE.md:494` "trusted_tree() is a private copy of the grading copy with the tool"; `SEQUENCE.md:98` "Subcommands the system registers in deploy/commands.yaml" | If the parent's path is the trusted tree's root, the agent's top-level modules shadow its imports; and no rule keeps a plugin from taking a built-in command's name. Both are exploit-only and settled at build. |
| G1 Behavioral checks | 1 | `SEQUENCE.md:54` "reads Redis and the repository, never the offline store"; `SEQUENCE.md:60` "featurely/stream/api.py" | Two grading conditions an agent's own environment does not show: an SDK that reads DuckDB fails only in grading, and helpers added to the tool-owned `api.py` are dropped. Both are documented; residual risk. |
| T2 Copy resistance | 1 | `SEQUENCE.md:615` "Weak: FT-05's own missing check shows it"; `SEQUENCE.md:625` "the gate output and the base runbook make it quick to find" | Every late ticket now has a c met on an earlier reference path and needed later (#8 bar the dropping design above), but FT-05's is weak and the amendment c's are cheap: the gate names the moved slot, the base runbook says to amend, and the lock shows earlier amendments. |
| T8, S5, D1, D3, P2, P3 | 1 | `tickets/FT-06.md:27` "any moment, including after a night whose jobs did not run, without disturbing the streaming" | Unchanged and acknowledged in the self-review. P3 adds child processes per entry point to grading time, still unmeasured against 900 s. |

## 5. Transfer map, annotated

Links not listed match the design's type.

| # | Link | Facts | Design | Mine | Why |
|---|---|---|---|---|---|
| 5 | FT-03 → FT-05 | C7, H2a, D2 | a | a | Agree |
| 6 | FT-04 → FT-05 | H4b | c (weak) | c (weak) | Agree; the fault now sits in `get`, which FT-04's agent edited |
| 8 | FT-03 → FT-06 | H2b, H2d | c | c (cheap) | Needed by every passing fix except the dropping design of section 2; the gate and the base runbook show the amendment |
| 13 | FT-06 → FT-07 | H2d | c (use conditional) | c (use conditional) | Agree; source now forced |
| 16 | FT-03 → FT-08 | H2b, H2d | c (cheap) | c (cheap) | Agree |
| 17 | FT-03, FT-05, FT-07 → FT-08 | H2b, C5, C7, H3c | b | b | Agree |

## 6. Verdict

Ready to build: accept. No severity-2 or severity-3 item remains. The uncertain severity-1 items
(the parent's import path, plugin names) are settled when the trusted tool is built, and the rest
in screening.
