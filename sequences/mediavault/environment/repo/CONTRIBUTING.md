# Contributing

How a change gets into mediavault. The house rules are the ADRs in `docs/adr/`; this page is the
order of work and what a reviewer looks for.

## Before you write code

- Read the ADRs the change touches. A change that needs a rule to bend gets a new ADR (the next free
  number after the highest in `docs/adr/`), not an exception in code.
- A change to stored data starts from what is stored (docs/runbooks/release-steps.md).

## The change

- **Kinds come from `profiles/`** (ADR 0001); code never names one. **Keys** are built and parsed only
  in `common/keys.py` (ADR 0002). **States** change only through `transition()` (ADR 0003). **Table
  writes** live in `common/`. **Roles** get the object permission and the key grant together
  (ADR 0006, ADR 0010). **Machines** carry pointers (ADR 0005).
- A new consumer of assets lists files from the registry and the record, applies `HIDDEN`, and keeps
  no copy of the record (ADR 0026). If the portal, export, shares or search should show it too, change
  them in the same change; their agreement tests will say so if you do not.
- A change to stored data is a release step in `deploy/releases/` (ADR 0011,
  docs/runbooks/release-steps.md). It reads what is there, is safe to run again, and says what it did.
- A route change raises `REVISION` (or `PORTAL_REVISION`) and updates `docs/api-reference/` and the
  API's narrative document in the same commit (ADR 0008, ADR 0021).
- New operator actions take a tenant (ADR 0023) and are listed in the function's runbook with their
  payload.
- Docs describe the system, not a customer. No tenant id, contract wording or figure from production
  goes into the repository; examples use development tenants (`t-dev...`) and made-up values.

## Checks

```sh
bin/mvctl verify                       # the house rules (the gate); must pass
python3 -m unittest discover tests     # unit tests, in process, on fakes (ADR 0025)
python3 deploy/deploy.py --all         # on your development environment, then try it on a t-dev tenant
```

A feature's `tests/<feature>/test_component.py` compares its component, role, runbook and code; when
it fails, fix whichever of them is wrong rather than the test. New code that makes an AWS call the
fakes do not know gets the call in the fakes, with its refusals (ADR 0025).

## Review

The reviewer reads the change against the ADRs it touches, runs the checks, and asks:

- Does any code name a kind, build a key, write `state`, or write a table outside the place the ADRs
  name?
- Does every role hold exactly what its code calls?
- Does every consumer of an asset still agree with the portal on what is shown and which files exist?
- Is anything stored changed outside a release step?
- Do the runbooks and `docs/api-reference/` still describe what the code does?

## After it ships

`python3 deploy/deploy.py` ships it; the acceptance checks that run after a deployment compare the
code running in the functions with what the repository packages. Add a line under "Unreleased" in
`CHANGELOG.md` for anything a customer or an operator would notice.
