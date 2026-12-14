# Runbook: access denied (Kafka, the registry, Postgres)

Our identity is issued by the platform (ADR 0014) and shared by every process and tool (ADR
0023). We cannot grant ourselves anything; we can tell exactly what was refused, and ask for it.
Background: docs/postmortems/2026-05-12-registry-acl-change.md.

## First: is it a permission at all?

| Seen | Means | Not to be confused with |
|---|---|---|
| registry `(HTTP 401, ...)` | the registry did not accept the credentials | |
| registry `(HTTP 403, ...)` | the credentials are fine; this identity may not do this to this subject | `(HTTP 409, ...)` and `is not FULL-compatible with`: the contract is refused, a schema problem (docs/runbooks/schema-change.md) |
| Kafka `SASL_AUTHENTICATION_FAILED` | wrong user or password, or a user that no longer exists | |
| Kafka `TOPIC_AUTHORIZATION_FAILED`, `GROUP_AUTHORIZATION_FAILED`, `CLUSTER_AUTHORIZATION_FAILED` | an ACL is missing or a DENY matches | `UNKNOWN_TOPIC_OR_PARTITION`: the topic does not exist (in this namespace?) |
| Postgres `28P01` (password authentication failed) | wrong credentials | |
| Postgres `42501` (permission denied for ...) | the role may not do this | `42P01` (relation does not exist): wrong database or a missing migration |

A registry refusal during deploy reads `check-schemas: <subject>: ...: registry: <message> (HTTP
<status>, code <code>)`: look at the status before the message.

## Which identity, where

```
bin/streamctl doctor --only identity       # the user, the registry user, the namespace
bin/streamctl doctor --only registry,database
env | grep -E '^(SY_NAMESPACE|PGDATABASE|SY_CREDENTIALS)='
```

A shell pointed at a sandbox uses the same identity on sandbox names (`sbxN.*`, `sy_sbx_N`). A
refusal in a sandbox and not in production (or the reverse) is a grant on literal names that
should cover both (ADR 0023, point 5).

## Kafka: what the service needs and what the cluster grants

What a service needs follows from its entry in `deploy/services.yaml` (`kafkax.ServiceNeeds`):
`READ` on each topic it consumes and on its group, `WRITE` on `dlq.<group>` if it has `dlq: true`;
sy-audit reads every topic of `deploy/dlq.yaml`; sy-api needs nothing of Kafka. Tools need what
they do: `READ` and `DESCRIBE` to inspect, `WRITE` on a topic to produce or redrive to it.

What the cluster grants:

```
rpk security acl list
```

Read the list with the authorizer's rules (ADR 0023, point 3): a matching DENY wins; `ALL` covers
every operation; `READ` and `WRITE` imply `DESCRIBE`; `User:*` and the literal name `*` match
everything; a `PREFIXED` pattern matches names that start with it. `kafkax.CheckService` applies
the same rules to one service's needs; its tests (`pkg/kafkax/acl_test.go`) show how each rule
decides. `bin/streamctl doctor --only identity` runs it for every service with your identity (the
one a process you start runs as) and prints the first grant missing. Listing ACLs needs `DESCRIBE`
on the cluster; if `rpk` and doctor are refused that too, say so to the platform team and give them
the needs.

## The registry

Consumers only read schemas by id. Deploy's `schemas` component also reads versions and levels,
registers missing versions and, in a sandbox, sets `sbxN.<subject>`'s level from production's:
a rehearsal needs write on the sandbox's subjects. `bin/streamctl schemas show <subject>
--versions` is a read with the identity; `doctor --only registry` reads every owned subject.

## Asking for it

Write to the platform team with: the identity (user name only), the operation, the resource
(topic, group, subject or database) and whether a pattern would serve, the exact error, and the
release that needs it. Then wait. Do not run the work under another identity, do not borrow a
colleague's credentials file, and do not ship a release ahead of its grants (ADR 0023, point 4).
