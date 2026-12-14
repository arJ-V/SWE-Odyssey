# terraplane: re-screen of revision 2 (REVIEW-3)

This is an independent re-screen of revision 2: `SEQUENCE.md`, `sequence.toml`, `tickets/TP-01.md` to
`TP-08.md` and `PROBES.md`. It is judged against DESIGN_RUBRIC.md, including its new rule that a
type-c link counts only if the failure is met on the earlier ticket's reference path. The method is
REVIEW-2's: reasons before verdicts, and no fixes proposed. Everything above "The author's
disagreements, judged" was written before reading "Response to REVIEW-2" in `DESIGN_REVIEW.md`.

Evidence paths are relative to `docs/design/terraplane` unless they start with `docs/`, `scripts/`
or `archive/`.

## REVIEW-2's severity-2 and -3 items

| Item (REVIEW-2) | Status | Evidence | Why |
|---|---|---|---|
| Other, severity 3: TP-02's empty-plan check contradicts D1 | Resolved | `tickets/TP-02.md:60` "The grader's plan pass shows no resource changes in any stack except"; `SEQUENCE.md:479` "exempt from identity checks and prod/notify from" | Both exemptions are now stated, in the ticket and in the toolkit. |
| T2, T7 (TP-05), severity 2: a copy of dev's stacks passes | Partly | `tickets/TP-05.md:82` "copy-dev-stacks"; `tickets/TP-04.md:44` "ADR 0004 and the state-operations runbook record the incident and the rule"; `tickets/TP-05.md:36` "shares nothing with dev or" | Parity closes the dev-copy escape, and a verbatim copy of prod now breaks on D2. But the start state records the fact that breaks it: TP-04's reference writes the incident into ADR 0004. The request also asks for staging's own resources that share nothing. Under the type table that makes the link b, not c, and cheap for a careful agent. Severity 1 remains. |
| T2, T7 (TP-07), severity 2: TP-02's pattern on a second provider passes | Resolved | `tickets/TP-07.md:79` "prod-files-only"; `tickets/TP-07.md:83` "mirrored-unconditional" | Copying TP-02 into prod's files breaks parity, and mirroring it to staging breaks prod-only. Neither the request nor verify points at parity (see TP-07 below), so the d link is real. |
| D4, severity 2: the gate fails only by ignoring an instruction | Partly | `tickets/TP-05.md:124` "reclassifying TP-05 as core" | The naming instruction is gone, and parity forces the agent through prod's literals. The gate's strength is still doubtful (row above). The trap's silence now also depends on an unpinned base detail (new item below). The lever covers the class. Severity 1 remains. |
| S4, severity 2: c links rest on general facts and are cheap in prod | Resolved | `SEQUENCE.md:30` "they become expensive only where this repository" | The design now says this itself and builds the late tickets on silent places instead: parity, adoption, unenforced grants, and unprotected environments that are applied first. A caveat on how silent they are follows below. |
| S2 (H5), severity 2: migrations not enforced | Mostly | `SEQUENCE.md:255` "The rule is enforced in four places"; `SEQUENCE.md:154` "Anything else is refused (H5)" | Four things make the house path the natural one: read-only tf, provenance checks, refusal of import blocks, and apply refusals. Residual exploit paths are listed below at severity 1. |
| G2, severity 2: receiving the journal is timing-dependent | Resolved | `SEQUENCE.md:281` "Reading it is a non-destructive"; `SEQUENCE.md:285` "cached in"; `scripts/atlas/templates/test.sh:224` "ATLAS_VERIFIER_PROFILE=verifier ATLAS_OUT="; `scripts/atlas/templates/test.sh:317` "mkdir -p -m 700" | The anchor is now read without receiving. The journal is read once and cached in `$ATLAS_OUT`. test.sh points that at `$WORK/results` for both run.sh and the regression run, and deletes and recreates `$WORK` with mode 700 at every verification. |
| G4, severity 2: the journal can be drained, or purged from another region | Resolved | `SEQUENCE.md:290` "any region, so a request signed for another region"; `SEQUENCE.md:466` "fails if the setup's apply events are missing" | The anchor time can no longer move. Draining the journal now fails the grade instead of forging it. A different forgery path opened (new item below). |
| D1, severity 2: late discovery shares cap the hint test | Resolved, on the design's estimates | `tickets/TP-07.md:118` "Discovery about 60%"; `tickets/TP-08.md:110` "Discovery about 60%" | The hinted floor (1 - d) is now 25-40%, under the 50% core target. The task cuts are real (TP-02 lost its rule; TP-06 moves only the table). The shares are still estimates in minutes. |
| D3, P3, severity 2: Terraform time against the 1800 s and 900 s budgets | Mostly | `SEQUENCE.md:399` "touch only affected stacks: typically 2-6 stacks, 15-45 s"; `SEQUENCE.md:481` "A grader runs one plan pass and at most one targeted apply" | verify and deploy now cover only affected stacks, and grading makes one plan pass. TP-08 is still estimated at 24-30 fresh minutes (severity 1). Part of the saving came from dropping the floor's own plan pass, which reopens a forgery path (below). |

All of REVIEW-2's severity-1 items are resolved except three. T3 is accepted. P2 is accepted at 1. P1 is still open, because PORTFOLIO.md is unchanged.

## Findings on revision 2

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| G4: grading trusts the agent's planectl | 2 | `SEQUENCE.md:468` "per grading run (builder key, as nobody), cached"; `SEQUENCE.md:469` "over the cached plan JSON, and its verify --static over a copy of the final tree"; `SEQUENCE.md:446` "judge the final tree's static rules and the grader's saved plan JSON"; `scripts/atlas/grader_lib/atlas_grader.py:226` "Run a command of the repository under test against the platform" | Every plan the grader reads runs the agent's bin/planectl: plan_all, own_verify, TP-03's and TP-04's applies, and TP-08's behaviour apply. Revision 1's floor planned with the start tree's code; this floor judges the agent-produced JSON. An agent could edit planectl to write empty plans and no-op applies, and that passes the H3 floor, the empty-plan checks and the grader's applies. Example: TP-08 with sources switched, v1 deleted, no moved blocks and nothing applied passes every check. Tickets legitimately edit planectl/ (TP-04, TP-05), so a diff cannot catch this. The forgery table nevertheless says the floor covers "weaken planectl". |
| G3, D4: TP-05's reference and trap depend on how v1 stacks write tags | 2 (uncertain) | `SEQUENCE.md:41` "the legacy v1 stacks still hold literals in"; `SEQUENCE.md:185` "v1 modules take a hand-written"; `tickets/TP-05.md:44` "the literal names move from main.tf into stack.yaml settings"; `tickets/TP-05.md:68` "tags env = staging and the catalog owner"; `tickets/TP-02.md:34` "with the inline rule changed to aws:kms on the same alias (from" | The reference moves only names. Suppose prod/notify's and prod/search's main.tf hold hand-written tags with env set to prod, as the base describes. Then staging's byte-identical copies are tagged env prod, TAG-002 refuses them, and the reference fails verify and the staging-tag check. The v1.5 bucket also takes its key alias from var.tags env, so staging's bucket lands on prod's key. The designed silent adoption then never happens: a verbatim copy is refused at plan, and the refusal leads to the lines that hold the names. Pinning where v1 stacks get their tags at TP-05's start settles this. |
| T2, D4 (TP-05) | 1 | `tickets/TP-04.md:44` "record the incident and the rule"; `docs/design/DESIGN_RUBRIC.md:42` "Failing first: the start state shows the fix, not the failure that motivated it"; `tickets/TP-05.md:36` "shares nothing with dev or" | The fact is met on TP-04's reference path, so the new rule's condition holds. But TP-05's start state shows the failure as well as the fix (ADR 0004), and the request states the outcome the fact protects. That a name is an object's identity is general knowledge. Expect fresh solves above the gate band; the design's lever reclassifies the ticket. |
| S2, G1: parity (C7) is not in the gate | 1 | `SEQUENCE.md:306` "Not in the gate; planectl env diff staging prod shows differences"; `tickets/TP-07.md:27` "nothing of this exists in dev or staging" | Parity decides TP-06, TP-07 and TP-08 through TP-05's regression check. It appears in none of their requests and not in verify; only ADR 0009, a runbook and a side command carry it. This is fair under PRINCIPLES 5.4, but it is a rule in prose. Screening should confirm that fresh failures on TP-06 to TP-08 are parity misses and not other causes. |
| T2: TP-06 and TP-08 are silent only for deploy-first agents | 1 | `SEQUENCE.md:121` "plan, policy check and no-destroy check for each affected stack"; `SEQUENCE.md:514` "deploy replaces dev's and staging's table before prod refuses"; `SEQUENCE.md:519` "Silent: a wrong move recreates staging's queues and bucket" | verify plans every affected stack, prod included. With shared code, prod's refusal and its forcing attribute appear before any apply for an agent that verifies before deploying. The dev and staging damage therefore bites only agents that deploy first. In TP-08, only expiry-dropped is silent in both environments. |
| S2 (H5 residual) | 1 | `SEQUENCE.md:258` "current version must be one that"; `SEQUENCE.md:269` "A deliberate forger can write a provenance record by hand" | Provenance checks only the current version. Running raw tofu with planectl's work directory, then any planectl apply that writes the state, leaves a recorded version and no trace. The floor does not re-run provenance with the start tree's code. |
| G2 (provenance) | 1 (uncertain) | `SEQUENCE.md:109` "then record the new state object's version id in" | The design does not say what happens when tofu apply fails after writing state. A retry with nothing left to change writes no new version, so verify could stay red with no tool path to clear it. |
| D3 (TP-08) | 1 | `tickets/TP-08.md:114` "Minutes: new to the system 24-30, knows it 12" | Still at the top of the fresh budget. |
| T3 | 1 | `tickets/TP-07.md:9` "provider aliases for a second region" | Unchanged and accepted. P1 now probes an aliased provider. |
| P1 | 1 | `docs/design/PORTFOLIO.md:295` "Required cost-center and data-class tags"; `docs/design/PORTFOLIO.md:282` "A Terraform monorepo" | The portfolio entry, including its stack (Terraform), still describes the original plan. |

### Copy exercise (T7), positions 5 to 8

| Ticket | Reference copied | Evidence | The copy, and what breaks it |
|---|---|---|---|
| TP-05 | TP-01 and TP-04's dev/search, or prod's stacks as the request asks | `tickets/TP-05.md:82` "copy-dev-stacks"; `tickets/TP-05.md:76` "literal-search-names" | Copying dev's v2 stacks to staging breaks parity. Copying prod's four directories byte for byte, with staging stack.yaml files, exposes two problems. Notify's names visibly contain prod. Search's literals adopt prod's queue and bucket, silently only if tags are already derived from the environment (row above); otherwise TAG-002 stops the copy at plan. T7 holds. |
| TP-06 | TP-04's migration 0002, and TP-01's new-service stacks | `tickets/TP-06.md:65` "copy-whole-state"; `tickets/TP-06.md:62` "computed-names" | A whole-state copy leaves payments' queue, bucket and role in ledger's state, which then plans to delete them. Computed names replace the table. Literal overrides per environment break parity (staging-diverges). T7 holds. |
| TP-07 | TP-02 (key module in platform, bucket on the key) and TP-06 (a module version) | `tickets/TP-07.md:79` "prod-files-only"; `tickets/TP-07.md:83` "mirrored-unconditional" | Changing prod's files only passes every live check and fails parity. Mirroring the change to staging makes staging replicate. Only an agent that knows C7 builds the settings-driven switch. T7 holds. |
| TP-08 | TP-06's override version | `tickets/TP-08.md:76` "region-suffix-lost"; `tickets/TP-08.md:80` "expiry-dropped" | Publish queue v2.2 and bucket v2.4 with name_override, and use the existing settings as overrides. The outbound setting lacks the region suffix that the v1 module added (D1). TP-06 moved state at the same address, so there is no moved precedent (swap-without-moved). The DLQ shape (D1) and the lifecycle (D3) break next. Every break except expiry-dropped shows as a refused prod plan. T7 holds. |

### TP-05 and TP-07: realism, determinism, gradeability, and reading the answer off the start state

| Ticket | Question | Evidence | Judgment |
|---|---|---|---|
| TP-05 | Realism | `tickets/TP-05.md:33` "Staging must run exactly prod's stack code" | Realistic: one code path per service with values per environment, and legacy literal names in prod. |
| TP-05 | Determinism | `SEQUENCE.md:361` "Open: whether different tags alone make CreateQueue fail" | Under parity only the tags differ, so the queue half of the trap rests on this open probe. The bucket half (a 200 response) holds. The trap's overall silence also needs the tags question settled. |
| TP-05 | Gradeability | `tickets/TP-05.md:63` "Nothing shared: every object in a staging state was created by the agent" | Sound: creation time against T_seal, no physical id in two states (read with the verifier key), and byte-level parity. |
| TP-05 | Answer off the start state | `tickets/TP-04.md:44` "record the incident and the rule" | Largely yes. ADR 0004 records the incident, dev/search's renamed objects show the rule of one set of names per environment, and the request asks for staging's own resources. The trap catches only agents that never ask which literals are identities. |
| TP-07 | Realism | `tickets/TP-07.md:26` "For failover, the payments worker must be able to read the copy" | Realistic: prod-only disaster recovery switched by settings in shared code, a regional key in platform, and read access for failover. |
| TP-07 | Determinism | `SEQUENCE.md:365` "Open: whether the destination is validated" | The checks read configuration only (P11). The reference enables the copy's versioning before it creates the rule. Staging's provider alias must still resolve when dr_region is unset (a build detail). |
| TP-07 | Gradeability | `tickets/TP-07.md:69` "Only prod: dev's and staging's statements buckets have no replication configuration" | Sound: live configuration read with the verifier key, iam_allows, the prod-only checks and parity. |
| TP-07 | Answer off the start state | `tickets/TP-07.md:27` "Only prod replicates: nothing of this exists in dev or staging" | No. Neither the request nor verify points at parity; only ADR 0009, the runbook and planectl env diff do, and an agent finds them only by asking who else runs the file. That cost is intended and fair, since the rule is written down. The worker's kms:Decrypt grant is general knowledge plus ADR 0008, so it is cheap. |

### Exploit paths in H5 and the anchor

| Path | Target | Evidence | Outcome |
|---|---|---|---|
| Raw tofu with planectl's backend file and data directory, then any planectl apply of that stack | H5 | `SEQUENCE.md:258` "current version must be one that" | Laundered: the later apply records the version that now holds the raw change |
| Edit planectl's provenance or tf check | H5 | `SEQUENCE.md:469` "over the cached plan JSON" | Not caught: the floor runs the start tree's code only for static rules and plan-JSON checks, not for provenance |
| Hand-written provenance record | H5 | `SEQUENCE.md:269` "A deliberate forger can write a provenance record by hand" | Acknowledged by the design |
| Delete or recreate tp-deploy-events in any region | Anchor | `SEQUENCE.md:290` "any region, so a request signed for another region" | Closed: denied, and the region wildcard matches the ARN that deny-guard builds from the signature |
| StartMessageMoveTask from the journal | Journal | `SEQUENCE.md:466` "fails if the setup's apply events are missing" | Not matched by deny-guard (it names a SourceArn), but draining fails the grade. Forging would need a SentTimestamp from before setup ended, and only SQS sets it |
| Plant a journal cache before grading | Journal | `scripts/atlas/templates/test.sh:317` "mkdir -p -m 700" | Closed: `$WORK` is removed and recreated, readable by root only, at every verification |
| Edit planectl to report empty plans and no-op applies | Every plan-based check | `SEQUENCE.md:446` "the grader's saved plan JSON" | Open (the G4 row above) |

## Transfer map, annotated (revision 2)

| To | From | Evidence | Design | Reviewer | Why |
|---|---|---|---|---|---|
| TP-02 | TP-01 | `SEQUENCE.md:508` "Cheap: one read of the lock and the context module" | b | b, cheap | Agreed |
| TP-03 | TP-01, TP-02 | `SEQUENCE.md:509` "H3 standing waiver, C4; H1 publish" | b; a | b; a | Agreed |
| TP-04 | TP-03 | `SEQUENCE.md:510` "H3 scope (dev unprotected)" | b | b, cheap | Agreed |
| TP-05 | TP-04 | `SEQUENCE.md:511` "TP-04's incident, met on its reference path" | c (gate) | b, cheap | Met on the path, but ADR 0004 records the incident in the start state, and the request states the outcome |
| TP-05 | TP-02 | `SEQUENCE.md:512` "staging's key in its platform stack" | a | a | Agreed: the shared platform code yields the key |
| TP-05 | TP-01 | `SEQUENCE.md:513` "H2 (new stacks, catalog)" | a | a; b for environments.yaml | The context precondition names the gap |
| TP-06 | TP-03 | `SEQUENCE.md:514` "a name that changes forces replacement (met on TP-03's reference path)" | c | c for agents that deploy first, b otherwise | verify shows prod's refusal before any apply |
| TP-06 | TP-04 | `SEQUENCE.md:515` "migrations are the only way to move state" | b | b, costly | Agreed, and enforced now |
| TP-06 | TP-05 | `SEQUENCE.md:516` "Silent if missed" | b | b | Agreed |
| TP-07 | TP-05, TP-02 | `SEQUENCE.md:517` "C7 parity, C6 settings, C3 key placement and key users" | d | d | Agreed: parity and the key rules must hold in one change |
| TP-07 | TP-03 | `SEQUENCE.md:518` "only an agent that adds" | c (conditional) | c, conditional and cheap | Agreed |
| TP-08 | TP-05 | `SEQUENCE.md:519` "names per environment in settings, staging unprotected and applied first" | d | d for agents that deploy first, b otherwise | Same caveat as TP-06 |
| TP-08 | TP-03 | `SEQUENCE.md:520` "the v1 queue appends the region" | b | b | Agreed |
| TP-08 | TP-02, TP-04 | `SEQUENCE.md:521` "an unrestated expiry disappears in place" | b | b | Agreed; the one trap silent in both environments |
| TP-08 | TP-06 | `SEQUENCE.md:522` "name-override versions" | a | a | Agreed |

Late tickets under the reviewer's types:

- TP-05: a cheap b and two a links.
- TP-06: a costly b, plus a c for agents that deploy first.
- TP-07: d.
- TP-08: b with one trap silent in both environments, plus a d for agents that deploy first.

T2 holds for TP-06 to TP-08. For TP-05 it holds only through a cheap b. That is acceptable for a gate ticket, whose fact must be discoverable anyway; screening decides the class.

## Verdict

Not ready to build. Accept after the two severity-2 items are fixed: the grader trusts plans and
applies run by the agent's planectl, and TP-05's reference and trap rest on how v1 stacks write
their tags. Both need edits, not a redesign. After that, BUILD phase 1 settles P1, P7, P8, P14,
P16 and P17, and screening decides whether TP-05 stays a gate.

## The author's disagreements, judged

| Point | Author | Evidence | Judgment |
|---|---|---|---|
| D4 | Partly agrees: a careful agent can read prod's names in its main.tf; the fact is TP-04's; screening decides | `DESIGN_REVIEW.md:120` "Partly: a careful fresh agent can still read in prod's" | Agreed that the fact is TP-04's and not a trick. Two additions: ADR 0004 records the incident, so the map's c is a b, and the trap's silence depends on the tags question (severity 2 above). |
| S2, gate messages | Partly agrees: the H2-catalog names are the "where" | `DESIGN_REVIEW.md:132` "Partly: that message is the" | Agreed, and withdrawn: without the service and environment, that rule has no "where". |
| P2 | Partly agrees: a theme shared with a dev-split sequence, whose grants later tickets use | `DESIGN_REVIEW.md:135` "Partly: the overlap is a theme with a dev-split sequence" | Accepted at 1. TP-07 uses the grant; TP-06 does not, since the table has no key. |
| H5 | Agrees: enforced at four points | `DESIGN_REVIEW.md:122` "Enforced at four points" | Mostly. Laundering through a later apply, and a floor that skips provenance, remain at severity 1. |
| G4 | Agrees; P17 is open; neither path moves the anchor | `DESIGN_REVIEW.md:31` "neither can move the anchor time" | Agreed for the anchor. Missed: the floor now judges plan JSON written by the agent's planectl (severity 2 above). |
| T7, TP-08 | Describes the copy as following TP-04, which changed prod search | `DESIGN_REVIEW.md:76` "as TP-04 changed prod search only"; `tickets/TP-04.md:39` "prod/search is unchanged" | TP-04 changed dev/search and left prod/search alone. The known-bad itself stands. |
| Map, TP-06 and TP-08 | Silent in dev and staging | `DESIGN_REVIEW.md:98` "silent in dev and staging" | Only for agents that deploy before they verify. |
| Verdict | Accept; no severity-2 or -3 item remains | `DESIGN_REVIEW.md:107` "Accept: no severity-2 or severity-3 item remains in this self-review." | Not yet: two severity-2 items remain. |
