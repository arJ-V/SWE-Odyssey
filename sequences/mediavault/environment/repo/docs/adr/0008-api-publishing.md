# ADR 0008: an API stage is published on purpose

Status: accepted

## Context

A REST API's routes and what its `prod` stage serves are two things: the stage serves the
deployment it points at, and keeps serving it while routes are added or removed. Our API
components used to create a new deployment on every run. Each run then changed the stage even
when nothing about the API had changed, which made deploys noisy and once published a
half-edited route list.

## Decision

Each API component carries a `REVISION` number next to its `ROUTES`. On deploy the component
brings the API's routes in line with `ROUTES`, then compares `REVISION` with the revision
recorded on the stage and publishes a new deployment only when they differ
(`support.publish_stage`). Changing `ROUTES` therefore goes together with raising `REVISION`;
until then the stage keeps answering as before, and a route that is not published answers
`403 {"message": "Missing Authentication Token"}`.

Function code is not part of this: deploying a component always updates its function.
