# ADR-0007: API definition and API release are separate steps

Status: accepted

## Context

A REST API stage serves the deployment it points at, not the API's current definition. We once
shipped a half-finished route to production because an unrelated deploy published whatever the
definition happened to be.

## Decision

- The `payments_api` component brings the *definition* of `LedgerAPI` in line with the
  repository: routes, methods, integrations. It does not touch the stage.
- The `api_release` component publishes the current definition to the `prod` stage.
  `deploy.py --all` runs it last. After changing routes with `--component payments_api`, the
  change is released with `--component api_release` (`runbooks/api-release.md`).
- A route that has been removed from the definition keeps answering until the next release,
  and a route that has been added does not exist for callers until then.

## Consequences

"I deployed it and the API still does the old thing" is expected between the two steps.
