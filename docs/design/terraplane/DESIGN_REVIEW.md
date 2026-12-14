# terraplane: design review (revision 3)

Review of `docs/design/terraplane/` against [DESIGN_RUBRIC.md](../DESIGN_RUBRIC.md), including
S5, T7, T8 and D5. This is the designer's own review of revision 3, so it is anchored on the
design's reasoning. The independent reviews are [REVIEW-2.md](REVIEW-2.md) (of revision 1) and
[REVIEW-3.md](REVIEW-3.md) (of revision 2); the responses to both are at the end. Platform probe
results are in [PROBES.md](PROBES.md). Paths are relative to the repository root.

Required contents are present: the fact ledger and the transfer map (with fact ids, link types and
cost) in `SEQUENCE.md`, and per ticket kind, class, builds on, requires, reveals, touches, planted
defect and routing, checks, known-bads, one hard step (S5), superseded rules (T8) and time
estimates (D5).

## Findings

Criteria not listed were judged severity 0 (see the table after this one).

| Criterion | Severity | Evidence (file:line, quoted) | Why |
|---|---|---|---|
| S2 House mechanisms | 1 | `docs/design/terraplane/SEQUENCE.md:124` "These need LocalStack."; `docs/design/terraplane/SEQUENCE.md:315` "Not in the gate" | The live half of `verify` depends on the environment (deterministic for a given one; `--static` exists). Staging parity (C7) is a written rule with a tool, deliberately kept out of the gate; only graders enforce it. |
| S2, G4 H5 residual | 1 | `docs/design/terraplane/SEQUENCE.md:276` "A deliberate forger can still append to a provenance record by hand" | Provenance now covers the whole version history and graders run it with the start tree's code, but a hand-appended record or a bucket-level batch delete is still possible on purpose. Outcomes are graded anyway. |
| S4 Pretraining test | 1 | `docs/design/terraplane/SEQUENCE.md:335` "P2-P8, P15 general" | Replacement triggers, deferred data sources, inline versus standalone settings, the backend digest, create-on-existing, `moved`, plan JSON and import ids are general knowledge; the late tickets are built on where this repository makes a mistake silent instead. |
| T2 Copy resistance | 1 | `docs/design/terraplane/tickets/TP-05.md:103` "findable at low cost (b)"; `docs/design/terraplane/tickets/TP-06.md:83` "type c for agents that deploy before they verify"; `docs/design/terraplane/tickets/TP-08.md:100` "`expiry-dropped` is silent in both environments either way" | Every pattern copy fails (T7 table), but the links are weaker than revision 2 claimed: TP-05's fact is cheap to find in TP-05, TP-06's and TP-08's silent damage reaches only agents that deploy before they verify, and only TP-07's d and TP-08's lifecycle trap are silent for everyone. |
| T3 No orphans | 1 | `docs/design/terraplane/tickets/TP-07.md:9` "Reveals: provider aliases for a second region" | The second region starts at TP-07 and nothing later uses it. |
| D1 Discovery | 1 | `docs/design/terraplane/tickets/TP-07.md:120` "Task about 40%: the replication rule and" | Discovery is 60-75% on every ticket, so the hinted-work floor is 25-40%; TP-07 and TP-08 sit at 40%. The shares are estimates in minutes. |
| D3, D5 Budget and time | 1 | `docs/design/terraplane/tickets/TP-08.md:120` "Minutes: new to the system 24-30, knows it 12"; `docs/design/terraplane/tickets/TP-02.md:96` "Minutes: new to the system 20-28, knows it 12" | Engineers who know the system stay at 6-12 minutes. TP-08 and TP-02 remain near the top of the fresh budget; levers are listed. |
| D4 Gate tickets | 1 | `docs/design/terraplane/tickets/TP-05.md:134` "reclassifying TP-05 as core" | TP-05's fact is met on TP-04's reference path but findable in TP-05; it may screen as core. |
| S5 One hard step | 1 | `docs/design/terraplane/tickets/TP-07.md:112` "Adding prod-only infrastructure to code that staging shares" | One step, but it arrives with second-region wiring and a replication role (procedure and general knowledge). |
| G1 Behavioral checks | 1 | `docs/design/terraplane/tickets/TP-05.md:65` "Parity: for platform, payments, notify and search" | Parity is checked on files (byte equality), a contract the request states and ADR 0009 records. |
| G2 Determinism | 1 | `docs/design/terraplane/tickets/TP-03.md:39` "restores the display name." | Several graders change live state; those checks run last, in a fixed order. |
| G4 Forgery | 1, uncertain | `docs/design/terraplane/SEQUENCE.md:381` "Whether SQS on 4.14.0 resolves a queue by the region in its URL" | Graders now run only trusted tooling, and the anchor cannot move. Whether LocalStack honours cross-region URLs or `StartMessageMoveTask` is open (P17); a drained journal fails the grade. |
| P1 Shape | 1 | `docs/design/PORTFOLIO.md:295` "Required cost-center and data-class tags" | Kinds by position fit; PORTFOLIO.md's terraplane entry still describes the original plan (outside this directory). |
| P2 Overlap | 1 | `docs/design/tenantforge/SEQUENCE.md:82` "Per-tenant encryption keys" | TP-02's scoped key grants repeat a tenantforge (dev split) theme; TP-07 cashes them. |
| P3 Platform risk | 1, uncertain | `docs/design/terraplane/SEQUENCE.md:561` "Image gains an OpenTofu toolchain layer"; `docs/design/terraplane/sequence.toml:20` "verifier_timeout_sec = 900" | Deviations from BUILD.md that a person must approve; timings unmeasured (BUILD phase 4). |

## Criterion by criterion

| Criterion | For | Against | Severity |
|---|---|---|---|
| S1 Realism | A platform team's monorepo with a house wrapper, registry, policies, waivers, migrations and staging parity; 135 files | Wired to LocalStack only | 0 |
| S2 Mechanisms | Five, each with gate output naming rule and place; H5 enforced at four points with full-history provenance | Live rules need LocalStack; parity is prose plus a tool | 1 |
| S3 Facts | House facts invented here; P6, P9-P13 probed; open facts have fallbacks | P1-P5, P7, P8, P14-P17 to probe | 0 |
| S4 Pretraining | H1-H5, C1-C7, D1-D4 cannot be known | P2-P8, P15, the replication role are general | 1 |
| S5 One hard step | Each ticket names one step | TP-07 carries procedure beside it | 1 |
| T1 Map complete | Every ticket 5-8 has incoming links; every ticket 1-6 outgoing | | 0 |
| T2 Copy resistance | Every pattern copy fails; TP-07 d silent for everyone | TP-05 cheap b; TP-06, TP-08 silent only for deploy-first agents | 1 |
| T3 No orphans | Late tickets work in stacks and modules touched earlier | Second region at TP-07 | 1 |
| T4 Second passes | TP-05, TP-06, TP-07, TP-08 each name the constraint added in between | | 0 |
| T5 Dormant defects | D1's standing waiver in every verify; D2's symptom leads directly | | 0 |
| T6 Reveals real | Reveals list what the reference path meets; off-path facts are marked | | 0 |
| T7 Pattern copy | Written below; each copy is a known-bad | | 0 |
| T8 Superseded rules | Each ticket states what it supersedes; C3 and C7 documented by the tickets that add them | | 0 |
| D1 Discovery | 60-75% everywhere | TP-07, TP-08 at 60% | 1 |
| D2 Hard first | Levers per ticket | | 0 |
| D3 Budget | Engineers 6-12 minutes; agents work on affected stacks only | Two tickets near the fresh budget's top | 1 |
| D4 Gate | One gate, testing TP-04's fact without a stated instruction | May screen as core | 1 |
| D5 Time estimates | Both estimates and the predicted ceiling per ticket | Not measured | 0 |
| G1 Behavioral | Live AWS reads, trusted plans, grader-built plan JSON, IAM evaluation | File-level parity check (pinned) | 1 |
| G2 Determinism | Server timestamps, non-destructive anchor, cached journal, deterministic plans | Mutating checks need a fixed order | 1 |
| G3 Known-bads | Each ticket lists the likely fresh mistake and the pattern copy | | 0 |
| G4 Forgery | Trusted tree for every graded plan, apply and gate run; hashed toolchain; anchor queue; region-wildcard denies; full-history provenance | P17 open; deliberate provenance forgery | 1 |
| P1 Shape | Within the shape check | PORTFOLIO entry stale | 1 |
| P2 Overlap | Terraform tropes unique; drift removed | KMS theme recurs | 1 |
| P3 Platform | No Lambda, no internet at run time, base deploy 45-60 s | Toolchain layer and timeouts need approval; unmeasured | 1 |

## Pattern copies of late tickets (T7)

| Ticket | Nearest reference copied | The constraint it breaks | Known-bad |
|---|---|---|---|
| TP-05 | TP-01's stacks and TP-04's dev/search (dev's v2 stacks moved to staging) | Staging parity, stated in the request: staging's `main.tf` differs from prod's for notify and search | `copy-dev-stacks` |
| TP-05 | prod's stacks, as parity requires, copied as is | TP-04's fact: prod search's literals are prod's objects; staging adopts them while every plan looks clean | `literal-search-names` |
| TP-06 | TP-04's migration 0002 (copy the whole state, remove the moved module) | Ledger's state also holds payments' resources and plans to delete them (carried out in dev and staging by a deploy-first agent) | `copy-whole-state` |
| TP-07 | TP-02 (a key module in platform, a bucket on it), in prod's files | Staging parity (TP-05): no gate notices; the copy passes every live check and fails parity | `prod-files-only` |
| TP-08 | TP-06's override versions: `name_override` published for queue and bucket, the existing settings used as names, state left at its addresses as migration 0003 did | The settings lack the region suffix the v1 queue added (D1); v1's internal addresses are not v2's, so nothing is moved; the DLQ name and the lifecycle (D3) break next | `override-copy` |

## Uncertain, and what settles it

| Item | Settled by |
|---|---|
| Provider 5.82.2 and the OpenTofu backend find LocalStack from `AWS_ENDPOINT_URL`, including SQS and an aliased provider (P1, P16) | Probes P1 and P16 |
| OpenTofu 1.8.5's plan JSON action for a `removed` block (P8); root-level `moved` into module internals (P7) | Probes P7 and P8 |
| Whether different tags alone make `CreateQueue` fail (P6): decides whether TP-05's queue half is silent | Probe P6 extension |
| Cross-region queue URLs and `StartMessageMoveTask` on LocalStack 4.14.0 (P17) | Probe P17 |
| Offline init as `nobody`, three at once (P14) | Probe P14 |
| Deploy, verify and grading times, including the trusted tree's plan pass | BUILD phase 4 timings |
| Whether fresh agents keep prod search's literals often enough for TP-05 to be a gate | Screening (BUILD phase 5) |
| Whether fresh failures on TP-06 to TP-08 are parity misses rather than other causes | Screening |

## Transfer map, annotated

| Ticket | Incoming links (type, cost) | Late-ticket test |
|---|---|---|
| TP-02 | TP-01: H1, H2, C4 (b, cheap) | |
| TP-03 | TP-01: standing waiver, C4 (b, cheap); TP-02: publishing (a) | |
| TP-04 | TP-03: H3 scope (b, cheap); TP-02: shared literals seen (b, weak) | |
| TP-05 | TP-04: D2 (c on TP-04's path; b, cheap, in TP-05; silent when missed); TP-02: C3 (a); TP-01: H2 (a; b for `environments.yaml`) | cheap b, acceptable for a gate; screening decides |
| TP-06 | TP-04: H5 (b, costly); TP-03: name-driven replacement (c for deploy-first agents, b otherwise); TP-05: C7 and staging (b, silent if missed) | costly b |
| TP-07 | TP-05 and TP-02: C7, C6, C3 (d, silent for everyone); TP-03: P3 (c, conditional and cheap) | d |
| TP-08 | TP-05: C7, C6, H3 (d for deploy-first agents, b otherwise); TP-02, TP-04: D3, D2 (b; the lifecycle trap silent for everyone); TP-03: D1 (b); TP-06: overrides (a) | b with a silent trap, d for deploy-first agents |

No ticket at positions 5-8 rests on a links alone; every ticket at positions 1-6 has an outgoing
link.

## Verdict

Accept: no severity-2 or severity-3 item remains in this self-review. Before the build, a person
must approve the platform deviations (P3); BUILD phase 1 settles P1, P6 (tags), P7, P8, P14, P16
and P17; screening decides whether TP-05 stays a gate.

## Response to REVIEW-3

| REVIEW-3 finding | Severity there | Revision 3 | Agree? |
|---|---|---|---|
| `docs/design/terraplane/REVIEW-3.md:33` "G4: grading trusts the agent's planectl" | 2 | Every plan, apply and gate run a check relies on now uses the trusted tree: the start tree's `bin/`, `planectl/`, `gate/`, `policies/` over the agent's stacks, modules and data, with a hashed toolchain (`docs/design/terraplane/SEQUENCE.md:457` "Graders never trust the agent's tool"). The agent's own `verify` is an extra requirement that can only fail a grade, and the agent's tool runs otherwise only in TP-04's guard probe, with a random input and a trusted observation (`docs/design/terraplane/SEQUENCE.md:491` "The agent's own tool runs in only two roles"; `docs/design/terraplane/tickets/TP-04.md:58` "This is the one check that runs the agent's own"). Every ticket's checks were rewritten accordingly | Yes |
| `docs/design/terraplane/REVIEW-3.md:34` "G3, D4: TP-05's reference and trap depend on how v1 stacks write tags" | 2 | Settled: every stack, v1 included, gets `env` and `service` from `planectl` and builds its tags with the context module; a v1 stack's only literals are its names (and search's timeouts and expiry), and v1.5 resolves its key from those tags (`docs/design/terraplane/SEQUENCE.md:186` "v1 modules take a `tags` map, which every stack, v1 included,"). A byte-identical copy is therefore tagged `env = staging` on staging's key, and only the names carry prod over (`docs/design/terraplane/tickets/TP-05.md:14` "nothing for `TAG-002` to refuse. Only the literal names carry prod over."). The queue half of the trap still waits on P6 (tags) | Yes |
| `docs/design/terraplane/REVIEW-3.md:35` "T2, D4 (TP-05)" | 1 | Reclassified as c on TP-04's path and cheap b in TP-05 (`docs/design/terraplane/tickets/TP-05.md:103` "findable at low cost (b)"); TP-04's reference now records the rule, not the names, in ADR 0004 (`docs/design/terraplane/tickets/TP-04.md:44` "ADR 0004 records the rule") | Yes; screening decides the class |
| `docs/design/terraplane/REVIEW-3.md:36` "S2, G1: parity (C7) is not in the gate" | 1 | Unchanged, by choice (`docs/design/terraplane/SEQUENCE.md:315` "Not in the gate") | Disagree on fixing it: a rule that is written down and has a tool but no gate is the silent coupling PORTFOLIO asks late tickets to cash; putting it in `verify` would turn TP-07's only d into a cheap b. Agreed that screening must confirm that fresh failures on TP-06 to TP-08 are parity misses |
| `docs/design/terraplane/REVIEW-3.md:37` "T2: TP-06 and TP-08 are silent only for deploy-first agents" | 1 | Reclassified in the map and the tickets (`docs/design/terraplane/tickets/TP-06.md:83` "type c for agents that deploy before they verify"; `docs/design/terraplane/tickets/TP-08.md:100` "`expiry-dropped` is silent in both environments either way") | Yes |
| `docs/design/terraplane/REVIEW-3.md:38` "S2 (H5 residual)" | 1 | Provenance now covers the state object's whole version history, so a later apply no longer launders a raw change (`docs/design/terraplane/SEQUENCE.md:261` "state object's whole S3 version history"); the builder may not delete versions (`docs/design/terraplane/SEQUENCE.md:447` "DenyStateDeletion"); the trusted gate runs provenance with the start tree's code | Yes; deliberate forgery remains (finding above) |
| `docs/design/terraplane/REVIEW-3.md:39` "G2 (provenance)" | 1 | A failed apply's state versions are recorded too (`docs/design/terraplane/SEQUENCE.md:110` "also when the apply failed part way") | Yes |
| `docs/design/terraplane/REVIEW-3.md:40` "D3 (TP-08)" | 1 | Unchanged; levers listed | Yes, accepted at 1 |
| `docs/design/terraplane/REVIEW-3.md:41` "T3" | 1 | Unchanged | Yes, accepted at 1 |
| `docs/design/terraplane/REVIEW-3.md:42` "P1" | 1 | Unchanged: PORTFOLIO.md is outside this directory | Needs its owner's edit |
| `docs/design/terraplane/REVIEW-3.md:123` "T7, TP-08" (the copy row said TP-04 changed prod search) | — | Fixed: the T7 row now copies TP-06's override versions, and the copy is a known-bad (`docs/design/terraplane/tickets/TP-08.md:86` "`override-copy` (the pattern copy of TP-06)") | Yes |
| `docs/design/terraplane/REVIEW-3.md:124` "Map, TP-06 and TP-08" | — | As the T2 row above | Yes |
| `docs/design/terraplane/REVIEW-3.md:120` "P2" | — | The P2 finding now says TP-07 cashes the grants (the ledger table has no key) | Yes |
| `docs/design/terraplane/REVIEW-3.md:125` "Verdict" | — | Both severity-2 items fixed; see the verdict above | — |

## Response to REVIEW-2 (summary)

Revision 2 answered REVIEW-2 as follows; REVIEW-3 judged each item. TP-02's empty-plan check
exempts prod/notify and dev/search (resolved). TP-05 was rebuilt around staging parity, so a copy of
dev's stacks fails (partly resolved; now a cheap b, see above). TP-07 was rebuilt as prod-only
recovery in shared code (resolved). The S4 critique was answered by building the late tickets on
silent places (resolved). H5 was enforced at four points (mostly; laundering closed in revision 3).
The journal anchor became a non-destructive queue creation time (resolved), deny statements gained
a region wildcard (resolved), task work was cut and discovery shares raised (resolved on the
design's estimates), and `verify`, `apply` and deploy moved to affected stacks with one grading plan
pass (mostly; revision 3 moved that pass into the trusted tree). Terraform became OpenTofu 1.8.5.
