# ADR 0014: Identities and access

Status: accepted (2025-09).

## Decision

- The platform issues our identity: Kafka and the schema registry with SASL/SCRAM and HTTP basic
  auth, Postgres with a password file. Processes and tools read it from the environment or from
  the credentials file `SY_CREDENTIALS` points at (`pkg/kafkax`, `pkg/pg`); nothing stores a
  password in the repository or passes one on a command line.
- Our identity may create, alter and delete topics, move and delete consumer groups, register
  schemas and set a subject's compatibility, and create databases (sandboxes). It is not a cluster
  administrator: it cannot create users or ACLs.
- **Never run a production consumer group from a workstation.** Work in progress runs in a
  sandbox (ADR 0006). A production group's offsets move only through a release (ADR 0005).
- `rpk` works with the same identity (`/etc/profile.d/20-rpk.sh`).
