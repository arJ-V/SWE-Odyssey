# Runbook: media

Last reviewed: 2026-09

For on-call of `team-content` and for anyone changing `stacks/<env>/media/`. What the service owns:
`docs/services/media.md`. How applies work: `docs/runbooks/apply.md`.

## Rules

1. **Originals are never modified.** The processor reads originals and writes renditions. A merchant
   who replaces a photo uploads a new asset. Nothing re-encodes, crops or strips an original in
   place, including "to save space".
2. **Two roles use the assets bucket, and both must keep working.** `tp-<env>-media-processor` reads
   originals, writes renditions and runs takedowns; `tp-<env>-media-delivery` reads both. A change to the
   bucket (its encryption, its policy, its versioning) is checked against both roles' grants in the
   review, and against the objects already in the bucket, not only new ones.
3. **Renditions are reproducible, originals are not.** Deleting renditions to recover from a bad
   profile set is allowed (the backfill remakes them). Deleting an original outside a takedown is an
   incident.
4. **Takedowns go through the processor's takedown mode.** It removes every object of the asset under
   both prefixes and marks the index item; nobody deletes an asset's objects by hand. In prod the bucket is versioned, so a takedown removes every
   version of the original when the request is a legal one (copyright, unlawful content), and only
   the current version otherwise, so a mistaken takedown can be reversed.
5. **The bucket is not renamed or replaced.** The CDN's origin, the merchant portal's pre-signed URLs
   and every key in the index point at it. Prod's no-destroy gate refuses the replacement; media does
   not ask for a waiver on it.
6. **No expiry in prod.** `assets_expire_days` is `null` in prod's `stack.yaml` and stays so. Dev's 14
   days is for test fixtures only.
7. **The profile parameter belongs to the release job.** `/tp/<env>/media/rendition-profiles` is
   written when a processor image with a new profile set ships. The stack ignores its value; nobody
   writes it by hand.
8. **Dev first, then prod, one `main.tf`.** Values that differ live in `stack.yaml` settings.
9. **The bucket's notifications are the stack's.** S3 keeps one notification configuration per bucket
   and `asset_notifications` writes all of it: a destination added in the console is removed by the
   next apply. A new consumer of upload events is a rule on EventBridge (the processor's deployment, or
   its own) or a destination in `asset_notifications`. The trigger role passes the processor role and
   nothing else.

## When you are paged

**Images missing on product pages.** Find the asset in the index (`tp-<env>-media-asset-index`): a
rendition `failed` points at the processor; `ready` with a missing object points at a deletion; no
item at all points at the merchant portal's upload. The delivery role reads only: an access error on
`GetObject` for objects that exist means the role's grant, or the objects' encryption, changed.

```sh
bin/planectl plan <env>/media                        # an empty plan: the grants are what the code says
bin/planectl tf <env>/media -- state show 'module.delivery.aws_iam_role_policy.this["serve"]'
bin/planectl tf <env>/media -- state show module.assets.aws_s3_bucket_server_side_encryption_configuration.this
```

**The processor fails on every asset.** Profile set first (did the parameter just change? does the
processor image know the set it names?), then the processor's grants (`assets`, `index`). A processor
that can read new originals and not old ones means the old objects were written under encryption the
role cannot use; the fix is a grant in code, never a re-upload of originals (rule 1).

**Uploads stay `pending`.** The index has the asset, no rendition has started. Check that the bucket
still sends to EventBridge (`state show module.asset_notifications.aws_s3_bucket_notification.this`,
and an empty plan), then the processor's rule and its runs in the processor's deployment, then the
trigger role's grants (`run`: `ecs:RunTask` on the processor's task definition, `iam:PassRole` on the
processor role). A rule that cannot pass the role fails every run with an access error on
`iam:PassRole`.

**Bucket size jumps.** In prod, look at non-current versions first: a profile-set backfill overwrites
every rendition and versioning keeps the previous ones. That is expected and is cleaned up by the
backfill's own cleanup step, which deletes non-current versions of renditions only.

**A merchant reports another merchant's image on their page.** Index item, not infrastructure:
`merchant_id` on the asset. Escalate to team-content's lead; do not delete anything until the cause
is known.

## Changes and who approves them

| Change | Approved by | Note |
|---|---|---|
| New table, topic, parameter or role | team-content | plan both environments in the review |
| Any grant on the assets bucket | team-content and security | rule 2 |
| Versioning or expiry in prod | team-content and legal | rules 4 and 6 |
| Takedowns in a role of their own | team-content and security | planned (see the service page) |
| Bucket replaced or renamed | not done | rule 5 |

## Reading the stack

```sh
bin/planectl list | grep media                       # dev/media and prod/media
bin/planectl plan prod/media                         # first line: the state object it uses
bin/planectl tf prod/media -- state list             # everything the stack manages
bin/planectl tf prod/media -- output assets_bucket
```

## Before you apply media in prod

- The same change was applied to dev, and an upload in dev produced every rendition of the current
  profile set after it.
- The plan was read by a second person when it touches the assets bucket or either role's grant on
  it.
- No backfill is running: a change to the processor's role during a backfill fails pages of it,
  which then have to be re-run.

## Escalation

| Situation | Who next |
|---|---|
| Product images missing site-wide | team-content lead; the CDN's owners if the origin is healthy |
| Processor failing on every asset | team-content; team-platform if the cause is a grant or the bucket |
| Legal takedown | team-content lead and legal, before anything is deleted |
| Originals deleted outside a takedown | team-content lead; restore from previous versions in prod |

## Dev

Dev's bucket is not versioned and expires objects after 14 days; the merchant portal's dev
environment re-uploads its fixtures on demand. Nothing in dev is a merchant's real content, and
nothing from prod is copied there.

## What this service does not have

- No queue. Uploads reach the processor through the bucket's EventBridge notification and the
  processor's rule (outside this repository), which runs as `tp-<env>-media-trigger`.
- No staging stack (`catalog/services.yaml`).
- No cross-stack reads: media reads no other stack's outputs and no stack reads media's.
