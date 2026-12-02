# 7. API releases

Status: accepted

## Context

The `content_api` component brings the ContentAPI definition in line with `api/routes.yaml` on
every deploy. A stage, however, serves a snapshot of the definition. We want the `prod` stage to
move to a new snapshot when someone decides the route set is ready, not as a side effect of every
deploy of the component, which also happens for plain code changes.

## Decision

`api/routes.yaml` carries a `release` number. The component records the release a stage serves in
the stage variable `release` and creates a new deployment for `prod` only when the number in the
file is higher than the one the stage serves. A route change is released by raising `release` in
the same commit.

## Consequences

Until the release number is raised, `prod` keeps answering with the old route set: a new route
answers 403 `Missing Authentication Token`, a removed one keeps working. `deskctl verify` checks
that the route list and the content service's route table agree; it cannot see what a stage serves.
