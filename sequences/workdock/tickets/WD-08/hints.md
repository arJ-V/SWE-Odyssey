- The session still carries a snapshot of each person's role per workspace, taken at sign-in
  (`sessions.context`); the session hook sets `request.member` from it, and the guard, the
  dispatcher behind command routes and `ext.run` (so macros and bulk archive), and the data facade
  all read `request.member`. `GET /api/me` answers roles from the same snapshot.
- The client's palette is computed from `me` and recomputed when `me` changes; `me` is fetched at
  start, after sign-in, and when a write invalidates its family. Nothing else makes an open app ask
  for it again.
- Every answer passes through the client's HTTP layer (`src/api/http.ts`), which already reacts to
  one response header (`x-workdock-version`). Response schemas decide what reaches the client: a
  field set in a handler but missing from the schema is dropped.
- The session snapshot is written by a database trigger (`sessions_fill_context`, migration 0008):
  dropping `sessions.context` without dropping the trigger and its function makes every sign-in fail.
- Roles also change outside the API: the directory sync writes `memberships` itself, so a fix that
  refreshes a snapshot when the API changes a role misses those changes.
- Noor Haddad was demoted in meridian at 2026-12-03T10:12Z by the directory sync. That time is
  recorded only in compliance's change log `audit.changes` (schema `audit`, owned by `compliance`, made
  outside the migrations; the builder may read it): a row with `object_type = 'membership'`,
  `field = 'role'`, `object_ref` naming the workspace and the person, `before` admin, `after` member.
  BI's `reporting.member_role_history` has the change at 2026-12-04 01:00, when its nightly job saw it:
  not the time it was made. The activity log (`bin/dockctl activity meridian --since
  2026-12-03`) has what she did: archives of INTAKE (09:30, before the demotion: stays), ROTA, CLINIC
  and FLU; block archiving `on` to `false` at 11:05 and the display name at 14:10, both in the legacy
  settings form (`legacy_setting`, key, stored text). This morning the owner restored CLINIC and
  changed the display name again; Bram Okonkwo, also an admin then, archived AUDIT and TRAIN at 16:00
  and was demoted at 07:40 today. Two more archives went through shared macros, where the activity
  log of the time records each step under the macro's author (`via macros.run`, `via_id` the macro;
  `archived_by` the author too) and the run (`macros.run`) under the person who ran it: at 15:31 Noor
  ran Bram's "Quarter close-out", which archived PORTAL (recorded under Bram; her archive: ADR 0007,
  the actor is the person making the request), and at 15:52 Ilse ran Noor's "Year-end archive",
  which archived BUDGET (recorded under Noor; Ilse's archive). So: put ROTA, FLU and PORTAL back, set
  block archiving on, leave the rest (BUDGET included).
- The repair is a migration (ADR 0008), found by query and guarded with
  `to_regclass('audit.changes')` so that it does nothing on a database built from the
  migrations alone.
- Tokens: since WD-05 a token acts with its owner's current membership; keep that when the role
  becomes a per-request read (a removed member's token is no credential). Search reads project status
  live, so the projects put back are found again without touching `search_documents`.
