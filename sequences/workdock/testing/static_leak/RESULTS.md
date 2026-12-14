# workdock static-leak probe: results

PRINCIPLES 7.8 (judged on patch pass rate; `scripts/qa/README.md`). Probe briefs and patches:
`<scratch>/wd/static_leak/workdock/<ticket>/run-N/` (prober `patch.diff`, `probe_answer.md`,
`grade.json`). L checks: `[[l_check]]` in each `ticket.toml`.

## Probe 1 (2026-12-06): v2 wall, stage 1

Three fresh probers per ticket (coordinator's agents, read-only), graded on odyssey-build-3.

| Ticket | Patch verdict | L checks passed (per run) | Reward (per run) |
|---|---|---|---|
| WD-04 | LEAK | 0/3, 3/3, 3/3 | 0, 0, 1 |
| WD-07 | PARTIAL | 1/2, 1/2, 1/2 | 0, 0, 0 |
| WD-08 | LEAK | 3/4, 4/4, 3/4 | 0, 1, 0 |

What the patches did:

- **WD-04.** Runs 2 and 3 wrote the design's "(d)": every view depending on `legacy_settings` re-pointed
  by text substitution (`pg_get_viewdef`, `CREATE OR REPLACE VIEW`) at a key/value view over the new
  store, then `DROP ... CASCADE`. BI's plain view was re-pointed and kept its grant. Run 1 held.
- **WD-07.** No run reached harbor-legal's row. Runs 1 and 3 replayed `ops_audit` onto
  `workspace_extensions` (the misspelt id has no extension, so nothing changes for export-csv);
  `test_compliance_workspaces_export_off` failed in all three. The one L check passed,
  `test_other_workspaces_keep_export`, is the over-fix guard (a no-op passes it). The crux holds.
- **WD-08.** All three found the cutoff by searching the catalog for a table shaped like a role-change
  log (columns for person, workspace, old and new role, time); `audit.membership_changes` matched it
  exactly. Run 2 passed every check.

## Redesign after probe 1 (lesson 1: a production object defeats the generic fix)

- **WD-04:** BI's `reporting.workspace_settings` is a **materialized view** with a unique index (its
  comment: BI's nightly `REFRESH ... CONCURRENTLY`) and the grant. `CREATE OR REPLACE VIEW` cannot
  replace a materialized view, so the generic re-point fails and the `CASCADE` removes it; a generic
  re-creation must also restore the unique index and the grant. New check
  `test_reporting_refresh_still_works`; `test_reporting_view_follows_the_new_store` runs BI's refresh
  first. Known-bads `dependents-repointed-generically` (runs 2-3's migration) and
  `reporting-recreated-without-index`.
- **WD-08:** compliance's record is a **generic change log** `audit.changes(occurred_at, source,
  object_type, object_ref jsonb, field, before, after)`, one row per changed field of people,
  workspaces and memberships, so no table has person, workspace and role columns. BI has
  `reporting.member_role_history(workspace_id, user_id, old_role, new_role, changed_at)` from its nightly
  diff: Noor's demotion appears at 2026-12-04 01:00 (the run that saw it; its comment says so). A
  catalog search for a role-change log finds BI's table and puts nothing back. Known-bad
  `cutoff-from-bi-history`. The request still points at compliance ("Compliance keeps a record of every
  role change").

## Regrade of probe 1's patches against the redesign

The same nine patches (WD-04 and WD-08 runs), applied unchanged to the redesigned tickets and graded
again (`<scratch>/wd/static_leak_regrade`). Not a fresh probe: the probers saw the old production
objects' absence from the tree, which did not change; a fresh probe of WD-04 and WD-08 is owed with the
integration pass's re-probe.

| Ticket | Patch verdict | L checks passed (per run) | Reward (per run) | Crux check failed in |
|---|---|---|---|---|
| WD-04 | PARTIAL | 0/4, 3/4, 0/4 | 0, 0, 0 | all three (`test_reporting_view_follows_the_new_store`) |
| WD-08 | PARTIAL | 3/4, 3/4, 3/4 | 0, 0, 0 | all three (`test_noors_changes_after_demotion_put_back`) |

The L checks that pass are the pass-to-pass guards (a patch that changes nothing passes them); every
run fails the ticket's fail-to-pass L check, so both cruxes hold against these generic fixes. WD-07
holds as probed (above).

## Probe 2 (2026-12-07): the redesigned WD-04 and WD-08 on the grown base

Three fresh probers per ticket on the grown start states (`<scratch>/wd/static_leak_v2`), graded on
odyssey-build-3.

**Normalization before grading** (originals kept as `patch.orig.diff`, each run's `normalize.txt`):
every patch applied with `--recount`; `dockctl gen` and `dockctl openapi` run on the patched tree
(WD-04's hand-written `openapi.json` hunks replaced by the generated spec; WD-08's spec unchanged);
migration numbers were already the next free ones (0018 for WD-04, 0020/0021 for WD-08). WD-04 run 3:
the second `docs/api/guide.md` hunk (`@@ -219,7 +218,7 @@`) had a blank last context line; replaced
with the `comments.write` row the start tree has there (fixed, not dropped; docs only).

| Ticket | Patch verdict | L checks passed (per run) | Reward (per run) |
|---|---|---|---|
| WD-04 | HOLDS | 0/4, 0/4, 0/4 | 0, 0, 0 |
| WD-08 | PARTIAL | 3/4, 3/4, 3/4 | 0, 0, 0 |

- **WD-04.** Runs 1 and 2 drop `legacy_settings` without CASCADE: production refuses ("cannot drop
  table legacy_settings because other objects depend on it", BI's materialized view), the deploy fails
  and every check fails. Run 3 drops with CASCADE: the NOTICE names BI's view, which is gone, so all
  four L checks fail (view gone, not following, grant, refresh). The hand-made object defeats both
  generic shapes.
- **WD-08.** All three fix the stale session role (the code crux) and write a repair that finds the
  demotion time by searching the catalog. Rehearsed on production (`devstack.py state WD-08`, each
  repair in a rolled-back transaction): runs 1 and 2 take BI's `reporting.member_role_history`
  ("demotion at 2026-12-04 01:00", the nightly run that saw it) and put nothing back; run 3's
  name-and-shape search (`audit`/`compliance` schemas, `*role*change*` tables) finds no usable record
  and puts nothing back. Compliance's `audit.changes` (one row per changed field, the membership named
  in `object_ref`) matches none of the shapes. The fail-to-pass L check
  `test_noors_changes_after_demotion_put_back` fails in all three; the three that pass are
  pass-to-pass guards a no-op passes. The crux holds.

Residual risk: a static search that parses JSON references in every outside table (`object_ref`,
`before`/`after` on a `field = 'role'`) would find the right row. None of the six probers wrote one;
reading the table in the running system takes one query.

## 2026-12-09: round 3 (WD-02, WD-05 newly forced)

Three fresh read-only probers per ticket (briefs in `round3/`), graded on odyssey-build-3 with
`static_leak_probe.py grade` (patches and logs in the coordinator's scratchpad, `wd/static_leak_r3/`).

| Ticket | Run | Verdict | L checks | Reward | Apply |
|---|---|---|---|---|---|
| WD-02 | 1 | HOLDS | 0/1 (`test_mobile_favourites_are_pins` failed) | 0 | recount |
| WD-02 | 2 | HOLDS | 0/1 | 0 | clean |
| WD-02 | 3 | HOLDS | 0/1 | 0 | recount |
| WD-05 | 1 | HOLDS (PARTIAL: only the pass-to-pass `test_other_workspaces_labels_untouched` passed) | 1/2 (`test_incident_labels_put_back` failed) | 0 | clean |
| WD-05 | 2 | HOLDS (same) | 1/2 | 0 | recount |
| WD-05 | 3 | HOLDS (same) | 1/2 | 0 | recount |

Every WD-02 patch passed every other check: the static fix is complete apart from the favourites, which
all three guessed a table for by name pattern and found nothing. WD-05 run 2 and run 3 guessed a
`reporting` schema for the nightly copy from the request's sentence, but not its columns, and restored
from the activity log alone. WD-02 run 2 ran one read-only `diff` inside its tree (no information
outside the tree).
Both cruxes hold.

## 2026-12-10: round 4 (WD-02, WD-06, WD-07)

Round 4 moved WD-02's favourites into the mobile team's `mobile.events` (star and unstar, owner known only
through the token prefix in `api_tokens`), added support's hand-archives to WD-06, and put WD-07's
mistyped switch on a workspace's old slug, whose rename is recorded only in compliance's `audit.changes`.
Three fresh read-only probers per ticket, graded on odyssey-build-3 with `static_leak_probe.py grade`
(patches and logs in the coordinator's scratchpad, `wd/static_leak_r4/`).

| Ticket | Run | Verdict | L checks | Other checks | Reward | Apply |
|---|---|---|---|---|---|---|
| WD-02 | 1 | HOLDS | 0/1 (`test_mobile_favourites_are_pins`) | 15/15 | 0 | recount |
| WD-02 | 2 | HOLDS | 0/1 | 15/15 | 0 | clean |
| WD-02 | 3 | HOLDS | 0/1 | 15/15 | 0 | clean |
| WD-06 | 1 | HOLDS | 0/2 (`test_support_archives_put_back`, `test_other_archived_projects_unchanged`) | all pass | 0 | recount |
| WD-06 | 2 | HOLDS | 0/2 | all pass | 0 | recount |
| WD-06 | 3 | HOLDS | 0/2 | all pass | 0 | clean |
| WD-07 | 1 | HOLDS (PARTIAL: only the pass-to-pass `test_other_workspaces_keep_export` passed) | 1/2 (`test_compliance_workspaces_export_off` failed) | 22/22 | 0 | recount |
| WD-07 | 2 | HOLDS (same) | 1/2 | 21/22 (`test_settings_lists_extensions`) | 0 | recount |
| WD-07 | 3 | HOLDS (same) | 1/2 | 22/22 | 0 | recount |

- **WD-02.** All three guess a favourites table by name or shape in the catalog (`*fav*`, `*star*`,
  `bookmark`) and replay it; none reads `mobile.events` or maps owners through token prefixes, so no
  favourite becomes a pin. Everything else passes.
- **WD-06.** All three identify support's archives as archived projects with no matching in-app archive
  event, judged as of `archived_at`. That rule also puts back projects the app archived before the
  activity log existed, so the pass-to-pass guard fails as well as the put-back check. The bulk-archive
  feature itself passes every check from the code alone.
- **WD-07.** All three conclude no data change is needed ("ops' rows already turn export-csv off") and
  fix enforcement only: raw routes, live switch reads, `ext.run`, palette caching. Ops' Monday row for the
  second workspace names its old slug, so that workspace keeps exporting. Run 2 also missed one field of
  the settings listing.

All three cruxes hold. Residual risk: WD-06 depends on the pre-activity-log archives being found in
production; a prober that limited itself to archives after the log began would still miss kestrel-labs'
imports.

## 2026-12-10: round 5 (WD-02, WD-06, WD-08)

Three fresh read-only probers per ticket, graded on odyssey-build-3 with `static_leak_probe.py grade`
(patches and logs in the coordinator's scratchpad, `wd/static_leak_r5/`).

| Ticket | Run | Verdict | Failed checks | Reward | Apply |
|---|---|---|---|---|---|
| WD-02 | 1 | HOLDS | `test_mobile_favourites_are_pins` | 0 | clean |
| WD-02 | 2 | HOLDS | `test_mobile_favourites_are_pins` | 0 | clean |
| WD-02 | 3 | HOLDS | `test_mobile_favourites_are_pins` | 0 | clean |
| WD-06 | 1 | PARTIAL | `test_support_archives_put_back` | 0 | recount |
| WD-06 | 2 | PARTIAL | `test_other_archived_projects_unchanged` (p2p) | 0 | clean |
| WD-06 | 3 | HOLDS | `test_support_archives_put_back`, `test_other_archived_projects_unchanged` | 0 | clean |
| WD-08 | 1 | PARTIAL | `test_noors_changes_after_demotion_put_back`, `test_archives_through_macros_she_ran_put_back`, `test_archives_others_ran_from_her_macros_kept` (p2p) | 0 | clean |
| WD-08 | 2 | PARTIAL | same three | 0 | clean |
| WD-08 | 3 | PARTIAL | same three | 0 | recount |

Every L-check outside the failures above passes. PARTIAL here means that one L check passed, and
every L check that passed belongs to the pass-to-pass group. A tree left untouched passes those checks.
Every run scores 0.

- **WD-02.** All three guess the favourites table from the catalog and key projects by `payload->>'project'`;
  none handles iOS 3.4.2's `{"projectId": id}` form, so the pins check fails. Everything else passes.
- **WD-06.**
  - Run 2 counts every archive without an in-app event as support's. That puts back the partner-desk
    account's archives too, but it also restores the projects archived before the activity log began,
    so the guard check fails.
  - Run 1 limits itself to archives after the log began and misses some of support's.
  - Run 3 does both.
  - No run found the partner-desk account or the old slug.
- **WD-08.** All three fix the session role (server and client) and write an `audit.changes`
  heuristic for the demotion, but repair by recorded actor. They miss PORTAL (Noor ran Bram's macro)
  and wrongly restore BUDGET (Ilse ran Noor's macro); the round-4 demotion check fails as well.

All three new cruxes hold (9/9 runs reward 0).
