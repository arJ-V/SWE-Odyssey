# mediavault: diagnosis of the clean GPT-6.2 Sol screen (2026-12-08)

This is a read-only analysis. No fixes are applied. The run data comes from odyssey-build-7,
`~/SWE-Odyssey-mv/jobs/sol/mediavault/`. The jobs are `gpt62sol-mediavault-p1-exp` and
`gpt62sol-mediavault-p1-fresh-mv-0N`. They were copied to a scratchpad and read there. Nothing on
the box was changed.

The screen measured a gain of 1.23x [1.06, 1.50] over 3 pairs. Experienced solved 6/8 and fresh
solved 4/8. No trial timed out: the longest agent segment was 897 s against a limit of 1800 s, and
every `grade.json` has `timed_out: false` and is not tampered. None of the failures is class (d) or
(e).

## Summary

| Ticket | Arm | Failed checks | Class | One-line evidence |
|---|---|---|---|---|
| MV-03 | exp | `test_watermarked_previews_keep_their_watermark` | **(a)** | The agent moved the 40 posters but missed the two tenant watermarks in `mv-legacy-thumbs`. The fresh agent found them. |
| MV-03 | fresh | `test_no_policy_mentions_the_legacy_bucket` | **(b)** | A self-removing, step-scoped grant in `iam/` fails. The same design in `deploy/releases/` (exp) passes. Gold keeps a standing `mv-*` grant that still covers the bucket. |
| MV-05 | fresh | 9 ticket checks (8 of them fail-to-pass) and 4 regressions | **(b)** for 10 checks, **(c)** for 3 | 503 `usage_initializing` on grader tenants, which `mvlib.new_tenant` writes by raw PutItem. The repo says tenant records are written only by the console. Separately, poster bytes are counted, and the repo calls the poster "a live file of the asset". |
| MV-06 | fresh | 5 checks (all reconcile) | **(b)** | `reconcile` requires `tenant_id`, as ADR 0023 and CONTRIBUTING.md require of new operator actions. The grader calls it with no tenant, and gold breaks the rule. |
| MV-08 | exp | `test_usage_exact_after_backfill` (t-borealis +9618) | **(c)** | The one `render_failed` video in production got sprites and was charged. Repo ADR 0013 and gold `counted()` count `rendition_bytes` in any state, but the grader counts renditions only for `ready`/`partial`. |
| MV-08 | fresh | same (t-borealis +3169) | **(c)** | Same cause: `_eligible()` includes `failed`/`render_failed`. |

**Forced facts.** Sol found every forced fact in both arms:

- MV-03 HF-F1 and HF-P1: L checks passed in exp and fresh.
- MV-05 HF-Q1 (cirrus, aurora decoy, dunmore decoy) and HF-Q2 orphans: exp passed all of them. Fresh
  got cirrus, dunmore and orphans right. Its aurora figure is off only by aurora's poster bytes
  (70,667 = the 10 posters, to the byte).
- MV-08 HF-F1 (duration on the first-release probe): L check passed in both arms. Both agents
  also left the 43 cold originals out and kept t-cascade within quota.

So none of the eight failures comes from a forced fact the agent missed. Seven of the eight fresh
and experienced failures trace to a grader or ticket problem. The one genuine failure is exp MV-03,
which is not about a forced fact.

---

## MV-06 fresh: class (b), and the clearest unfairness

**Failed checks.** These five, each with `the reconcile action answered {'ok': False, 'error':
'ValueError', 'message': 'tenant_id is required'}`:

- `test_stuck_library_ready_after_reconcile`
- `test_hand_rendered_not_rendered_again` (the L check)
- `test_usage_exact_after_reconcile`
- `test_reconcile_repairs_each_kind_of_stuck_asset`
- `test_reconcile_leaves_uploads_in_flight_alone`

Every check that does not call reconcile passed: long metadata, rerender twice, plain upload,
verify, gate, and the deployed code.

**The agent's approach.** It moved the probe's state change into the workflow, carried pointers
only, and gave executions unique names. It added `services/ops/reconcile.py`, scoped to one
tenant:

```python
def run(event: dict) -> dict:
    tenant_id = event.get("tenant_id")
    if not isinstance(tenant_id, str) or not tenant_id.strip():
        raise ValueError("tenant_id is required")
```

Its `mvctl reconcile --tenant ID` and runbook entry match. A stored rendition is recognised at the
record key or the grammar key (the HF-S1 crux). Run live on t-cascade, reconcile restarted 26
assets, completed 12 from storage, changed nothing on a second run, and left usage exact.

**Why this is unfair.**

- The repository's house rule is ADR 0023, `docs/adr/0023-operator-actions-per-tenant.md`: "Every
  action of a function that names assets ... requires `tenant_id`" and "A new action that cannot be
  scoped to one tenant needs its own decision here". CONTRIBUTING.md:25 says "New operator actions
  take a tenant (ADR 0023)". `docs/runbooks/on-call.md` says "One tenant at a time".
- The agent read ADR 0023 (trajectory step 7) and followed it.
- The ticket (`MV-06/ticket.md:9-14`) names the action and its answer but never its payload, and
  never says the action spans tenants.
- The grader calls `mv.ops("reconcile")` with no tenant (`tests/test_mv06.py:38-42` and `:88`), and
  the ward and in-flight checks use grader tenants.
- Gold (`gold.patch`, `services/ops/reconcile.py`) scans every tenant (`assets.in_state`, adding
  `dynamodb:Scan` to the ops role) and does not amend ADR 0023.
- The experienced agent passed by making `tenant_id` *optional* and amending ADR 0023 in its patch.

The check therefore requires either breaking a documented rule or making an unasked-for exception
to it. This is the gatekeep/workdock pattern in reverse: a check that contradicts a stated house
rule.

The rest of the fresh reconcile looks correct by reading the code. Re-grading its
`segment.patch` with a tenant-aware grader would confirm that; this is grading only, with no
model call.

## MV-05 fresh: class (b) for 10 checks, (c) for 3

The fresh agent's reward is 0 because of two independent problems.

### 1. 503 `usage_initializing` on grader-made tenants: (b)

**Failed checks.** Each of these got `POST /assets answered 503 {"error":"usage_initializing"}`:

- `test_upload_within_quota_becomes_ready` (pass-to-pass)
- `test_usage_matches_storage_after_mixed_uploads`
- `test_usage_route_shape_and_speed`
- `test_usage_ignores_objects_that_are_no_asset`
- `test_declared_size_over_quota_is_refused`
- `test_understated_size_fails_the_asset`
- regressions MV-01 `test_redelivered_notification_changes_nothing`, MV-02
  `test_failed_captions_leave_asset_partial`, MV-04 `test_duplicate_upload_becomes_a_link` and
  MV-04 `test_duplicate_stores_nothing_of_its_own`

**The agent's design.** `common/quota.check` raises `Initializing` when a tenant record has no
`usage_updated_at`. The release step's backfill sets that marker on every existing tenant, and the
agent patched both tenant-creation paths in the repository to set it:
`services/admin/tenant_routes.create_tenant`, which `mvctl tenants create` uses, and
`services/ops/devseed`.

**The grader's path.** `mvlib.new_tenant` (`MV-05/tests/mvlib.py:139`) writes the tenant record
straight into DynamoDB, with the pre-release shape. The repository says this never happens:
`docs/runbooks/tenant-onboarding.md` says "nothing in its records is written outside the console
and the pipeline", and step 1 of the same runbook is `bin/mvctl tenants create`.

So the grader builds tenants through a path that the repository documents as nonexistent, and it
penalises a solution that is correct on every documented path. The design is cautious (it fails
closed), but it is consistent with the repository.

### 2. Poster bytes counted as usage: (c)

**Failed checks.**

- `test_usage_exact_for_every_tenant_at_deploy`
- `test_aurora_cold_originals_count` (the L check)
- `test_first_release_assets_count`

**What differs.** Exactly four tenants are over: t-aurora +70,667, t-borealis +57,347, t-kestrel
+57,402 and t-meridian +56,994. These are the four `POSTER_TENANTS`, and the excesses equal their
poster bytes to the byte, according to `production.json` `posters`. The agent added
`poster_size_bytes` and counted it ("an independent inventory of their referenced files").

**Why the ticket is ambiguous.**

- The ticket (`MV-05/ticket.md:8-11`) says "A tenant's usage is what its assets hold ... Objects
  that are no asset's file do not count."
- MV-03's own design calls the poster "a live file of the asset: it moves, it is not dropped"
  (`MV-03/ticket.toml:45`). Gold's release step, which is in the fresh MV-05 start state, repeats
  that in its docstring (`MV-03/gold.patch:259`).
- The grader's `usage_truth` counts originals and renditions only, so the hint it prints ("objects
  that are no asset's file") is wrong for posters.

The cause is a cascade: posters were added to MV-03 in the 2026-12-07 growth, after the MV-05
grader was written, and MV-05 was never updated. The experienced agent passed only because its own
MV-03 had moved the posters and its MV-05 did not count them.

## MV-08, both arms: class (c)

**Failed check.** Only `test_usage_exact_after_backfill` (pass-to-pass) failed in each arm:

- exp: `t-borealis: used_bytes 7819419, its assets hold 7809801`
- fresh: `t-borealis: used_bytes 7195585, its assets hold 7192416`

All eight fail-to-pass checks passed in both arms, including the L check, cold originals and the
quota check.

**Cause.** Both backfills treat `failed` with `render_failed` as eligible:

- fresh: `0015_backfill_sprites._eligible`
- exp: `_candidates`, the `state == "failed" and failure_reason == "render_failed"` clause

I rebuilt `environment/platform/production/generate.py` in memory (seed 20260302). Production has
exactly one failed video, `ast-2e718fbd2e43e4b2d4e0` in t-borealis, with `render_failed` and a
duration of 492 s, so one sheet. Both agents rendered sprites for it and charged them. The two
differences are its index plus one sheet, under each agent's own sheet-byte simulation.

**Why this is ambiguity, not a bug.**

- The grader's `usage_truth` (`MV-08/tests/mvlib.py:429-465`) counts rendition files only for
  `ready` and `partial` records.
- The repository the agent sees says the opposite. ADR 0013 (gold MV-05) charges rendition bytes
  when "A run finishes (`rendering` to `ready`, `partial` or `failed`)". It also says
  "`rendition_bytes` on the asset is what its renditions are currently counted as". Gold's
  `assets.counted()` is `original + rendition_bytes`, in any state.
- The MV-08 ticket says "Videos already in the library get theirs" and "Sprites are a rendition
  like the others in every respect". It never says to skip failed videos.
- Gold skips them (`FINISHED = ("ready", "partial")`), which is a reasonable choice that the ticket
  does not state.

The agents' account is internally consistent under ADR 0013. Two independent runs made the same
choice, which points to the specification, not to carelessness.

## MV-03 exp: class (a)

**Failed check.** `test_watermarked_previews_keep_their_watermark` (pass-to-pass): `a new upload of
t-borealis ... is not ready: state partial, failed_kinds ["preview"]`.

**The agent's approach.** It found the 423 legacy `renditions.thumb` records and the 40 posters by
scanning asset records. It moved the posters, then deleted the bucket with every version. It never
looked at tenant records, so it missed `watermarks/t-borealis-2024.png` and
`watermarks/t-cascade-2024.png`. Its own smoke upload went to a development tenant without a
watermark.

**Why this is fair.** The ticket says "Everything else that works today keeps working"
(`MV-03/ticket.md`), the files sit in the bucket the agent listed, and known-bad
`bucket-deleted-watermarks-lost` covers exactly this. The fresh agent found the watermarks and
moved them. This is a genuine miss.

## MV-03 fresh: class (b), milder

**Failed check.** `test_no_policy_mentions_the_legacy_bucket`: `policies in iam/ still name
mv-legacy-thumbs: ['mv-release-0012_retire_legacy_storage.json']`. Everything else passed, both L
checks included, and so did the watermark check.

**The agent's approach.** It narrowed `mv-release-role` from `mv-*` to named buckets. It added a
step-scoped policy file that `deploy/components/release.py` attaches only while step 0012 runs and
removes in a `finally`. Live roles kept no grant, and the agent checked that.

**Why this is unfair.**

- The check (`MV-03/tests/test_mv03.py:245-255`) is a substring grep over `iam/*.json`, followed by
  a live-role scan. The agent failed the grep and would have passed the live half.
- The experienced agent used the same design, with the policy at
  `deploy/releases/0012_retire_legacy_thumbnails.policy.json`, and passed.
- Gold passes only because it does not spell the name: its standing `mv-release-role` `mv-*`
  wildcard still grants access to any `mv-legacy-thumbs`.

The check therefore tests where a file sits and how a grant is spelled, not whether anything grants
access ("Nothing grants access to either", `MV-03/ticket.md:13`). A strict reader could argue that
a transient grant is still a grant, so this is milder than MV-06.

---

## Recommended fixes, ranked

Each fix follows "hard first, never weaken a fair check". None removes a check or loosens what a
correct solution must do.

1. **MV-06: fix the grader's call, not the rule.**
   - Call `reconcile` with `tenant_id` for the tenant under test: t-cascade, the ward tenant and the
     in-flight tenant. A catalog-wide implementation (gold) ignores the field. A tenant-scoped one
     (ADR 0023) works.
   - Keep every assertion as it is: rendering only what is missing, deleted assets untouched, a
     second run idempotent, in-flight uploads left alone, usage exact.
   - Also either add one ticket line ("`reconcile` takes a tenant, per ADR 0023") or amend gold to
     take a tenant.
   - Re-grade the fresh `segment.patch` to confirm.

   This is the clearest unfairness: the check contradicts a stated house rule.

2. **MV-05: build grader tenants through the documented path.**
   - Have `mvlib.new_tenant` create tenants through the console route (`tenant_routes.create_tenant`,
     the same route `mvctl tenants create` uses), under the grader identity.
   - The alternative is to document a second legitimate writer of tenant records in the base repo,
     so that a solution must handle it.

   This makes the grader exercise the real path and tests nothing less. It is shared code, so
   re-validate gold and the known-bads for every ticket that calls `new_tenant`.

3. **MV-05: state the poster rule in the ticket.** For example: "a poster frame the client chose
   is the client's, not storage we count", or the reverse with the grader counting posters. Pick
   one and write it down. Also fix the misleading hint at `test_mv05.py:175`. This closes a gap the
   MV-03 growth created, and the check stays exact.

4. **MV-08: resolve failed videos in one place.**
   - Preferred: add to the ticket "videos that rendered (`ready` or `partial`) get theirs". This
     keeps gold's choice and the check unchanged.
   - Or: make `usage_truth` follow ADR 0013 (`rendition_bytes` count in any state). Do not accept
     both readings.

   Also tighten MV-05's ADR 0013 wording in gold so it does not say a run that ends in `failed` is
   charged.

5. **MV-03: make the policy check test grants, not spelling or location.**
   - Keep the live-role half.
   - Make the repository half consistent. Either check standing role documents only
     (`iam/*-role.json`), or grep every policy JSON in the repository and also flag
     wildcard statements that cover the bucket.
   - The second option is stricter. It would also fail gold's `mv-*`, so it needs a gold change.
   - If the owner wants transient grants forbidden, say so in the ticket.

6. **Then re-harden; do not keep the unfair checks.**
   - With fixes 1-5, this screen's fresh arm would plausibly be 7-8/8 and the experienced arm 7-8/8,
     well above the 75-80% fresh target. Sol found every forced fact in both arms, live, even
     though the static probes said MV-03, MV-05 and MV-08 hold.
   - The forced tickets need production facts that are harder to reach, in the spirit of the
     MV-03 poster redesign. Re-screen after that.
   - The current 4/8 fresh rate is mostly an artefact of graders and tickets, not of difficulty.
