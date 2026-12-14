# 2025-03: an UploadAPI stage was published without two of its routes

Severity 2. 41 minutes. Production.

## What happened

- 14:02. A change to the multipart routes was merged; the pipeline started a deploy of every
  component.
- 14:04. An engineer deployed `upload_api` from the workstation to try a fix to the same component,
  not knowing the pipeline's deploy was running.
- 14:05. Both runs were inside `upload_api`. At the time the component deleted the API's resources
  that it was about to change, created them again, and then created a new deployment of the stage,
  every run. One run created its deployment while the other had deleted
  `/assets/{id}/multipart/complete` and `/assets/{id}` and not yet created them again.
- 14:05-14:46. The `prod` stage answered `403 Missing Authentication Token` for both routes.
  Customers could register uploads and send bytes, but multipart uploads could not be completed and
  `GET /assets/{id}` failed for everyone. Clients polling an asset retried, and some gave up and
  uploaded again.
- 14:31. A customer's integration team reported 403s; on call found that the API's definition had both
  routes and the stage did not.
- 14:46. A third deploy of `upload_api` published a complete deployment.

## Why

- Every run of an API component published the stage, whether or not anything about the API had
  changed, so a deploy that touched only the function still put the live stage at risk.
- The component changed routes by deleting and re-creating them, so the API's definition passed
  through states that were never meant to be served.
- Two deploys could run against the same account at the same time, and nothing said so.
- Nothing compared the stage's routes with the component's after a deploy: the definition was right,
  so the check that existed passed.

## What we changed

- ADR 0008: a stage is published on purpose. Each API component carries `REVISION` next to `ROUTES`;
  `support.publish_stage` creates a deployment only when the revision differs from the stage's
  (`deploy/support.py`). docs/runbooks/api-changes.md is the procedure.
- `support.ensure_rest_api` brings the API's routes in line with `ROUTES` (adds what is missing,
  removes what no route names) instead of re-creating resources.
- Components that add routes to the PortalAPI publish through the same revision rule (ADR 0021).
- The portal's tests compare the routes a component publishes with the routes its function answers
  (`tests/portal/test_component.py`); later APIs copied the test.

## Still open

- Deploys from the workstation and from the pipeline are not serialised, and a lock is not built.
  Until it is, a deploy from the workstation is announced to the team before it starts.
