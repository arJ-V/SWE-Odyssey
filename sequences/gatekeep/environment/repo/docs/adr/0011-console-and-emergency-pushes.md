# ADR 0011: The console, emergency pushes and release-tied data

Status: accepted (2026-01)

## Context

Production data that is not code (tenants and their plans, issued credentials, tenant settings)
was edited by hand in psql. And an incident sometimes needs a policy change in force within minutes,
faster than a release.

## Decision

**The console.** Operations, account management and support change production data through
`gatectl` (the platform team's tool): `tenants` (tenants and their plans), `credentials` (issue,
inspect, revoke, rotate keys), `settings` (free-form tenant settings in `gk.tenant_settings`). Every
console write notifies the gateway (`NOTIFY gk_config`), like a deploy.

**Emergency pushes.** `gatectl policy push <file>` activates a bundle version in production at
once, with `origin = 'push'`, without a release. It is for incidents only. `gatectl policy status`
lists every active bundle with its origin and whether the repository has its file; `gatectl policy
show <layer>/<name>[@<version>]` prints a version's source; `gatectl policy pull <layer>/<name>`
writes the deployed versions' files and lock entries into the repository.

A pushed version is pulled into the repository by the next release, which then owns the bundle: a
later version in the repository supersedes the pushed one like any other (ADR 0003). A deploy
never touches a bundle the repository has no file for, so a pushed bundle stays in force until a
release supersedes it.

**Release-tied data changes ship with the release.** A change to production data that a release
depends on (revoking credentials the new rules no longer allow, repairing settings the new code
reads) ships in the release as a migration in `db/migrations/`. Console writes are for operations
and emergencies; a release never relies on one, since the next environment it is deployed to has
never seen it.

**Rehearsals.** `gatectl deploy --rehearse` copies production into `gatekeep_rehearse` and deploys
the working tree there, then starts a gateway on the copy from the binary it just built (proxy
`:8180`, admin `:10001`). An upgrade, a cold start included, can be tried against production's data
without touching it.

## Consequences

- Production can hold bundles the repository does not have, until they are pulled.
- Every console write is in production only; `deploy` and the migrations are what a release
  carries.
