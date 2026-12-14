# 2025-01-21: A provider upgrade that no stack could initialise

| Severity | Duration | Services affected | Owning team | Commander |
|---|---|---|---|---|
| deploys stopped (no customer impact) | 4 h 35 min | every stack | team-platform | platform on-call |

## Summary

The AWS provider was upgraded for every stack in one change: the version in each `terraform.tf` and each
stack's `.terraform.lock.hcl`. The new lock files had been generated on a laptop and carried only that
laptop's platform hashes, so on the workstation image `tofu init -lockfile=readonly` refused every
stack. Reverting the change did not help: the image's provider mirror had been rebuilt the day before
with only the new version, so the old lock files named a version the image no longer had. For four and a
half hours no stack could be planned or applied anywhere. A rebuilt image with both versions and
regenerated lock files ended it.

## Impact

- No `planectl plan`, `apply` or `verify --all` worked from 09:55 to 14:30. Eleven changes waited,
  among them a tier 1 fix to payments' worker role, which shipped at 14:50 instead of 10:30.
- Nothing in the account changed during the incident; nothing was lost.
- After the fix, the first deploy applied in-place updates that came from the new version's defaults in
  six stacks, in dev and then in prod, without anyone reading those plans. They were harmless, but that
  was luck, not review (see "What went wrong").

## Timeline (UTC)

- **01-20 16:00** The workstation image is rebuilt for an unrelated reason. Its provider mirror is
  regenerated from the provider versions pinned in the image build, which had already been raised to the
  new version in preparation. The old version is gone from the mirror. Nothing uses the image's new
  build until the next morning.
- **01-21 09:30** The upgrade change merges: `required_providers` raised in every `terraform.tf`, lock
  files replaced. The review ran `planectl verify --static`, which does not run `tofu init`.
- **01-21 09:55** The deploy fails at the first stack: the lock file has no checksum for the image's
  platform. Every later stack fails the same way.
- **01-21 10:10** Platform on-call is paged by the payments team, whose fix is waiting. Commander:
  platform on-call.
- **01-21 10:25** The upgrade change is reverted. The deploy now fails differently: the old version named
  in the old lock files is not in the mirror.
- **01-21 10:40** The commander decides against hand-editing lock files in the incident; the fix is a
  rebuilt image with both versions in its mirror, and lock files regenerated for every platform in use.
- **01-21 12:55** New image published. The revert of the revert is prepared with lock files that carry
  hashes for both the image's platform and laptops.
- **01-21 13:40** `planectl verify --all` on the new image: every stack initialises; six stacks plan
  in-place updates.
- **01-21 14:30** Deploy completes. All clear. The payments fix ships at 14:50.

## What went wrong

- **The lock files carried one platform's hashes.** `tofu providers lock` hashes the platforms it is
  asked for; run without `-platform`, it records only the machine it runs on. `-lockfile=readonly`
  (`planectl/tofu.py`) then refuses anything else, which is what it is for.
- **The mirror and the code moved separately, and the mirror moved first.** The image build pinned the
  provider versions it mirrors independently of the stacks' pins. Rebuilding it the day before the
  upgrade removed the version every stack was still locked to, so the change and its revert both failed.
- **The review checked nothing that initialises a stack.** `verify --static` reads the repository only.
- **Nobody read the plans of the upgrade.** A provider upgrade changes how every resource is read and
  planned. Six stacks showed in-place updates after it, and the deploy applied them in dev and in prod
  on the same day without anyone looking, because a provider upgrade "changes no code".

## What went right

- `-lockfile=readonly` and the offline mirror did exactly what they are for: no stack ran with a
  provider nobody had pinned, and nothing was downloaded from the network in the middle of an incident.
- The revert was quick, and its failure was understood within 15 minutes, which kept the incident room
  from trying more reverts.

## Follow-ups

| Follow-up | State | Where |
|---|---|---|
| The provider mirror holds the old and the new version until every stack has moved | done | `docs/runbooks/provider-upgrades.md` |
| Lock files carry hashes for every platform that runs planectl | done | `docs/runbooks/provider-upgrades.md` |
| A provider upgrade's review includes `verify --all` on the image that will deploy it, and every non-empty plan is read | done | `docs/runbooks/provider-upgrades.md`, `docs/runbooks/reviews.md` |
| The version pins are part of `terraform.tf` and the lock file of every stack, changed in one change | done | every `stacks/<env>/<service>/terraform.tf` |
| A blocked deploy has one owner and a revert-first rule | done | `docs/runbooks/deploy-blocked.md` |
