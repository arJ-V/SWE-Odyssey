# Runbook: upgrading OpenTofu or the AWS provider

Last reviewed: 2026-02

Every stack pins OpenTofu (`required_version`) and the AWS provider (`required_providers`) in its
`terraform.tf`, and the provider's checksums in its `.terraform.lock.hcl`. planectl refuses an OpenTofu
other than the pinned one (`REQUIRED_VERSION` in `planectl/tofu.py`) and installs providers only from
the workstation image's filesystem mirror, checked against the lock file (`-lockfile=readonly`), never
from the network. An upgrade therefore touches three things that must agree: the stacks' pins, their
lock files, and the image. Why this runbook exists: `docs/postmortems/2025-01-21-provider-upgrade.md`.

## Rules

1. **One change upgrades every stack.** All `terraform.tf` files and all lock files move together, in one
   change, so that no deploy ever plans some stacks with one version and some with another. A stack added
   while an upgrade is in review copies the new pins (`docs/runbooks/new-service.md` says to copy them
   from an existing stack).
2. **The image moves first, and keeps both versions.** The mirror holds the old and the new version
   until the upgrade change has been applied everywhere; only a later image drops the old one. A revert
   of the upgrade must work on the image that is deployed.
3. **Lock files carry every platform that runs planectl**: the workstation image's and the laptops'.
   A lock file generated for one machine is refused on the others. All stacks' lock files are identical
   for the same pins; a difference between two is a mistake.
4. **`planectl` checks the OpenTofu version itself.** An OpenTofu upgrade is the same change as
   `REQUIRED_VERSION` in `planectl/tofu.py` and every `required_version`; planectl is in the list of
   paths that affect every stack (`docs/runbooks/apply.md`), so the change plans everything.
5. **The review runs `bin/planectl verify --all` on the image that will deploy it**, and attaches the
   summary. `verify --static` does not initialise any stack and proves nothing about an upgrade.
6. **Every non-empty plan is read.** A provider upgrade changes no code and can still change plans: new
   defaults, new attributes, normalisation of JSON. Each stack whose plan is not empty is explained in
   the review, stack by stack. A replacement in any environment stops the upgrade until it is understood;
   the upgrade is not a reason for a waiver.
7. **Dev first, as always.** The upgrade deploys like any change: dev, then prod. Nothing is applied
   to prod on the same deploy as an unexplained in-place change in dev.
8. **Module code is checked for deprecations.** A new provider can deprecate arguments house modules use.
   A module that must change for the new provider is a new module version (ADR 0001), released and moved
   to before or with the upgrade, never an edit of a published directory.
9. **No upgrade in a release window or a freeze** (`docs/runbooks/releases.md`).

## Who decides

The platform team decides when to upgrade, at least once a year and whenever a provider fix or a
security advisory needs it. Owning teams are told a week ahead, review the plans of their stacks in the
upgrade's review, and may ask for the upgrade to wait for a change of theirs that is in flight.

## What an upgrade does not do

- It does not move any stack to a new module version. Module moves are their owners' changes.
- It does not change any setting. A plan diff that an upgrade causes is explained, not "fixed" by
  changing a setting in the same change.
