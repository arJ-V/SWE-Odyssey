# ADR 0019: Every parameter has one owner of its value, and lives under its service's path

Status: accepted (2026-10)

## Context

SSM parameters are the cheapest configuration store we have, and in 2026 they multiplied: release
markers, rule-set versions, model versions, thresholds, the names of tables a job should use. They are
written by two kinds of writer: the stack that creates them, and a pipeline that runs after the stack
(a release, a key rotation). When both write the same parameter, the
value depends on who wrote last, and a plan says nothing useful about it.

`param/v2.0` (`modules/param/v2.0/main.tf`) answered one case: the stack creates the parameter with a
placeholder, ignores its value afterwards, and the writer owns it. Service after service used it for
values that no process writes at all, so a parameter could hold its placeholder for weeks before
anyone noticed that its reader was falling back to a default.

## Decision

- **Every parameter has exactly one owner of its value**, and the choice of module says which:
  - **the writer** (a release job, a rotation job, a model-release pipeline): `modules/param/v2.0`. The
    stack creates the parameter and grants `ssm:PutParameter` on it to exactly one role, the writer's.
    The value never appears in a plan.
  - **the repository**: `modules/param/v2.1` for a single value, `modules/ssm-tree/v1.0` for a set an
    application loads in one call. The value is in the code (a setting, a module output, another
    stack's output) and every apply sets it. No role is granted `ssm:PutParameter` on it.
- **No parameter has two owners.** A parameter the repository owns is never also written by a job or by
  hand; one a writer owns is never given a value in code after creation. Moving a parameter from one
  owner to the other is a reviewed change that moves the value with it, as the README of
  `modules/param/v2.1` describes ("Moving a caller from v2.0").
- **Names are `/tp/<env>/<service>/<purpose>`**, lowercase words joined by hyphens, levels separated by
  `/`. `SSM-NAME-001` (`policies/ssm.rego`) fails a parameter outside its stack's
  `/tp/<env>/<service>/` prefix or with a malformed part. Grants on parameters are written on that
  prefix or on a tree's path, so a parameter elsewhere is unreadable to its service's roles or readable
  by another's.
- **Classes apply** (ADR 0011). A confidential or restricted value is a SecureString (`SSM-SEC-001`).
  `param/v2.1` and `ssm-tree/v1.0` take `data_class` and set the type; `param/v2.0` takes no class and
  is used only for values that are `internal` or `public` (versions, names, thresholds).
- **Secrets are not parameters of this repository.** A credential's value never belongs in code, and a
  writer-owned parameter whose writer is the secret's owner is still a parameter this repository
  creates with a placeholder. Secrets live with the system that owns them and are read by name.
- **A tree's values share a class.** Values of different classes are different trees.

## Consequences

- A reader of a parameter knows from the module call who changes it. For a writer-owned value, the
  writer's job history is the change log; for a repository-owned value, the repository's history is.
- Placeholders end: a value nothing writes is in the code. Services that started on `param/v2.0` for
  such values move to `v2.1` or a tree when they next change the parameter.
- A plan of a stack with repository-owned parameters shows every value change, and an apply puts back
  a value changed anywhere else. That is the point; nobody tunes a repository-owned value by hand.
- The release marker (ADR 0015) and every rule-set or model version written by a release job stay on
  `param/v2.0`.

## Alternatives considered

- **One parameter module with an `owner` input** (`stack` or `writer`). Rejected: a module cannot switch
  `ignore_changes` on an input, so it would be two resources behind a count, with addresses that change
  when the owner does.
- **Configuration files in a bucket.** Rejected: parameters already give history, per-value grants and a
  type, and every runtime we use reads them.
