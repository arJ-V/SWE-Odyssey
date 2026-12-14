# ADR 0010: Three tags carry cost and ownership; nothing else is billed by tag

Status: accepted (2025-07)

## Context

ADR 0002 made the catalog the source of every resource's `env`, `service` and `owner` tags. A year on,
finance started allocating the AWS bill to teams, and three things went wrong in the first quarter:

- Teams added their own cost tags by hand (`cost-center`, `project`, `billing`), with values that
  drifted from the catalog's owner. A service that changed teams was billed to the old team for months,
  because the hand-written tag was not where anyone looked.
- Some resources had no owner tag at all: everything the bootstrap deploy component creates
  (`tp-tfstate`, `tp-tflock`, `tp-apply-journal`), and anything made before the catalog existed.
  Finance's report put them in an "unallocated" bucket that grew every month.
- The `service` tag was used as a cost key and as a routing key for alerts at the same time, and a
  rename of a service to make the bill read better also changed every alert's route.

The question was whether to add a fourth, dedicated cost tag, or to bill by the tags we already have.

## Decision

- **Cost is allocated by `owner`, then `service`, then `env`**, the three tags the context module
  (`modules/context/v1.0/main.tf`) computes from `catalog/services.yaml`. Finance's cost report reads
  these three and no other.
- **No stack writes a cost tag of its own.** A team that needs a finer split asks for a new service in
  the catalog, not a tag. The tag set stays what `TAG-001` and `TAG-002` (`policies/tags.rego`) check, and
  a hand-written `owner` that disagrees with the catalog fails `TAG-002` whatever its purpose.
- **The `data-class` tag is not a cost tag.** It says how a store is protected (ADR 0011) and is set by
  the modules that take a class; finance's report ignores it.
- **The catalog's owner is the bill's owner.** Changing a service's `owner` in `catalog/services.yaml`
  moves the service's cost to the new team from the next apply of each of its stacks: every resource's
  `owner` tag changes in place. The change is reviewed by both teams (`docs/runbooks/catalog-changes.md`).
- **What the bootstrap component makes is the platform's.** The state bucket, the lock table, the apply
  journal and the deploy events queue are created by `deploy/components/bootstrap.py` and
  `deploy/components/stacks.py`, not by OpenTofu, and are billed to `team-platform` by finance's
  report, which matches their names (`tp-tfstate`, `tp-tflock`, `tp-apply-journal`, `tp-deploy-events`).
- **Service names are stable.** The `service` tag routes alerts (`docs/runbooks/incident-response.md`)
  and names every v2 resource (`tp-<env>-<service>-<purpose>`), so a service is never renamed to change
  how a bill reads: renaming it recreates every named resource it owns.

## Consequences

- Every planned resource that takes tags has the three tags, or the plan fails `TAG-001`; the values
  match the stack and the catalog, or it fails `TAG-002`. Because the policy gate judges only what a
  plan creates or updates (`policies/README.md`), a resource nobody has applied since the rule arrived
  keeps whatever tags it had until its next change.
- A team's cost moves when the catalog says so, without anyone editing a stack. The first apply after
  an owner change shows an in-place tag update on every resource of the service; that plan is expected
  and is read like any other.
- A service that wants to know what one feature costs uses its own metrics, not tags. Finance's report
  stays three columns wide.
- Tier is not a tag. It decides who is paged (ADR 0017) and is read from the catalog by the gate
  (`policies/lib/catalog.rego`), never from a resource.

## Alternatives considered

- **A dedicated `cost-center` tag**, set in the catalog and added by the context module. Rejected:
  finance's cost centres map one to one onto owning teams today, and a second key that must agree with
  the first is the drift we were fixing.
- **Tagging by account instead** (one account per team). Out of scope for this repository; the platform
  runs in one account (`docs/architecture.md`, "The account").
