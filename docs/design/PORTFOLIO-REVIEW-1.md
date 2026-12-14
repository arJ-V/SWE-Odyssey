# Portfolio review 1: rulings on the 16 new designs (2026-12-06)

The owner accepted an outside review of the 16 new designs (nanolm, evalhouse, ragdesk, schedgrid,
kubeharbor, pagerline, monoforge, seatlock, cdcbridge, streamyard, dagworks, govdata, gridboard,
uiforge, formcraft, cartflow). These rulings bind every design and its later build. Per-design
revisions are recorded in each design's own "Portfolio review 1" section.

## Cross-cutting rulings

1. **Agent-callable reset: build once, in the platform.** One controller operation restores every
   reset service to production during the agent's turn. Sequences with cluster-wide or long-lived
   state rely on it (govdata roles, kubeharbor etcd, pagerline silences, streamyard topics,
   cdcbridge slots). Built after the relaybox pilot, before wave 1. Designs must not build their own.
2. **Production data is generated in an image build stage**, not committed. Physical Postgres
   data directories (ragdesk, cdcbridge, govdata) are created inside the build stage on the
   target image, because a data directory is tied to CPU architecture, glibc collation version and
   the exact Postgres minor release. No binary data directories in git.
3. **`tar -m` and the grader-scratch fix are approved** as platform changes now.
4. **Gates outside the repository stay the default, but never as Python bytecode.** `.pyc` is one
   `dis`/`marshal` call from source. Use a small compiled helper, or keep the gate logic off the
   agent's filesystem (evalhouse).
5. **One shared blob store.** nanolm and schedgrid use one small resettable S3-compatible store
   (Go, Postgres-backed or file-backed), built once as platform code. No MinIO: it no longer
   publishes community images.
6. **Free-text notes as a crux source are limited.** Where a crux lives in a note (run notes,
   partner notes, support notes, approval notes), the design must show (a) the graded outcome is
   machine-checkable and does not depend on reading the note's wording one particular way, and
   (b) dumping every note in one query does not hand over the later tickets' cruxes, because the
   note names a fact whose consequence still needs production data to act on, or because notes
   sit among enough realistic unrelated notes that the dump is not a map.
7. **Reset-heavy designs prove reset stability first.** kubeharbor and pagerline must pass 10
   consecutive cold resets within budget, with no readiness flake, before a full build is
   authorised. The same probe applies to any design whose reset takes over 30 s.
8. **Long grading is solved, not timed out.** Grading should finish in about 5 minutes. A design
   whose grading needs 1500-1800 s solves it in the probe phase (trusted build caches, smaller
   build graphs, pinned architecture), not with a longer verifier timeout.
9. **Growth scope waits for the relaybox pilot.** If the pilot shows the repo/runtime wall, not raw
   size, carries difficulty, every design builds its 0.9-1.0M first cut (saves about 100 agent-days).
   **Decided 2026-12-06 after the pilot (PILOT-V4.md): full size.** The wall carried correctness
   (RB-03 fresh 1/3) but not time (fresh 4.5-7 min against 10-14). Every design builds its full
   growth target (about 1.4M where the design says so), relaybox first; no 0.9-1.0M first cut.
10. **Infrastructure probes before wave 1 builds.** After the relaybox pilot passes, each wave-1
    design's P-list stack probes run on a box (about one day each) before its build is authorised.

## Wave 1 (provisional, after the pilot)

streamyard (Go), cdcbridge (Kotlin), govdata (SQL), schedgrid (Go + Python; validates the shared
blob store). ragdesk moves out of wave 1 until its forced count rises. uiforge goes to the last wave.

## Per-design revisions requested

| Design | Revision |
|---|---|
| ragdesk | Promote one or two of RD-05/06/07 to forced; build the data directory in the image stage; note check (ruling 6) |
| formcraft | Move at least one forced crux off the Pipewell CRM peer so one metadata dump does not carry three tickets; note check |
| gridboard | Add two or more forced cruxes and plan a 0.9M first cut, or report that it cannot be done. Result: one added (GB-05), 0.91M cut, deferred to the last wave |
| uiforge | Replace pixel diffs with computed-style, DOM and layout checks; bring grading near 5 minutes |
| seatlock | Trusted NuGet and incremental build caching so a grade's build is fast; drop the 1500 s timeout; note check |
| monoforge | Pin amd64; trim MO-08's build graph so grading is under 5 minutes |
| cartflow | Varnish instead of the custom Fastedge CDN; stay on Next.js 15.5 |
| govdata | Explicit isolation for role changes in rehearsals (cluster-wide roles); data directory in the image stage; note check |
| cdcbridge | Data directory in the image stage |
| nanolm, schedgrid | Use the shared blob store (ruling 5); nanolm note check |
| evalhouse | Gate not as bytecode (ruling 4) |
| kubeharbor, pagerline | Ten-cold-reset acceptance probe (ruling 7) |
| streamyard | Ticket prefix renamed SY to SX (done 2026-12-06) |
