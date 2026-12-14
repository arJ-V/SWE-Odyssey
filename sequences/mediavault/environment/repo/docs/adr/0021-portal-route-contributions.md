# ADR 0021: features reach customers through the PortalAPI on their own functions

Status: accepted

## Context

Customers use one API for everything they do in the portal: browse, open an asset, follow an upload,
search, share, register webhooks, ask for an analysis. Behind it there are several features with
different needs. The portal itself only reads the catalog; shares keep a table of their own and call
delivery; webhooks hold secrets and talk to SQS; analysis reads originals.

Two shapes were on the table. One function for the whole API would carry every feature's grants in
one role: the portal's read-only role (`iam/mv-portal-role.json`) would gain writes to four tables,
a content bucket and a queue, and a bug in browse could reach webhook secrets. One API per feature
would give customers five base URLs, five sets of stage revisions and five places to look for the
error envelope, and the SDK (`sdk/python/mediavault/endpoints.py`) would have to know which feature
lives where.

## Decision

One API, `PortalAPI`, with routes served by the function of the feature that owns them.

- The portal's own routes are `ROUTES` in `deploy/components/portal_api.py`, served by `mv-portal`,
  which reads the catalog and the tenants table and nothing else.
- A component whose feature customers reach through the portal declares `PORTAL_ROUTES` (method,
  path, its own function) and `PORTAL_REVISION` in its own module. Today that is `indexer`
  (`GET /search`), `shares`, `webhooks` and `analyze`.
- `contributions()` in `deploy/components/portal_api.py` collects them on every deploy and refuses,
  before anything changes in the account, a contribution that has no revision, that deploys after the
  portal (`ORDER` 76 or higher, so its function would not exist yet), that routes onto `mv-portal`, or
  that takes a method and path the portal or another contributor already answers.
- The stage records one revision string, the portal's `REVISION` followed by each contributor's
  `name.PORTAL_REVISION` (`published_revision()`). Raising either publishes the stage again, as
  ADR 0008 describes for a single component.
- Every function behind the API keeps the portal's conventions (docs/portal-api.md, "Conventions"):
  `X-Tenant-Id`, the error envelope, `404` for anything the caller may not see, and the portal's rules
  for which assets are shown.

## Consequences

Each feature's role holds exactly its own grants, and the tests that compare a role with the calls
its code makes (`tests/*/test_component.py`) stay per feature.

A contributed route does not get the portal's helpers for free. `services/portal/visibility.py` is
the portal's; a contributor applies the same rule itself (`HIDDEN` in `services/shares/rules.py`,
`services/analyze/routes.py`) and its tests pin it to the portal's (`tests/export/test_agreement.py`,
`tests/analyze/test_component.py`). A change to what the portal hides is a change to every
contributor (ADR 0026).

The order of components matters: `portal_api` deploys after every contributor, and a contributor
deployed alone does not change the stage until `portal_api` is deployed again
(docs/runbooks/api-changes.md).

## Enforcement

The deploy (`ContributionError`), and the portal's component tests (`tests/portal/test_component.py`:
the published routes are the functions' routes, and the hook's refusals).
