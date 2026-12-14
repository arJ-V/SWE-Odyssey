# Runbook: changing the catalog

Last reviewed: 2026-06

`catalog/services.yaml` and `catalog/environments.yaml` are read by everything: planectl (which stacks
exist, in what order, which environments are protected), the context module in every stack
(`modules/context/v1.0`: tags and names), and the policy gate (owner, tier, protection). ADR 0002 says
why. A broken catalog stops every deploy (`docs/postmortems/2026-05-13-catalog-typo-blocked-deploys.md`).

## Rules

1. **One service per change.** A change to one service's entry makes that service's stacks affected; a
   change to `catalog/environments.yaml` makes every stack affected (`docs/runbooks/apply.md`). Keeping
   changes to one entry keeps the plans that follow readable and the revert small.
2. **Run `bin/planectl verify --static` before review.** `H2-catalog` (`gate/rules/h2_catalog.py`) parses
   both files and checks every entry: an owner that is a `team-<name>`, a numeric tier, a non-empty
   environment list naming known environments, and a `stack.yaml` for every stack that agrees with its
   directory and the catalog. It needs no AWS and takes seconds.
3. **Quote free text.** `description` is free text in a file that is not: a colon followed by a space, a
   leading `-`, `#` or `&` changes what YAML reads. Quote any description that contains punctuation.
4. **Owner changes are reviewed by both teams.** The new owner is the bill's owner (ADR 0010) and the
   pager's. The first apply after the change updates the `owner` tag of every resource of the service in
   place; those plans are expected and are read like any other.
5. **Tier changes follow ADR 0017.** Raising a tier is an ordinary change; lowering one is reviewed by
   team-platform and the owning team's manager. A raise to tier 1 or 0 brings `SQS-DLQ-001` to the
   service's queues at their next change: plan for it.
6. **A service is added before its stacks**, in the same change or an earlier one
   (`docs/runbooks/new-service.md`). A stack whose service or environment the catalog does not list fails
   its plan in the context module, and `H2-catalog` reports it.
7. **A service is never renamed.** Its name is in every v2 resource name it owns
   (`tp-<env>-<service>-<purpose>`) and in its `service` tags; renaming it recreates its resources. A
   service that changes purpose keeps its name and changes its description.
8. **Removing a service from an environment's list comes last.** First its stacks in that environment are
   emptied and removed in their own changes (`docs/runbooks/deleting-resources.md`); then the catalog
   entry stops listing the environment.
9. **The environments file is the platform team's.** Changes to `catalog/environments.yaml` (order,
   protection) are reviewed by team-platform and make every stack affected; they are not merged during a
   release (`docs/runbooks/releases.md`).
10. **Comments stay.** The header comments of both files are the short version of this runbook for
    someone who opens the file without reading it. Keep them true when you change what they describe.

## What the catalog is not

- Not a cost tag registry: the three tags come from it, nothing else does (ADR 0010).
- Not a place for configuration of a service. Settings live in each stack's `stack.yaml` (ADR 0004).
- Not a list of people. Owners are teams.
