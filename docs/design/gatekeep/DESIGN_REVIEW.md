# gatekeep: design review (revision 5)

The author's review of revisions 3 and 4 against [DESIGN_RUBRIC.md](../DESIGN_RUBRIC.md) and PORTFOLIO's
rules for late tickets, answering `REVIEW-3.md` (and, before it, `REVIEW-2.md`). Evidence paths are
relative to `docs/design/gatekeep/` unless they start at the repository root.

## Findings on revision 4

| Criterion | Severity | Evidence (file:line, quoted) | Why |
|---|---|---|---|
| T2 (GK-05) | 1 | `SEQUENCE.md:568` "GK-04's contracts that any holder derives children offline"; `tickets/GK-05.md:96` "is no limit at all" | GK-05 rests on a d link the round-1 probe plan breaks on (a per-token key). A fresh agent who reads `delegation.rs` and ADR 0002 can still reach it; round 2 decides. |
| T2 (GK-06) | 1 | `SEQUENCE.md:569` "A version the database calls active can be one the gateway does not enforce" | The replaced GK-06 rests on a c link from GK-01; a solver who keeps the rule's id never meets the refusal, and one who checks `/admin/snapshot` sees it in one loop. Round 2 decides. |
| T2 (GK-07) | 1 | `SEQUENCE.md:573` "The layer rule is in ADR 0003" | GK-07 rests on a costly b: a reporter's request names no rule, scope or bundle, so finding the deciding rule means tracing layers and plan data. Kept as the gate candidate; probe 9 decides. |
| T4 (GK-08) | 1 | `SEQUENCE.md:580` "GK-01's contract (a piece of configuration the gateway cannot build never loosens" | GK-08's collision uses GK-01's contract and the base rule of ADR 0005, not a constraint added between GK-02 and GK-08. It breaks the copy (check 7), which T2 and PORTFOLIO rule 1 ask for; T4's "added in between" is met only by GK-04's and GK-05's tenant rules, which a tenant key satisfies. |
| G4 (floor) | 1 | `SEQUENCE.md:357` "differs from the text below" | Cargo configuration, vendored sources, wrappers, linker and runner are the graders'; what remains is PLATFORMS' floor (the C library and loader `rustc` loads). |
| P3 | 1 | `SEQUENCE.md:345` "with exactly this text" | The build model is complete on paper; B3, B5 and B6 decide it (PROBES-TODO 1 to 6). |

Criteria at 0: S1, S2 (the released `gatectl` links no gateway crate; B9 runs it on every start
state; a failed `build` now has defined behavior), S3, S4, T1, T3, T5, T6, T7, T8, D1, D2, D4, D5,
G1, G2, G3, P1, P2 (noted below).

## Response to REVIEW-3

| REVIEW-3 item | Change (or reasoned rejection) |
|---|---|
| T2, GK-05 to GK-07 (`REVIEW-3.md:219`) | **GK-05: retyped and replaced.** #7 is now b, cheap (skippable, self-explaining), #8 and #9 a. The new link #24 is a d: bots become children of the integration token while each keeps its own legacy limit, and GK-04's contract makes children share their parent's limits; the fix is the `actor` key, the identity GK-04 built for `X-GK-Principal`, made relabel-proof (first label, `tickets/GK-04.md:39` "the first caveat that has one"). The copy that mints bots as GK-04 does fails the per-bot check. GK-01's reference no longer adds the compile error to `/admin/snapshot`, which its request did not ask for (`SEQUENCE.md:118` "the gateway's log gives a compile"). **GK-06: accepted as b and strengthened.** #12 is b. The new #25 makes upstream failures free of charge, which only GK-02's commit rule can grant. **GK-07: rewritten.** See the T7 row. |
| T2, T4, GK-08 (`REVIEW-3.md:220`) | **Changed.** GK-08 now meets a collision (#26): GK-01's keep-last-good contract against ADR 0005's "no deploy loosens a limit", in a registry that drops a limiter whose `build` fails (`tickets/GK-08.md:18` "registry.rs calls each instance's"), a fact in no document (`SEQUENCE.md:233` "nowhere in the docs"). The copy of `TokenBucket` fails check 7 (a misspelt plan in a deploy). Newcomer 24 minutes. #19 to #21 are retyped a. |
| G4, vendored sources (`REVIEW-3.md:221`) | **Changed.** The start tree's `.cargo/config.toml` is given verbatim and names no directory or program; the grader compares it, and writes its own `CARGO_HOME/config.toml` naming only `/opt/gk-grader/vendor` (`SEQUENCE.md:345` "with exactly this text"), which the manifest checks before the build. `/opt/cargo-vendor` is the agent's and never used by a grader; build scripts that run are the manifested vendored crates'. |
| G4, database writes (`REVIEW-3.md:222`) | **Changed,** per PLATFORMS' new rule: grader inserts into `gk` tables use the builder identity; the verifier reads base tables by qualified name with a fixed search path (`SEQUENCE.md:381` "it never reads a view or calls a"); `admin-svc` in the fleet reads the same way. A known-bad trigger (escalation, a filtered audit view) is in Protected writes and probe 10. |
| G4, minor (`REVIEW-3.md:223`) | **Changed.** `C6-source-paths` fails closed on non-literal arguments and any `#[link]`; the environment claim now says what `run_repo` does (overrides every variable Cargo and rustc read; `RUSTUP_TOOLCHAIN` inert); copies take the copy time as mtime. |
| T7, GK-07 (`REVIEW-3.md:224`) | **Changed.** The request is a reporter's: it names no rule, scope, console or tenant pattern. The realistic search fixes are known-bads that keep the staff exception: the plan data changed (credentials already issued keep the scope, `tickets/GK-07.md:60` "the data a search for the scope also finds"), and the staff exception placed beside the isolation rule (`tickets/GK-07.md:63` "beside the isolation rule"), which the layer rule refuses. The straw-man copy is gone. |
| T6 (`REVIEW-3.md:225`) | **Agreed.** GK-04's reveal is now what its checks force (children share the root's limits; the label in the header), not where the code lives. |
| S2 (`REVIEW-3.md:226`) | **Changed.** A failed `build` is defined: at the base the instance is left out (H4f), since GK-08 the previous one stays; at start-up the gateway refuses to start. |
| P3, D3 (`REVIEW-3.md:227`, `REVIEW-3.md:228`) | **Agreed, open.** The probes in PROBES-TODO now include each sub-point (linker flavor, writable `CARGO_HOME`, the seeded target built in the grading environment, mtimes). |
| G2 (`REVIEW-3.md:229`) | **Changed.** GK-08's probes use a spare token S, never X. |
| Other, `admin-svc` credentials (`REVIEW-3.md:230`) | **Changed.** It reads with the verifier identity as `gkgrader`, under the read rule. |
| Other, GK-01's snapshot field (`REVIEW-3.md:231`) | **Agreed.** Removed (rule 6). |
| P2 (`REVIEW-3.md:232`) | **Agreed, kept.** ragdesk's cross-tenant capstone is a cache key that omits the tenant; GK-01's is a reload that fails open; GK-07's is a rule and issued scopes in the deciding layer. |
| Other, `sequence.toml` comment (`REVIEW-3.md:233`) | **Fixed.** |

Also fixed while revising: isolation is decided by policy alone; the tenant slot no longer refuses a
path tenant (it could not have, or GK-01's fail-open and GK-07's reads would be impossible), so
GK-03's and GK-04's cross-tenant checks expect the tenant layer's 403.

Retyped as REVIEW-3 asks: #8, #16 and #17 a; #15 b. Rejected: none.

## Response to the blind probe

PROBES-TODO 9, round 1: a fresh model given only each request and one line of context wrote plans
for GK-05, GK-06 and GK-07. GK-07 passed. GK-05's plan keyed each bot's limit on its own child token
(the #24 resolution as revision 3 stated it), and GK-06's plan refunded upstream failures in the
rate-limit layer on a typed marker (#25's resolution). Both cruxes were good engineering from the
request, so neither carried experience: severity 3 for those tickets' transfer, as the design said
it would be.

| Ticket | Change | Why the probe plan now fails, and what the experienced agent knows |
|---|---|---|
| GK-05 | Same request. The crux moves from "per-bot limits" to the identity a bot's limit hangs on. The base no longer has an `actor` key kind; GK-05 adds one on `Principal::actor()` | The plan's per-token bucket is no limit here: a child is a chain any holder extends offline (GK-04), so every token a bot derives is a fresh key (`tickets/GK-05.md:78` "Each bot's bucket keyed on its own child token"). A per-label key falls to a relabelled derivation. The experienced agent built both facts in GK-04: its checks made it accept a grandchild the grader built offline, and send the first label as the delegate's identity because later holders cannot change it (`SEQUENCE.md:568` "GK-04's contracts that any holder derives children offline") |
| GK-06 | Replaced. As a hostname-leak fix it could not carry experience: the plan reached the audit split, header scrubbing and refunds by default. The new GK-06, "A contractor ran a bulk export", is a fix at the same position whose natural change (delete a 2025 workaround rule in a new bundle version) the gateway refuses because the version drops a rule without `retires` | Every tool the plan uses reports success: `check-policy`, `verify`, `deploy`, `policy status` (`tickets/GK-06.md:24` "only the gateway knows what it enforces"). The gateway keeps v1 and the contractor still exports (`tickets/GK-06.md:47` "The workaround rule deleted in"). The experienced agent met a version the database calls active but the gateway does not enforce as GK-01's incident, and built `enforced` to see it (`SEQUENCE.md:569` "A version the database calls active can be one the gateway does not") |

GK-06's replacement keeps no orphans (bundles: GK-01, GK-05; bulk routes: GK-03) and collides on
its second pass (GK-01's and GK-05's versioning meet the supersession check). It also gives GK-07 a
real incoming link: a GK-07 fix that replaces `support-read-all` meets the same refusal
(`SEQUENCE.md:575` "met in GK-06 by every solver who"). The hostname-leak content leaves gatekeep.
The GK-05 and GK-06 requests are in the scratchpad's `gk-probe/round2/` for a blind re-probe; GK-05's
text is unchanged on purpose, since its crux moved into the machinery, not the wording.

Residual risks: a fresh GK-05 agent who reads `delegation.rs` and ADR 0002 can reach the identity
rule (b for it, d for the experienced agent); a fresh GK-06 agent who keeps the rule's id and
narrows it never meets the refusal (a valid alternative), and one who checks `/admin/snapshot` after
deploying sees it in one loop. Both are what the probe should measure.

## Build-safety probes applied (revision 5)

BUILD phase 1 (PROBES-TODO items 1 to 8, 10, 11) ran on `odyssey-build-3`; results are in
`SEQUENCE.md` ("Probe results") and `sequences/gatekeep/testing/fact_probes/RESULTS.md`. With the
full grading model on, nothing of the agent's ran as `gkbuild` or `gkgrader`, and builds are 15
times or more under budget. The eight required changes are now in the design proper, with no
ticket's crux changed:

| # | Change | Where |
|---|---|---|
| 1 | The host linker is named (`CARGO_TARGET_<host>_LINKER=/opt/gk-grader/host-link`), a path that exists only while the image builds `target-sut`; a warm grading build links no host unit, and a miss fails closed instead of running main's `cc`. There is no cold grading path | Grading model item 5; B5; Pinned versions |
| 2 | No `CARGO_TARGET_<T>_RUNNER` (Cargo 1.88 rejects an empty one) | Grading model item 5; B6 |
| 3 | The ancestor `.cargo` check is the only defence for `[env]`, `paths` and `[source]`, and stays fail-closed for every entry type | Grading model item 5; Protected writes; B6 |
| 4 | `C6-source-paths` fails closed on `use ... as` renames, include names passed into macros, metavariable attributes and invocations, `asm!`, `global_asm!`, `naked_asm!`, `debugger_visualizer` and `#[link]`; the grader also runs `c6check` | Grading model item 5; C6 |
| 5 | The manifest records type, mode, owner and hash without following links; `/` and `/opt` are checked like run homes' parents | Grading model item 2; Protected writes |
| 6 | `chmod -R a+rX` on both vendor directories and `target-sut` before the manifest | Pinned versions |
| 7 | `gk.*` is read with the builder identity after a `relkind = 'r'` check; the superuser verifier reads only the catalog and `audit.events` (PLATFORMS' amended rule) | Grading model item 8; Protected writes |
| 8 | `CARGO_HOME` is `/opt/gk-grader/cargo-home`, root-owned, read-only, manifested | Grading model item 5 |

Pins are now the probed ones (Rust 1.88.0 image digest, the locked crate versions). The gatekeep
build stays on hold pending the round-2 screening result.

## Transfer map for GK-05 to GK-08, revision 4

| # | Link | Type | Holds because |
|---|---|---|---|
| 24 | GK-04 → GK-05 | d | Offline derivation and the first-label identity (GK-04) against per-bot limits: the default per-token key fails |
| 7, 10, 11 | GK-01, GK-03, GK-04 → GK-05 | b, cheap | Bundles naming `basic:*`; `encoded_slash`; the pin |
| 8, 9 | GK-01, GK-02 → GK-05 | a | Versions; legacy tier config |
| 27 | GK-01 → GK-06 | c | A version the database calls active can be unenforced; the natural fix is refused while every tool reports success |
| 28 | GK-05 → GK-06 | b/c | `retires` |
| 29, 30 | GK-03, GK-04 → GK-06 | b; a | Bulk routes and policy-governed reads; narrowed child scopes |
| 17 | GK-05, GK-06 → GK-07 | b/c | The same refusal for a fix that replaces `support-read-all` |
| 15 | GK-01 → GK-07 | b (costly) | Tracing layers and plan data from a reporter's request (round 1: passed) |
| 16, 18 | GK-01, GK-05 → GK-07 | a; b | Versions; legacy rows |
| 26 | GK-01, GK-02 → GK-08 | c/d | Keep-last-good against never-loosen in a registry that drops failed builds |
| 19, 20, 21 | GK-02, GK-01, GK-04 → GK-08 | a | Copyable from GK-02's reference |

**Verdict:** ready for the round-2 blind probe and a further review.
