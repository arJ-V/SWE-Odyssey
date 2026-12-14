# ADR 0023: What a service needs from the platform

Status: accepted (2026-08). Changelog at the end. Extends ADR 0014.

## Context

ADR 0014 says the platform issues our identity and that we cannot create users or ACLs. It does not
say how we know, before a release, that the identity may do what a new service will ask of it.
When the platform moved the schema registry to per-subject permissions
(docs/postmortems/2026-05-12-registry-acl-change.md), we found out from a failed rehearsal; a Kafka
grant that is narrower than a new consumer needs fails the same way, at start, in the deployed
environment.

## Decision

1. **Every process runs as the team's identity.** Processes do not have identities of their own;
   `SY_CREDENTIALS` (or the variables, ADR 0014) is the same for all of them. What a service needs
   is therefore a question about the team's grants, asked per service.
2. **What a service needs is derived, not written down.** `kafkax.ServiceNeeds` reads a service's
   entry of `deploy/services.yaml` and lists:
   - `READ` on every topic it consumes and on its group;
   - `WRITE` on its dead-letter topic, when it has `dlq: true`;
   - `READ` on every registered dead-letter topic, for a service whose topics come from
     `deploy/dlq.yaml` (sy-audit);
   - nothing, for a service without a group (sy-api, which reads Postgres only).
   Producing anywhere else is done by tools (`streamctl produce` in a sandbox, `dlq redrive`),
   whose needs follow the same rule for the topic they write.
3. **The check uses the authorizer's rules.** `kafkax.Missing` compares the needs with the ACLs the
   cluster holds (`kafkax.DescribeGrants`) as the broker would decide: a matching DENY wins over
   any ALLOW; `ALL` covers every operation; `READ`, `WRITE`, `DELETE` and `ALTER` imply `DESCRIBE`;
   `User:*` and the literal resource name `*` match everyone and everything; a `PREFIXED` pattern
   matches names that start with it; only the host `*` counts. `kafkax.CheckService` does all of it
   for one service and returns what is missing, each with the reason.
4. **Before a release adds a service, a consumed topic or a dead-letter topic,** check that nothing
   is missing (docs/runbooks/access-denied.md says how). If something is, ask the platform for
   the grant and wait for it: a release does not ship ahead of its grants, and nobody works around
   a missing grant by running a process under another identity.
5. **Sandboxes need nothing extra.** A sandbox's names are the production names with a prefix
   (ADR 0006); the platform grants the team's patterns so that they cover both. A sandbox that
   works and a deployed environment that does not is therefore a grant on the literal name that
   should have been a pattern: report it to the platform.
6. **The registry is separate.** Registry permissions (read a schema by id, register under a
   subject, set a subject's compatibility) are not Kafka ACLs and `kafkax` does not check them;
   `streamctl doctor --only registry` and the release rehearsal do.

## Consequences

- A new consumer's access is reviewed from its service entry, with no list to keep in step.
- Describing ACLs needs `DESCRIBE` on the cluster; where the identity lacks it, `DescribeGrants`
  fails with the broker's authorization error and the check cannot say more than that.

## Changelog

- 2026-08: first version.
