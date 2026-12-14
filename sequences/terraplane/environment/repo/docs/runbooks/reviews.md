# Runbook: change reviews

Last reviewed: 2026-06

Every change to this repository is reviewed before it merges, and every merge deploys
(`docs/runbooks/apply.md`). The gate (`bin/planectl verify`) checks what can be checked mechanically; a
review checks what the change means. These rules say what a review must contain and who approves what.

## Rules

1. **The pipeline runs `bin/planectl verify --static` on every change**, whatever it touches. It needs no
   AWS and takes seconds; a filter that skipped it for some paths is how a catalog typo reached every
   deploy (`docs/postmortems/2026-05-13-catalog-typo-blocked-deploys.md`).
2. **A change to a stack shows its plans.** `bin/planectl verify` plans every stack the change affects;
   the review contains the summary line of each and the full plan of each stack whose plan is not empty,
   in every environment. Code without its plan is not reviewable: the 2024 key incident was a code diff
   that looked like a rename (`docs/postmortems/2024-02-20-audit-key-scheduled-for-deletion.md`).
3. **Every line of every plan is explained.** Creates and updates the change intends are named in its
   description; destroys are named with their reason (`docs/runbooks/deleting-resources.md`). An
   unexplained line blocks the merge until someone explains it.
4. **The owning team approves its stacks.** The owner is the catalog's (`catalog/services.yaml`). A
   change to several services' stacks needs each owner.
5. **Readers approve changes to the outputs they read** (ADR 0014), and owners approve grants to their
   resources made in other stacks (ADR 0018, `docs/runbooks/iam-grants.md`).
6. **team-platform approves the shared parts**: `planectl/`, `gate/`, `bin/`, `deploy/`, `policies/`,
   `modules/`, `catalog/environments.yaml`, the provider and OpenTofu pins, and every first use of a
   module or a kind of resource.
7. **Security approves** data classes lowered (ADR 0011), a new `restricted` store, trust policies of a
   new kind, and anything in a waiver that deletes a store of confidential or restricted data.
8. **A waiver is approved by the owning team in the review that shows the plan it waives**
   (`docs/runbooks/waivers.md`). Its author does not approve it.
9. **Generated files are checked, not trusted.** `modules/registry.lock` entries come from
   `bin/planectl module publish`, lock files from OpenTofu (`docs/runbooks/provider-upgrades.md`); the
   review checks that the right versions changed, and `verify` checks the hashes.
10. **Reports are not attached as evidence of state.** A review links plans, not outputs of
    `planectl inventory` or `drift`; those describe the account on one day and do not belong in the
    repository or its reviews' permanent record (`docs/runbooks/planectl-commands.md`).

## Who approves what

| Change | Approved by |
|---|---|
| A service's stacks, settings, waivers | the owning team |
| A service's catalog entry | the owning team; both teams for an owner change; team-platform for a lower tier |
| An output other stacks read | the owning team and each reader's team |
| A grant to another service's resource | the reader's team and the resource owner's team |
| Modules, policies, planectl, gate, deploy, pins | team-platform |
| Data classes lowered, restricted stores, new kinds of trust | the owning team and team-security |
| Docs: ADRs | team-platform and the teams the decision binds |
| Docs: runbooks, service pages, postmortems | the owning team (`docs/runbooks/postmortems.md` for postmortems) |

## What a review is not

- Not a re-run of the gate. If `verify` passes, the reviewer reads meaning, not syntax.
- Not optional in an incident. It is shorter (`docs/runbooks/incident-response.md`, rule 5).
