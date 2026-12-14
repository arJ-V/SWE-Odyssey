# ADR 0015: Each environment says which release it runs, in one parameter the release pipeline owns

Status: accepted (2025-11)

## Context

"What is deployed in prod right now?" had four answers: the last merged commit, the last successful
deploy job, whatever the services' health endpoints reported, and what on-call remembered. During the
incidents of 2025 (`docs/postmortems/`) the first question in every incident room was which release
was running where, and in two of them the answer was wrong for an hour: a deploy had failed part way,
dev had the new release and prod the old one, and the deploy job's last line said "success" for the
environment it had finished.

We wanted a single place, per environment, that says which release the environment's stacks were last
deployed from, written only when the deploy got that far.

## Decision

- **One parameter per environment:** `/tp/<env>/platform/release`, created by the environment's
  platform stack (`stacks/<env>/platform/main.tf`, `module "release"`) with `modules/param/v2.0`. The
  stack creates the parameter and never writes its value: `param/v2.0` leaves the value alone after
  creation (`modules/param/v2.0/main.tf`), so a plan of the platform stack never shows it and an apply
  never rolls it back.
- **The release pipeline owns the value.** In this repository that is the `release` deploy component
  (`deploy/components/release.py`), which writes the release it ships to every environment's parameter
  after the `stacks` component has finished (it runs later in the deploy's order). A deploy that fails
  in `stacks` never reaches it, so the marker keeps naming the last release that was fully applied.
- **A release name is `<year>.<month>.<n>`**, one string, the same for every environment it reaches.
- **Readers read, nobody else writes.** Services and dashboards read the parameter; only the pipeline
  writes it. A marker set by hand is a lie the next deploy repeats, so on-call never corrects it by hand:
  a wrong marker is fixed by a deploy that gets to the end.
- **The value is `internal` data** (ADR 0011): a release name is no secret, but it is not published
  either. `param/v2.0` takes no class, so the parameter carries no `data-class` tag until a version that
  leaves the value to its writer takes one.

## Consequences

- Incident rooms start from the markers: `aws ssm get-parameter --name /tp/prod/platform/release`, and
  the same for dev. Two markers that differ mean a release is in flight or stopped half way, and
  `docs/runbooks/releases.md` says what to do with it.
- The marker says what the repository's deploy last finished, not what every service's application
  code is. Applications report their own build in their health endpoints.
- The platform stack must apply before anything writes the marker; it does, because the platform stack
  of each environment applies first (ADR 0004) and the `release` component runs after `stacks`.
- Moving the parameter to `param/v2.1` would hand its value to the repository and make every plan of
  the platform stack set it back to whatever the code says. It stays on `param/v2.0`; the README of
  `modules/param/v2.1` explains the difference.

## Alternatives considered

- **A tag on every resource** naming the release. Rejected: every deploy would update every resource,
  and the plans would be unreadable.
- **The deploy events queue** (`tp-deploy-events`, `deploy/components/stacks.py`). It carries chat-ops
  notifications of what happened; it is not a place to ask what is running.
