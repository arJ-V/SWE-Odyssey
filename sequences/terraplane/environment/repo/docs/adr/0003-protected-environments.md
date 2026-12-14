# ADR 0003: Protected environments refuse destroys without a written waiver

Status: accepted (2024-05)

## Context

Most of our outages that started in infrastructure code were a resource recreated by an innocent
looking change: a renamed bucket, a queue whose name moved, a table re-created because a key
attribute changed. In prod, a recreated queue loses its messages and a recreated bucket fails half
way because it is not empty.

## Decision

- An environment with `protected: true` in `catalog/environments.yaml` (today: `prod`) refuses any
  plan that deletes or replaces a resource, unless a waiver covers exactly that resource address and
  that action list.
- Waivers live in `waivers/<env>/<service>.yaml` with an id, the addresses, the actions, the reason and
  who approved it (`docs/runbooks/waivers.md`). Every `planectl verify` lists the standing waivers.
- Forgetting a resource with a `removed` block is not a destroy: the object stays.
- Unprotected environments are not checked at all, and are applied first, so that changes meet
  `dev` before `prod`.

## Consequences

`planectl apply` stops before applying a protected stack whose plan has an unwaived delete or
replacement, and prints what forces it (rule `H3-no-destroy`); `planectl verify-no-destroy <stack>`
runs the same check alone. In an unprotected environment the same plan is applied as planned.
