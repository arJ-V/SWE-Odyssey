# ADR 0007: EdgeAPI routes are declared, and name functions through stage variables

Status: accepted

## Context

The API used to be edited by hand in the console. Routes pointed at whatever ARN someone had
pasted, including specific version numbers that were later deleted.

## Decision

- `edge/routes.yaml` is the list of routes. The `edge` component builds the API from it.
- A route with `target: live` does not contain a function name in its integration. The
  integration URI refers to a stage variable (`${stageVariables.svc_cart}`), and the stage
  variable holds `svc-cart:live`. Which function a route reaches is therefore a property of
  the stage, visible in one place.
- API Gateway must be allowed to invoke what a route resolves to. The permission is granted
  on the alias (`Qualifier=live`), not on the function, so the API cannot reach `$LATEST` or a
  bare version of a pipeline-released service.
- A route with `target: unqualified` is the legacy form: the integration names the function
  itself and the permission is on the function. Only `svc-notify` uses it.

## Consequences

Retargeting a `live` route is a stage-variable change. The `edge` component is safe to run at
any time: it brings methods, integrations, permissions and stage variables in line with
`edge/routes.yaml`.
