# Glossary

The words this repository's docs, tools and reviews use, with where each is defined. When a term here
and a definition in an ADR or a runbook disagree, the ADR or runbook wins and this page is fixed.

**ADR.** An architecture decision record in `docs/adr/`: a house rule, why we have it, and what follows
from it. Numbered in the order they were proposed. An ADR made because of an incident names the
postmortem in its status line.

**Affected stack.** A stack that a change can alter, and that `planectl apply --affected` and
`planectl verify` therefore plan: a file in its directory changed, a module version it calls changed, its
service's catalog entry or waiver file changed, a stack it reads is affected, or a pending migration
names it. A change under `planectl/`, `gate/`, `bin/`, `policies/` or to `catalog/environments.yaml`
affects every stack. Defined in `docs/runbooks/apply.md` and `planectl/stacks.py`.

**`after`.** The list in a stack's `stack.yaml` of the stacks, in the same environment, whose outputs it
reads. planectl applies a stack after the stacks it lists. ADR 0004.

**Apply.** `bin/planectl apply <stack> --approve`: plan, policy gate, no-destroy gate (in a protected
environment), then apply the plan just made, never a second one. `docs/runbooks/apply.md`.

**Apply journal.** The SQS queue `tp-apply-journal`. Every apply sends one event to it: the stack, what
changed, the resulting ids. The deploy role may only send to it; security reads it. `planectl/journal.py`.

**Apply layer.** A set of stacks of one environment that can be applied together because none reads
another. The platform stack is the first layer of every environment. `bin/planectl graph` prints each
stack's layer.

**Bootstrap.** The deploy component that creates what OpenTofu needs before any stack can run: the state
bucket, the lock table, the apply journal. `deploy/components/bootstrap.py`.

**Catalog.** `catalog/services.yaml` (owner, tier, environments, description of every service) and
`catalog/environments.yaml` (environments in rollout order, and whether each is protected). The source
of tags, names, apply order and protection. ADR 0002, `docs/runbooks/catalog-changes.md`.

**Context module.** `modules/context/v1.0`, called by every stack as `module "ctx"`. Reads the catalog
and returns the tags (`env`, `service`, `owner`) and the name prefix (`tp-<env>-<service>`). ADR 0002.

**Data class.** One of `public`, `internal`, `confidential`, `restricted`, carried by a store's
`data-class` tag. Decides how the store is protected. ADR 0011, `policies/README.md`.

**Dead-letter queue (DLQ).** The queue a message moves to after its consumer has failed on it a set
number of times. Required for queues of paged services (`SQS-DLQ-001`). v2 name: `<queue>-dlq`.

**Deploy.** `python3 deploy/deploy.py`: the components in order (bootstrap, stacks, release). `--component
stacks` runs pending migrations and applies the affected stacks. `README.md`.

**Deploy events.** The SQS queue `tp-deploy-events`, created once, after an environment's first full
deploy, for chat-ops notifications. `deploy/components/stacks.py`.

**Deprecated.** A module version whose lock entry has `status: deprecated`: callers warn on every
verify, and no stack starts calling it. ADR 0013.

**Drift.** An attribute whose running value differs from what a stack's code and state say. `bin/planectl
drift` reports drift on attributes the stack's modules manage. `docs/runbooks/planectl-commands.md`.

**Environment.** One of the names in `catalog/environments.yaml`. Environments share one account and are
separated by name, tags and state. `docs/architecture.md`.

**Gate.** `bin/planectl verify`: the static rules (`gate/rules/`, rules `H1` to `H5`), then for each
affected stack a plan, the policy gate and the no-destroy gate, and the state checks. Any `FAIL` exits 1.

**House module.** A published module version under `modules/<name>/<version>/`. Stacks compose house
modules and declare nothing else. ADR 0001.

**Incident commander.** The one person who runs an incident: decides who does what, keeps the timeline,
ends it. Not the person typing fixes. ADR 0016, `docs/runbooks/incident-response.md`.

**Live tuning.** The few settings of running resources that on-call may change during an incident
without a code change, and the rules for them. Defined only in `docs/runbooks/apply.md`, "Live tuning".

**Lock (state lock).** An entry in the DynamoDB table `tp-tflock` that says a run is using a state
object. planectl waits up to 60 seconds for one. `docs/runbooks/state-locks.md`.

**Migration.** A file `migrations/<NNNN>_<name>.hcl` with ordered state operations, the only way to
change state other than an apply. Run by `planectl migrate`, recorded in `_migrations/history.json`.
ADR 0006, `docs/runbooks/state-operations.md`.

**`moved` block.** An OpenTofu block telling a plan that an object changed address, so it is kept
instead of destroyed and created. Allowed in stacks (ADR 0001).

**Name prefix.** `tp-<env>-<service>`, from the context module; every v2 name starts with it.
`docs/conventions/naming.md`.

**No-destroy gate.** In a protected environment, a plan that deletes or replaces anything is refused
unless a waiver covers exactly that address and action list. Rule `H3-no-destroy`. ADR 0003.

**Output (interface).** A stack's `output` block. When another stack reads it, it is an interface,
changed like a public API. ADR 0014.

**Paged.** Tier 0 or tier 1: owners paged at any hour. Defined once for the gate in
`policies/lib/catalog.rego`. ADR 0017.

**planectl.** The house tool, `bin/planectl`, wrapping OpenTofu and conftest. `planectl --help` lists the
commands; the report commands are in `docs/runbooks/planectl-commands.md`.

**Policy gate.** The Rego rules in `policies/`, run by conftest on every plan's JSON, each with an id
(`TAG-001`, `S3-PAB-001`, ...) and tests. ADR 0005, `policies/README.md`.

**Postmortem.** The written account of an incident, in `docs/postmortems/`. Blameless, names no one,
records history and not configuration. ADR 0016, `docs/runbooks/postmortems.md`.

**Protected environment.** An environment with `protected: true` in `catalog/environments.yaml`. Its
plans may not delete or replace without a waiver. ADR 0003.

**Provenance.** The record, per stack, of every state object version planectl wrote:
`_planectl/provenance/<env>/<service>.json` in the state bucket. `planectl verify` reports versions
written any other way. ADR 0006.

**Published.** A module version with an entry (name, version, hash, status) in `modules/registry.lock`,
written by `bin/planectl module publish`. Published directories never change. ADR 0001.

**Purpose.** What a v2 module call's resource is for (`events`, `ledger`, `worker`); the last part of its
name. v2 modules take a purpose, never a name. ADR 0007.

**Reader.** A stack that reads another stack's outputs through `modules/remote/v1.0`.
`bin/planectl graph --readers <stack>` lists them. ADR 0014.

**Release.** One deploy over every environment in catalog order, ending with the release markers.
`docs/runbooks/releases.md`.

**Release marker.** `/tp/<env>/platform/release`: the release the environment was last fully deployed
from, written by the release pipeline only. ADR 0015.

**Release window.** From a release's first apply until its last marker is written. Scheduled whole-
account runs and catalog, pin and provider changes wait outside it. `docs/runbooks/releases.md`.

**`removed` block.** An OpenTofu block that takes an object out of a stack's state and leaves it
running. Not a destroy (ADR 0003).

**Settings.** The `settings` map in a stack's `stack.yaml`: the values that differ between environments,
passed to the stack as `var.settings`. `main.tf` reads environment-specific values only from here.
ADR 0004.

**Stack.** The infrastructure of one service in one environment: `stacks/<env>/<service>/` with
`main.tf`, `terraform.tf`, `stack.yaml` and `.terraform.lock.hcl`. Named `<env>/<service>`.

**State object.** The OpenTofu state of a stack, an object in the versioned bucket `tp-tfstate`, at the
key planectl computes for the stack (ADR 0004). `bin/planectl list` shows each stack's.

**tfwrap.** `tools/legacy/tfwrap.sh`, the wrapper that applied stacks before planectl. No policy gate, no
protection, no journal. Kept only for an old CI image.

**Tier.** A service's `tier` in the catalog: 0 platform, 1 money or security, 2 product. Decides paging
and the dead-letter queue rule. ADR 0017.

**Waiver.** A written exception to the no-destroy gate, in `waivers/<env>/<service>.yaml`: id,
addresses, actions, reason, approver, optionally `expires`. `docs/runbooks/waivers.md`, ADR 0012.

**Workstation image.** The container image planectl runs in, with OpenTofu, conftest and the provider
mirror. Providers come from its mirror only. `docs/runbooks/provider-upgrades.md`.
