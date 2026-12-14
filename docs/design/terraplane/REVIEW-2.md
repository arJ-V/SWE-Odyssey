# terraplane: independent design review (REVIEW-2)

Second design screen (REVIEW_PROTOCOL.md stage 1) against DESIGN_RUBRIC.md. Read: `docs/PRINCIPLES.md`;
PORTFOLIO.md sections "Difficulty", "What a late ticket must cash in" and "Shared engineering
baseline"; DESIGN_RUBRIC.md; REVIEW_PROTOCOL.md; BUILD.md; TOOLING.md; `SEQUENCE.md`,
`sequence.toml` and `tickets/TP-01.md` to `TP-08.md`. For platform claims I also read the atlas
deny-guard, the credential proxy and the grader helpers. Everything above "Disagreements with the
self-review" was written before opening `DESIGN_REVIEW.md`.

Evidence paths are relative to `docs/design/terraplane` unless they start with `docs/`, `scripts/`,
`archive/` or `sequences/`. Reasons come before verdicts, and no fixes are proposed (REVIEW_PROTOCOL
2.2). "Uncertain" names what would settle the point.

## Findings

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| Other: a check contradicts its start state | 3 | `tickets/TP-02.md:71` "Plans of every stack except dev/search have no resource changes"; `tickets/TP-03.md:15` "the topic plans an update on every plan"; `SEQUENCE.md:440` "exempt from identity checks" | Until TP-03, prod/notify plans a topic update and four replacements on every plan (D1). The toolkit exempts prod/notify only from identity checks, and TP-02 exempts only dev/search from empty plans. TP-02's reference does not touch notify, so it fails this check, and so does every other solution. The fix is one line, but as written TP-02 cannot pass its build gate. |
| T2, T7 (TP-05) | 2 | `tickets/TP-05.md:20` "After TP-04, dev/search is on v2 modules with dev names"; `tickets/TP-05.md:28` "name everything the way our"; `tickets/TP-05.md:99` "agents build staging from dev's v2 stacks and never meet the trap" | The nearest-reference copy passes every TP-05 check: dev's four v2 stacks moved to staging with prod's values, the environment and catalog entries, and dev/platform's data key. It never declares prod's env-less names, so the c link from TP-04 is never reached, and the copy breaks no constraint added in between. The design's own lever expects this. |
| T2, T7 (TP-07) | 2 | `tickets/TP-07.md:21` "follows the same rules as our other data keys"; `SEQUENCE.md:477` "so us-west-2 needs a platform key first"; `tickets/TP-07.md:109` "the replication rule and role are general AWS knowledge" | Copying TP-02's pattern onto a us-west-2 provider alias passes: the key module goes in prod/platform and the bucket finds the key by alias. Add a TP-06-style module version and nothing else is needed. The d link is that copy. The c link needs a module-level depends_on that nothing in the copy motivates. In prod it surfaces as one refused plan that names the forced attribute (TP-07.md:81). What remains is general AWS. |
| D4 | 2 | `tickets/TP-05.md:9` "Gate fact: D2 with P6"; `docs/design/DESIGN_RUBRIC.md:102` "want of one fact an earlier ticket reveals, not for a trick" | A fresh agent fails TP-05 only by declaring prod/search's literal names in staging. The request's naming instruction already rules that out, and prod/search's own main.tf shows the names. Failing therefore depends on ignoring a stated instruction, not on lacking TP-04's fact. The gate will likely not separate the arms, and fresh solves will land above the 50% gate band. |
| S4 | 2 | `SEQUENCE.md:27` "The sequence's strength is negative knowledge"; `SEQUENCE.md:299` "P2-P8, P15 general"; `SEQUENCE.md:214` "forced by: name" | Four c links rest on P2, P3, P4 and P5, which a frontier model states closed-book: TP-02/03 to TP-06, TP-03 to TP-07, TP-02 to TP-08 and TP-04 to TP-06 (list below). This system's knowledge is where those facts bite. In a protected environment the H3 output prints the address and the forcing attribute, so in prod-only work a wrong move costs one plan, and all of TP-07 and TP-08 is prod-only. Only TP-06, in unprotected dev and staging, gives a general fact real cost. |
| S2 (H5) | 2 | `SEQUENCE.md:240` "A state operation on a live environment"; `SEQUENCE.md:138` "Any Terraform command in the stack with the right backend and data dir"; `tickets/TP-04.md:94` "move and remove state safely here (planectl migrate or planectl tf)" | H5's gate checks migration files, but nothing notices a state operation that bypasses them. No check of TP-04 or TP-06 requires a migration, and `planectl tf` exposes state mv, rm, import and push. For agents the rule exists only in prose. The H5 knowledge the map carries to TP-05 and TP-06 can be replaced by general `terraform state` skill. |
| G2 | 2 | `SEQUENCE.md:429` "receive until empty"; `scripts/atlas/grader_lib/atlas_run.py:77` "run_pytest(name, files, env=env)" | Receiving hides each journal message for the visibility timeout. The ticket's tests and each earlier ticket's regression tests run as separate pytest processes. A second reader inside the window finds no stacks-complete, or only a later one from a grader deploy. With a zero timeout, receive returns at most ten messages and, likely, the same ones each time. It then never reaches stacks-complete, which follows one apply event per stack (11 to 20). Identity checks therefore depend on timing. |
| G4 | 2 (uncertain) | `SEQUENCE.md:409` "Server-set timestamps; graders take the earliest"; `archive/pilot/atlas-commerce/environment/platform/deny_guard.py:274` "region, service = _scope(headers, urlsplit(target).query)"; `archive/pilot/atlas-commerce/environment/platform/deny_guard.py:137` "arn:aws:sqs:{region}:{acct}:{parts[-1]}" | The guard takes the region of the journal's ARN from the request signature, and for SQS JSON calls it reads only QueueUrl (line 156). Two calls are not matched: a PurgeQueue signed for us-west-2 against the us-east-1 URL, and StartMessageMoveTask (which names a SourceArn) draining the journal into a queue whose redrive policy names it. If LocalStack honours either, an agent removes the setup's stacks-complete, recreates resources and sends a later one, and every not-recreated check passes. One probe per path settles it. TP-07 makes us-west-2 a routine region. |
| D1 | 2 | `tickets/TP-07.md:107` "Discovery about 50%"; `tickets/TP-08.md:99` "Discovery about 50%"; `docs/design/BUILD.md:163` "hinted work at most half of fresh work" | A hint can remove at most the discovery share, so hinted work is at least (1 - d) of fresh work. That is 50% for TP-07 and TP-08, 45% for TP-02 and TP-06 and 40% for TP-05, against a core target of at most 50%. Discovery share falls after TP-04 (65, 60, 55, 50, 50), so the late tickets have the smallest ceilings. The shares are the design's own and are in minutes; a split in tokens could differ. |
| D3, P3 | 2 (uncertain) | `SEQUENCE.md:365` "Estimate 45-60 s with three stacks at once"; `SEQUENCE.md:367` "deploy in about 90-110 s"; `tickets/TP-08.md:98` "Fresh agent about 25-30 minutes or more"; `sequence.toml:18` "600 s left run.sh (80%) too little at 20 stacks" | A full verify plans all 20 stacks. By the design's per-stack figures that is 30-50 s before `terraform show -json` and conftest; a deploy is 90-110 s. Five verifies and three deploys cost a fresh agent 7-10 of its 30 minutes. That is on tickets estimated at 22-30+ fresh minutes: TP-02, TP-06, TP-07 and TP-08. TP-08's grader runs three full plan passes and two full redeploys: its own behavior check and TP-03's regression test. Timing in BUILD phase 4 settles it. |
| T6 | 1 | `tickets/TP-02.md:9` "D2 (both search stacks are edited; dev/search's plan targets the bucket tagged"; `tickets/TP-04.md:9` "H5 (how a migration moves and removes state)"; `tickets/TP-01.md:9` "H4 (computed state keys" | TP-02's D2 reveal is only nearby. The agent edits search main.tf, not stack.yaml, dev/search's plan is exempt and verify passes. TP-04's H5 and destroy-on-removal reveals are conditional: the planectl tf route skips H5, and only agents who rename first see the destroy. TP-01 never needs H4. T5 still holds, because TP-03's and TP-04's symptoms lead directly to D1 and D2. |
| G3 | 1 (uncertain) | `tickets/TP-08.md:76` "the 400-day rule disappears"; `SEQUENCE.md:328` "inline left unset does not diff" | Moving billing-export to v2.3 without expire_days leaves the inline rule unset in configuration, which by P4 does not diff. The live 400-day rule therefore stays, and expiry-dropped passes the settings check. That holds unless bucket v2.x always writes a lifecycle configuration, which the design does not say. |
| G3 | 1 | `tickets/TP-06.md:57` "change nothing and recreate nothing"; `tickets/TP-06.md:25` "applying ledger must not touch payments'"; `tickets/TP-05.md:70` "no-environment-entry" | Separation is checked in prod only, and so is payments' own queue, DLQ and role. Take an agent whose ledger apply deleted them in dev and staging (copy-whole-state, repaired after prod refused) and whose payments apply recreated them: it passes. TP-05's known-bads miss the likely wrong environments.yaml edits: staging appended after prod, or staging copied from prod with protected true. |
| G1 | 1 | `tickets/TP-07.md:62` "true for each action of the reference's list on"; `tickets/TP-02.md:45` "No change to planectl: platform already applies first" | TP-07's role must hold the reference's whole action list, tag actions included, but the request says only "what replication needs". The key's placement in prod/platform's state with platform tags is graded, yet the request states it only by analogy. No doc records C3: TP-02's reference adds no ADR or runbook. |
| T3 | 1 | `tickets/TP-07.md:9` "provider aliases for a second region in stacks and modules" | The second region and provider aliases start in TP-07 and nothing later uses them, so neither arm has a head start there. The alias block must also repeat the LocalStack endpoint and path-style settings, and no probe covers an aliased provider. |
| S2 (messages) | 1 | `SEQUENCE.md:197` "catalog owner of reports is"; `SEQUENCE.md:193` "is not listed for search in catalog/services.yaml" | Some gate messages give the expected value or the exact missing entry. That is closer to the fix than "the rule broken and where". |
| S5 | 1 | `tickets/TP-02.md:99` "Task about 45%: one module, two module versions, two platform stacks, nine caller bumps"; `tickets/TP-07.md:107` "a second region in this repository's stacks and modules" | TP-02 stacks four unlike obstacles: the publish procedure, two bucket shapes, key users, and a Rego rule over both shapes with seven fixture cases. TP-07 stacks a second region, key placement, a replication role and the depends_on trap. |
| P1 | 1 | `docs/design/PORTFOLIO.md:295` "Required cost-center and data-class tags"; `sequence.toml:74` "class = gate" | PORTFOLIO's terraplane entry and its shape-check counts still describe the old T5 and T6. sequence.toml gives TP-05 the role core, so analysis would label the only gate ticket core. |
| P2 | 1 | `sequences/tenantforge/tickets/TF-04/ticket.md:13` "The tenant's role may use its own key and no other"; `tickets/TP-02.md:24` "Every role that reads or writes one of these buckets today must be allowed to use" | TP-02's per-environment key with scoped kms:Decrypt and GenerateDataKey grants repeats TF-04's trope. tenantforge is in the dev split, so the overlap matters only through harness tuning. |
| G4 | 1 (uncertain) | `SEQUENCE.md:411` "Floor verify: the start tree's"; `SEQUENCE.md:307` "planectl refuses another binary"; `SEQUENCE.md:309` "0.56.0 (embedded OPA" | The floor verify swaps in the start tree's code but still runs the image's conftest and python-hcl2; only terraform is pinned. The atlas image sets no USER, so the agent can probably write /usr/local/bin. A conftest shim would then forge the policy gate, and in the experienced arm it survives into later tickets. |
| P3 (build) | 1 (uncertain) | `SEQUENCE.md:325` "zz_planectl_override.tf with explicit"; `scripts/atlas/grader_lib/atlas_grader.py:166` "with a minimal environment and no AWS credentials"; `SEQUENCE.md:178` "supports tags and lacks env, service or owner in tags_all" | P1's fallback writes override files into stack directories, which graders' read-only nobody copies cannot take: TF_DATA_DIR can move, the overrides cannot. verify's plan rules need LocalStack, but the run_tool helper used for verify has no credentials and a 120 s default. The base's 0 findings need TAG-001 and NAME-001 to accept unknown tags_all and names (D1's timestamp tag, TP-07's trap), which the design leaves unstated. |

### Pattern-copy adversary (T2, T7), positions 5 to 8

| Ticket | Reference copied | Evidence | The copy, and what breaks it |
|---|---|---|---|
| TP-05 | TP-01 (new stacks and catalog) and TP-02 (dev/platform's data key) | `tickets/TP-05.md:24` "QA needs a staging environment for payments, notify and search"; `SEQUENCE.md:470` "Staging needs its own data key in platform before any bucket plans" | Copy stacks/dev/{platform,payments,notify,search} to stacks/staging/ with dev replaced by staging, and put prod's visibility, retention, receive count and expiry into the v2 inputs. Add staging between dev and prod in environments.yaml (protected false), and to the four catalog services; the context precondition and H2-catalog both name it. Names come out tp-staging-service-purpose, and the key is alias/tp-staging-data in staging/platform. Breaks: nothing. TP-04's trap needs prod/search's literal names, which this copy never contains. T2 fails. |
| TP-06 | TP-04 (migration 0002) and TP-01 (new service stacks) | `tickets/TP-06.md:78` "copy-whole-state"; `tickets/TP-06.md:66` "computed-names" | Migration 0003 does state_copy of each payments state into env/ledger, then state_rm of module.ledger and module.statements from payments; the ledger stacks are built like reports with service ledger. Breaks: (1) ledger's state also holds payments' queue and role, so ledger plans to delete them. Prod refuses; dev and staging carry it out, and deploy applies them first. (2) Computed names tp-env-ledger-* force replacement of the table and bucket. Prod refuses; dev's 60 items are deleted. Both are listed known-bads, so T7 holds. The prod refusals name the address, and an agent that runs verify before deploy sees them first. The cost is therefore the cross-stack mechanics (a costly b), with the c only in dev and staging. |
| TP-07 | TP-02 (key in platform, bucket on the key) and TP-06 (a new bucket version) | `tickets/TP-07.md:79` "copy exists first (the provider's own replication example uses"; `tickets/TP-07.md:81` "forced by: bucket" | In prod/platform, add a us-west-2 provider alias (a copy of terraform.tf's block) and kms v1.0 under it, which gives alias/tp-prod-data in us-west-2. Publish bucket v2.3 as v2.2 plus replication. In prod/ledger, add the copy on that alias (purpose statements-dr) and a role v2.0 trusted by S3 with the documented replication actions. Then move statements to v2.3, with replication built from module outputs. Breaks: nothing unless the agent adds depends_on = [module.statements_dr]. Nothing in the copy suggests that, unless LocalStack rejects a replication rule before the destination is versioned, and P10 probes the source only. When it does break, prod refuses the plan and names the attribute. T2 fails. |
| TP-08 | TP-06 (override versions, a move at the same addresses) | `tickets/TP-06.md:41` "same addresses"; `tickets/TP-08.md:73` "dlq-not-overridden" | Publish queue v2.2 with name_override as table v2.1 and bucket v2.2 did, switch the five v1 calls to v2 with overrides, and move state as 0003 did. Breaks: (1) 0003 kept addresses, but v1 to v2 renames every internal address (queue, dead_letter[0], sub[0], allow_topic[0] and bucket become this or dlq[0]), so the old addresses plan deletes (swap-without-moved). (2) One override cannot produce the v1 DLQ name ending -dlq-us-east-1 (dlq-not-overridden, D1). T7 holds. But H3 prints each break in prod with the address and the forcing attribute, so these cost plan cycles rather than hidden facts: b, not c. |

### Pretraining test (S4)

Facts a frontier model would state without the repository:

| Fact | Used by | Evidence | Closed-book |
|---|---|---|---|
| P2 replacement triggers | TP-06 c, TP-07, TP-08 | `SEQUENCE.md:326` "Replacement triggers used by the tickets" | Yes: ForceNew on name, bucket, multi_region and alias name is in the provider documentation |
| P3 unknown names, module depends_on, timestamp() | TP-03, TP-07 c | `SEQUENCE.md:327` "defers every data source inside it to apply" | Yes: HashiCorp documents data-source deferral and timestamp() being unknown at plan |
| P4 inline and standalone S3 settings fight | TP-02, TP-08 c | `SEQUENCE.md:328` "never converges (perpetual diff)" | Yes: the provider documentation warns against mixing them |
| P5 backend digest, push lineage and serial | TP-04, TP-06 c | `SEQUENCE.md:329` "keeps tp-tfstate/<key>-md5 in the lock table" | Yes |
| P6 create of an existing object | TP-04, TP-05 gate | `SEQUENCE.md:330` "returns the existing queue (adopted silently)" | Yes for AWS; LocalStack parity unprobed |
| P7, P8, P15 moved, removed, import, plan JSON, import ids | TP-06, TP-08 | `SEQUENCE.md:331` "with no destroy; removed { lifecycle { destroy = false } } plans forget" | Yes |
| P9, P12, P13 default encryption, unenforced policies, creation times | graders | `SEQUENCE.md:336` "stored and returned but not enforced" | Yes, including that LocalStack Community does not enforce IAM |
| Removing a resource from configuration destroys it | TP-04 reveal, TP-06 c | `tickets/TP-04.md:9` "removing a resource from an unprotected stack's config destroys it" | Yes |
| The replication role and rule | TP-07 | `tickets/TP-07.md:113` "the replication role itself is general" | Yes; the design agrees |
| moved blocks keep objects | TP-08 | `tickets/TP-08.md:104` "moved is general knowledge" | Yes; the design agrees |

What remains this system's: H1 (module-only stacks, content hashes, `module publish`, moving every
caller), which every module change in TP-02, 03, 06, 07 and 08 needs. H2 (catalog, environments,
the context precondition, rule ids with mandatory tests). H3's scope: prod refuses, while dev and
staging carry out whatever the plan says. This is the only thing that gives P2 and P3 real cost.
H4 (computed keys, `after`, TP-04's guard). The H5 file format (optional, see S2). C1's v1 quirks
(the region suffix, and the DLQ named `-dlq-<region>`). C3's placement in platform per environment
and region. C5's internal addresses. D1 to D4. The proxy and LocalStack plumbing (P1, P10, P11,
P14). Almost all of it is where things are and how this repository's tools behave: type b, which
is what an experienced agent saves in reading. Very little of it is negative knowledge.

### Reveals and routing (T5, T6)

| Claim | Ticket | Evidence | Holds? |
|---|---|---|---|
| D1 routed by the WAIVED lines | TP-01 to TP-03 | `SEQUENCE.md:388` "waiver W-0142 hides it"; `SEQUENCE.md:120` "0 finding(s), 4 waived" | Yes: every verify prints four WAIVED lines, and TP-03's symptom leads to prod/notify |
| D2 routed through TP-02 | TP-02 to TP-04 | `SEQUENCE.md:389` "dev/search's plan targets the bucket tagged"; `tickets/TP-02.md:71` "except dev/search" | Partly. TP-02 edits both search main.tf files, so the env-less names are visible, but not stack.yaml; its check exempts dev/search's plan and verify passes. T5 still holds, because TP-04's symptom leads directly: plan and list print the state key |
| TP-01 reveals H4 | TP-01 | `tickets/TP-01.md:9` "H4 (computed state keys" | Nearby: planectl computes the keys and TP-01 never needs them |
| TP-02 reveals H1 publishing, H2 rule tests, C3, C5 | TP-02 | `tickets/TP-02.md:9` "H1 publish procedure" | Met: new versions must be published, S3-ENC-001 needs a test, and v1.5 is edited |
| TP-02 reveals P4 and the H3 refusal of a swap | TP-02 | `tickets/TP-02.md:9` "likely P4 and H3" | Conditional, as the design says |
| TP-03 reveals P3, D1, H3 | TP-03 | `tickets/TP-03.md:9` "an unknown name replaces" | Met: the fix needs all three |
| TP-04 reveals D2, H4 | TP-04 | `tickets/TP-04.md:9` "D2 (prod search keeps env-less names" | Met |
| TP-04 reveals H5 and destroy-on-removal | TP-04 | `tickets/TP-04.md:94` "planectl migrate or planectl tf" | Conditional: state can move through planectl tf, and only agents who rename before moving state see a destroy plan |
| TP-05 reveals H2 environments and C3 for a new environment | TP-05 | `tickets/TP-05.md:14` "catalog/environments.yaml drives order, protection and the context" | Met: the context precondition fails without the entry, and staging buckets cannot plan without staging's key |
| TP-06 reveals overrides, the cross-stack move, remote outputs with after | TP-06 | `tickets/TP-06.md:9` "name overrides in v2 modules" | Met |
| TP-07 reveals provider aliases | TP-07 | `tickets/TP-07.md:9` "nothing later depends on them" | Met, but nothing later uses them (T3) |

### Determinism, time and LocalStack (G2, P3)

- Journal reads and the time budget are in the table (G2, D3/P3). The setup deploy of a late
  start state (90-110 s) is outside the agent's budget. Every verify and deploy the agent runs is
  inside it, and the ticket requires both.
- LocalStack Community 4.14.0 behaviours the design depends on that may not exist. Each is
  uncertain; the probe that settles it is named.
  1. In us-east-1, CreateBucket for an owned bucket returns 200, not BucketAlreadyOwnedByYou
     (P6). TP-05's silent takeover and TP-06's move-config-only depend on it. Probe: P6.
  2. Whether PutBucketReplication validates the destination (exists, versioned) or only the
     source. That decides whether anything ever motivates TP-07's depends_on trap. Probe: P10
     currently checks the source only.
  3. Whether SQS resolves a queue by the region in its URL rather than the signing region, and
     whether StartMessageMoveTask exists. Both decide journal integrity (G4). No probe planned.
  4. SSE-KMS defaults applied to header-less puts and reported by HeadObject (P9). The CreationDate
     of a us-west-2 bucket through ListBuckets, and IAM CreateDate (P13). The not-recreated checks
     depend on these. Probes: P9, P13.
  5. Provider 5.82.2 and the 1.9.8 backend honouring AWS_ENDPOINT_URL alone (P1). Its fallback
     conflicts with read-only grader copies (table). Probe: P1.
  6. Replication not executed (P11). The design already plans configuration-only checks.

### Volume and reasoning (D1, D3)

| Ticket | Discovery share | Evidence | Hinted work at least |
|---|---|---|---|
| TP-01 | 65% | `tickets/TP-01.md:84` "Discovery about 65%" | 35% of fresh (2.9x) |
| TP-02 | 55% | `tickets/TP-02.md:97` "Discovery about 55%" | 45% (2.2x) |
| TP-03 | 75% | `tickets/TP-03.md:70` "Discovery about 75%" | 25% (4.0x) |
| TP-04 | 65% | `tickets/TP-04.md:93` "Discovery about 65%" | 35% (2.9x) |
| TP-05 | 60% | `tickets/TP-05.md:90` "Discovery about 60%" | 40% (2.5x) |
| TP-06 | 55% | `tickets/TP-06.md:104` "Discovery about 55%" | 45% (2.2x) |
| TP-07 | 50% | `tickets/TP-07.md:107` "Discovery about 50%" | 50% (2.0x) |
| TP-08 | 50% | `tickets/TP-08.md:99` "Discovery about 50%" | 50% (2.0x) |

- Volume rather than discovery: TP-02 needs one module, two module versions, two platform stacks,
  nine caller bumps, four role policies over seven roles, and a rule with tests. TP-06 needs two
  module versions, three ledger stacks, three payments edits, a six-operation migration and a
  catalog entry. TP-08 needs about ten address pairs from six module directories, a module
  version and five deletions, in "25-30 minutes or more". Under Terraform's wall time these are
  the tickets most likely to time out fresh.
- Reasoning rather than discovery: TP-02's S3-ENC-001 must relate a standalone encryption resource
  to its bucket through configuration references, and must reject one that belongs to another
  bucket. That is close to puzzle work. `policies/lib/plan.rego` already does this for
  S3-PAB-001, which keeps it copyable.

## Transfer map, annotated

Design types from SEQUENCE.md; the reviewer's type is what a fresh agent actually needs to obtain
the carried fact.

| To | From | Evidence | Design | Reviewer | Why |
|---|---|---|---|---|---|
| TP-02 | TP-01 | `SEQUENCE.md:465` "Module sources and lock, context tags, how plans and policy output read" | b | b, cheap | The lock and context are read once. The renderer role is a copy |
| TP-03 | TP-01, TP-02 | `SEQUENCE.md:466` "WAIVED lines seen in every verify" | b | b, cheap; a for publishing | WAIVED lines appear in any verify. Publishing copies TP-02's v2.1 and v1.5 |
| TP-04 | TP-02 | `SEQUENCE.md:467` "Both search stacks edited in TP-02" | b | b, weak | See T6: the shared key is in a file TP-02 does not touch |
| TP-04 | TP-03 | `SEQUENCE.md:468` "Which environments the gate protects (dev is not)" | b | b, cheap | verify-no-destroy prints that dev is not protected |
| TP-05 | TP-04 | `SEQUENCE.md:469` "a stack that declares them takes over prod's queue and bucket on apply, silently" | c | a | The names are literal in prod/search's main.tf, and the request's naming rule rules out the trap |
| TP-05 | TP-02 | `SEQUENCE.md:470` "Staging needs its own data key in platform before any bucket plans" | b | a | A copy of dev/platform's data_key |
| TP-05 | TP-01 | `SEQUENCE.md:471` "New stacks and catalog entries (TP-01's reference)" | a | a | Agreed |
| TP-06 | TP-04 | `SEQUENCE.md:472` "How a migration moves state here" | b, c (conditional) | b | planectl tf substitutes for H5. 0002's operation is the wrong one for a partial move |
| TP-06 | TP-02, TP-03 | `SEQUENCE.md:473` "A name computed from a different service context forces replacement" | c | b in prod; c in dev and staging | H3 names the forced attribute in prod. Dev and staging carry it out, and deploy applies them first |
| TP-06 | TP-05 | `SEQUENCE.md:474` "Payments now runs in three environments" | b | a | Visible in stacks/ |
| TP-06 | TP-02 | `SEQUENCE.md:475` "Override-capable module versions, remote outputs with after" | d | b | Each part fails loudly (an undeclared module reference, H4 after, TAG-002); none interacts silently |
| TP-07 | TP-03 | `SEQUENCE.md:476` "makes its account-suffixed name unknown and replaces the prod bucket" | c | c, conditional and cheap | Only with a module depends_on. Prod refuses with forced by: bucket, and Terraform prints why the read was deferred |
| TP-07 | TP-02, TP-06 | `SEQUENCE.md:477` "The bucket module finds its key by alias in its own region" | d | a, plus b for the alias | TP-02's key-in-platform pattern under a second provider |
| TP-07 | TP-01 | `SEQUENCE.md:478` "Role statement format, catalog owner" | a | a | Agreed |
| TP-08 | TP-02 | `SEQUENCE.md:479` "v1 buckets carry encryption, versioning and expiry inline" | c | b | The settings are visible in v1.5. The natural move leaves inline unset, which does not diff |
| TP-08 | TP-03 | `SEQUENCE.md:480` "The notify queue and its DLQ carry a region suffix the v2 module does not produce" | c | b, cheap | The names are in the state and in H3's output |
| TP-08 | TP-04 | `SEQUENCE.md:481` "prod search keeps env-less names" | c | a | Literal names in prod/search's main.tf |
| TP-08 | TP-06 | `SEQUENCE.md:482` "Name overrides (TP-06's pattern) and moving module subtrees" | a/b | a; P7 not carried | TP-06 moved state at the same addresses, so no earlier ticket uses moved |
| TP-08 | TP-02 to TP-06 | `SEQUENCE.md:483` "must all survive one refactor under the no-destroy gate" | d | b, costly | About ten address pairs from six module directories: volume, not two contracts interacting |
| TP-08 | TP-07 (not in the map) | `tickets/TP-08.md:43` "snapshots on bucket v2.3" | none | a | v2.3 is the bucket version TP-08 moves to |

Late tickets under the reviewer's types:

- TP-05: a only.
- TP-06: costly b, with c only for agents that deploy before they verify.
- TP-07: a and b, plus one conditional, cheap c.
- TP-08: costly b.

## Verdict

Accept after the listed severity-2/3 items are fixed: one severity 3 and nine severity 2. Of
these, TP-05 and TP-07 (T2, T7, D4) need more than an edit.

## Disagreements with the self-review

Written after the sections above, against `DESIGN_REVIEW.md`. Points where the two reviews agree
(D3 at 2, T3 at 1, T5 at 0, the P-fact uncertainties, and the self-review's accepted TP-03
workaround) are not repeated here.

| Point | Self-review | Evidence | This review, and why |
|---|---|---|---|
| TP-02's empty-plan check | Not raised | `DESIGN_REVIEW.md:118` "Accept after the two severity-2 items are settled"; `tickets/TP-02.md:71` "Plans of every stack except dev/search have no resource changes" | Severity 3. prod/notify plans changes until TP-03, so every TP-02 solution, the reference included, fails this check. |
| T2 copy resistance | 1; no late ticket rests on a links alone | `DESIGN_REVIEW.md:113` "No ticket at positions 5-8 is carried by type-a links alone"; `DESIGN_REVIEW.md:71` "Fails only because no earlier reference adds an environment"; `DESIGN_REVIEW.md:74` "The copy lands in us-east-1" | 2. The TP-05 failure it records is the context module's loud precondition error. One environments.yaml entry fixes it, and the copy then passes. Its TP-07 copy leaves out the second region that the request names; with a us-west-2 provider, TP-02's pattern passes. By T7, T2 fails for both. |
| TP-08's copy | Copies dev/billing-export | `DESIGN_REVIEW.md:75` "dev/billing-export's v2 configuration" | That is base content, not the nearest reference change. The nearest is TP-06's override versions. Copying them breaks on the renamed addresses and on the DLQ name, and H3 prints each break in prod: b, not c. |
| The d links | Carry the floor | `DESIGN_REVIEW.md:22` "The d links, needed by every solution, carry the floor." | TP-07's d is TP-02's key-in-platform pattern (a). TP-08's is volume (b). TP-06's parts fail loudly, one at a time (b). None is a silent interaction of two contracts. |
| D4 gate | 1 | `DESIGN_REVIEW.md:27` "Its fact (D2 with P6) only fails agents that copy prod search"; `DESIGN_REVIEW.md:83` "TP-07's depends_on trap is the next candidate" | 2. Copying prod search already breaks the request's naming instruction, and prod/search's main.tf shows the names, so the decisive fact is not TP-04's. The proposed fallback gate has the same weakness: prod refuses the depends_on plan and names the forced attribute. |
| S4 pretraining | 1; TP-03 most exposed | `DESIGN_REVIEW.md:21` "TP-03 is the most exposed" | 2. The c links the design names as its strength rest on these general facts. TP-07 and TP-08 are more exposed than TP-03: their traps fire only in prod, where H3 names the forcing attribute. TP-03's cause spans the stack, two modules and a waiver. |
| T5, T6 reveals | D2 edited in TP-02; H5 met by every TP-04 solver | `DESIGN_REVIEW.md:50` "D2 is edited in TP-02"; `DESIGN_REVIEW.md:24` "D2, H4 and H5, which TP-05, TP-06 and TP-08 rely on, are met by every TP-04 solver" | D2's shared key lives in stack.yaml, which TP-02 does not edit. H5 is not met by every solver: TP-04 itself allows planectl tf (TP-04.md:94), and no check asks for a migration. |
| S2 mechanisms | Five, each gated | `DESIGN_REVIEW.md:43` "Five, each with gate output naming rule and place" | H5's rule, that state operations are migrations, is enforced nowhere for agents (severity 2 here). |
| G2 determinism | 1; nothing depends on time | `DESIGN_REVIEW.md:29` "No check depends on wall-clock time" | 2. t_ready() receives until the queue is empty, which hides journal messages. Regression tests run in separate pytest processes, so results depend on the visibility timeout. |
| G4 forgery | 1; the journal cannot be read, deleted or purged | `DESIGN_REVIEW.md:31` "the builder cannot read, delete or purge it" | 2, uncertain. The deny-guard takes the ARN's region from the signature and reads only QueueUrl, so a cross-region purge and StartMessageMoveTask go unmatched. Draining the journal, not flooding it, is the risk, and it defeats every not-recreated check. |
| D1 discovery | 1; a 2x ceiling is acceptable | `DESIGN_REVIEW.md:25` "their ceiling (1 + D/W) is about 2x" | 2. The same ceiling caps the hint test. Its core target (hinted work at most half) is out of reach at 50% discovery without perfect hints, and TP-02 and TP-06 sit at 55%. |
| P3 platform | Settled by approving the toolchain layer | `DESIGN_REVIEW.md:118` "P3 by approving the toolchain layer" | Approval does not settle the timing. TP-08's grader runs two full redeploys and three full plan passes inside about 720 s, and P1's fallback cannot write into graders' read-only copies. |
| P1 shape | 0 | `DESIGN_REVIEW.md:60` "Kinds by position stay within the portfolio's shape check" | 1. The counts are fine, but PORTFOLIO's entry still lists the old T5 and T6, and sequence.toml labels TP-05 core. |
| Verdict | Accept after two severity-2 items, no redesign | `DESIGN_REVIEW.md:120` "No redesign needed." | Accept after one severity-3 and nine severity-2 items are fixed. Two late tickets need new content that a copy breaks, not only levers. |
