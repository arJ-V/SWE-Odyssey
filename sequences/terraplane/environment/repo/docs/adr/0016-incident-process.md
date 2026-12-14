# ADR 0016: Incidents have one commander, and end with a written postmortem in this repository

Status: accepted (2025-04)

## Context

Until 2025 an infrastructure incident was whoever noticed it, in whichever chat room they were in.
The lock-table outage of March 2025 (`docs/postmortems/2025-03-12-lock-table-outage.md`) had three
people clearing locks at once, one of them on a stack whose apply was still running, and nobody who
could say afterwards what had been done in which order. The written follow-ups of earlier incidents
lived in a wiki that the platform team did not read when changing the code the follow-ups were about.

## Decision

- **Severity comes from the catalog.** An incident's first severity is the highest tier
  (`catalog/services.yaml`) among the services it affects: tier 0 or 1 is a paging incident at any
  hour, tier 2 is handled in working hours unless customers cannot pay or sign in. The incident
  commander may raise it; nobody lowers it while the incident is open.
- **One incident commander.** The first person paged is commander until they hand over, explicitly, in
  the incident room. The commander does not type fixes; they decide who does what, keep the timeline,
  and decide when it is over. Every action on infrastructure during the incident is announced in the
  room before it is taken.
- **Infrastructure changes during an incident are ordinary changes.** A stack is changed through
  `planectl apply` with a plan read by a second person, state through a migration (ADR 0006). Speed comes
  from a short review, not from skipping one.
- **Every tier 0 or 1 incident, and every incident that stopped deploys, has a postmortem**, written
  within five working days, reviewed by the owning team and team-platform, and committed to
  `docs/postmortems/` as `<date>-<what>.md`, where `<date>` is the day the incident began.
- **A postmortem is blameless and names no one.** It names teams and roles (the on-call engineer of
  team-payments, the incident commander), never people. It describes decisions as they looked with what
  was known at the time.
- **A postmortem is history, not configuration.** It describes what happened and what changed in this
  repository because of it. It does not record values the account runs with, identifiers of live
  objects, reports of the account, or credentials: the repository describes what we intend to run
  (`docs/runbooks/planectl-commands.md`, "Reports stay out of the repository"), and a value copied into
  a postmortem is read as intent by the next person. Where a number matters to the story (how long, how
  many), it is the number from the time, said once.
- **Follow-ups are tickets, and the postmortem links the changes that closed them.** A follow-up that
  became a rule names the file that holds the rule (an ADR, a runbook, a policy, a gate rule).

## Consequences

- `docs/postmortems/` is the incident history the platform team reads before changing a mechanism. Each
  ADR made because of an incident names the postmortem in its status line.
- The format is fixed (`docs/postmortems/README.md`): summary, impact, timeline, what went wrong, what
  went right, follow-ups with the files that hold them.
- How to run an incident day to day, and who to page, is `docs/runbooks/incident-response.md`; how to
  write the postmortem is `docs/runbooks/postmortems.md`.

## Alternatives considered

- **Postmortems in the wiki.** Rejected: they were not reviewed with the code and not found when the
  code changed.
- **Severity chosen by the reporter.** Rejected: it varied with who was on call. The catalog's tier is
  already the house's statement of what pages whom (ADR 0017).
