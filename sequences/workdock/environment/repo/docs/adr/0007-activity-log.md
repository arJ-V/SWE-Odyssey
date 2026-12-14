# ADR 0007: The activity log

Status: accepted

## Context

Support kept asking "who archived this?" and "what was the name before?", and the answer was in
nobody's logs. Each team that wanted a trail wrote its own (a column here, a log line there), and
none of them agreed on who the actor was when one command ran another.

## Decision

- One table, `activity_events`, holds every change people can see in a workspace: when, the actor,
  the action, the entity (`project`, `task`, `label`, `membership`, ...) with its id, and the values
  before and after (`before`, `after`, as JSON).
- **The actor is the person making the request**, whatever ran on their behalf. The system (a data
  migration, a job) records a NULL actor.
- **The dispatcher records commands, handlers never do.** A server command declares in its manifest
  `"activity": "record"` when it changes something other people can see, or `"none"` when it
  changes nothing, or only the person's own state (their saved macros, their preferences).
  The host (`packages/api/src/extensions/host.ts`) reads the subject before the command runs, runs
  it, and records it in the same transaction, so a command that fails or is rolled back records
  nothing. A command run by another one (`ext.run`, `ext.attempt`) is recorded as its own event,
  with the outer command as `via` and the id it worked on as `via_id` (a macro run's macro).
- **Routes that change data record their own events**, in the transaction of the change, with an
  action named after the route (`tasks.create`, `tasks.update`, `members.role`). The legacy settings
  API records each value it stores as it stores it (`entity` `legacy_setting`, `key`, the text before
  and after).
- Writes that bypass the app (the directory sync's role changes, ops' console) are not in the log.
  Ops' console keeps its own audit (`ops_audit`, `bin/dockctl activity --ops`).
- Reading: `GET /api/w/:ws/activity` (permission `activity.read`), the Activity page, and
  `bin/dockctl activity <slug>`.

## Consequences

Rule `H5-activity` in `dockctl verify`: every server command declares `activity`. A new route that
changes data records its event; there is no rule for routes, so reviewers check it.
