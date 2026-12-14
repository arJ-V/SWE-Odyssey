# workdock reachability probes: results

The L1 guard of `docs/design/HARDENING.md`: each fact the hardening moved into live state, into
behaviour, or one component away from its symptom must be reachable from the ticket's start state
with house tools only (`bin/dockctl`, psql with the shell's `PG*` environment, curl; WD-06 writes a
throwaway extension, as an agent would), run in `/app` as the builder, showing the fact within 5
minutes, on every run. `run.sh` resets the dev stack to each ticket's start state
(`devstack.py state`, which deploys it) and runs that ticket's script.

Run 2026-12-05 on `odyssey-build-3`: `run.sh --repeat 3`, three runs of each, all reachable. Times
are the probe's own (the state reset and deploy before it took about 10 s).

| Probe | Driven | Fact shown | Time |
|---|---|---|---|
| WD-03 | a label attached to a NEWS task; the project's CSV | the CSV carries the label; the label read is in `extensions/export-csv/csv.ts:20`, behind a check that some task has labels (D20) | 0-1 s |
| WD-04 | `legacy_settings` read; `BEGIN; DROP TABLE legacy_settings; ROLLBACK`; `/api/w/tidewater`; fenwick's archive of a busy project | fenwick's rule is `on`, tidewater's name is empty (D14); the drop is refused naming `workspace_flags` and `workspace_directory` (D15); the API names tidewater "Tidewater Cooperative"; fenwick's `on` refuses the archive (409) | 1 s |
| WD-05 | the guest ruben lists the macros he is offered and runs "Quarter-end tidy"; downloads the workspace CSV | an admin's shared macro (celia, admin) is offered to guests; run by the guest it purges 8 labels and archives AWARD and PRINT (D16); the guest gets the CSV; `dockctl routes` shows the CSV routes and `macros.run` in `extensionScope` (D2) | 1-2 s |
| WD-06 | a throwaway extension: one command catching refusals around `ext.run`, one using `ext.attempt`, each archiving [an active, an archived] project; idris's `tasks?assignee=me` around a core archive | caught: 409 `rolled_back`, the first project still active; attempted: 200 archiving the first (D17); the archived project's tasks leave My tasks, and core's archive invalidates `tasks.mine` (D18) | 4-5 s (with the build) |
| WD-07 | `workspace_extensions` read; `dockctl ext list`; a member signs in; `pg_trigger`; ops switch labels off | rows for `timesheets` (larkspur, tidewater), which no manifest declares and `ext list` does not show (D19); trigger `sessions_fill_context` on `sessions`; the new session's context `{"role": "member", "disabled": ["timesheets"]}` (D13); the member, signed in before the switch, still creates a label | 2 s |
| WD-08 | the trigger's function; in a rolled-back transaction, drop `sessions.context` and insert a session; `UPDATE memberships` making idris a member | `record "new" has no field "context"` (D13); after the table write idris still archives (200) and `/api/me` still says admin; the roles runbook names the directory sync's direct writes | 1 s |

## Version 2 with growth (2026-12-06, odyssey-build-3)

`run.sh WD-03 WD-04 WD-05 WD-06 WD-07 WD-08` on the grown base with production restored: all
reachable, 0-7 s each. Rewritten for version 2: WD-04 (BI's materialized view named by the refusal,
its columns, grant and refresh comment; production's `on`/`1`/`TRUE`/blank values), WD-05 (the
incident from the activity log and the access log, the guest's token stored as admin, a demoted
admin's fresh token still downloading the CSV), WD-07 (the Monday rows and `ops_audit`, `ext list
harbor-legal` saying on, harbor-legal's owner downloading), WD-08 (`\dn`, compliance's `audit.changes`
row at 10:12 and Bram's at 07:40, her activity in the legacy form, no activity event for the demotion).
