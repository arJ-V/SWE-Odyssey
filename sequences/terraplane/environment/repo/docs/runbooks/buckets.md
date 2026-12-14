# Runbook: buckets

Last reviewed: 2026-08

Rules for anyone adding a bucket or changing one. A bucket is made with the current bucket module
(`modules/bucket/v2.0`, ADR 0007), which names it `tp-<env>-<service>-<purpose>-<account id>`, blocks all
public access, sets default encryption, and always manages a lifecycle configuration that aborts
incomplete multipart uploads. Media's bucket notifications use `modules/bucket-notification/v1.0`.

## Rules

1. **Every bucket has a decision about how long its objects live.** `expire_days` set, or a sentence on
   the service page saying why objects are kept until someone decides otherwise (audit's archive, media's
   originals). "We did not think about it" is not a retention.
2. **Expiry differs between environments through settings.** Dev usually keeps test output for days or
   weeks, prod for what the data's owners and the law require. The value is in `stack.yaml`; `main.tf`
   reads `var.settings` (ADR 0004).
3. **Versioning is for data someone may need back.** A bucket whose objects are records (statements,
   receipts, the audit archive, originals) is versioned; one whose objects are rewritten output that can
   be rebuilt (exports with rerun suffixes, caches) need not be. In a versioned bucket the module's expiry
   rule turns expired objects into previous versions; it does not remove previous versions, so a
   versioned bucket with an expiry still keeps what it expired until something else removes it. Read
   the module's lifecycle (`modules/bucket/v2.0/main.tf`) before promising either way.
4. **Nothing is public.** The module blocks all four public access settings, and `S3-PAB-001` fails a
   bucket without them. Sharing objects with customers goes through the service that owns them (signed
   URLs, the CDN), never through a bucket policy.
5. **Grants are on objects and prefixes, by role** (ADR 0018). `s3:GetObject` and `s3:PutObject` on
   `<arn>/*` or `<arn>/<prefix>/*`; `s3:ListBucket` on the bucket's ARN only for a job that lists.
   Deletes only for a job that deletes.
6. **A bucket is never renamed and never replaced with data in it.** The name includes the environment,
   the service and the purpose; a change to any of them is a new bucket. The old one is emptied by its
   owners and removed later (`docs/runbooks/deleting-resources.md`). `force_destroy` stays off.
7. **One notification configuration per bucket.** S3 holds one notification document per bucket, so two
   module calls that both set one overwrite each other on every apply. A bucket's notifications are one
   `bucket-notification/v1.0` call listing every target (`modules/bucket-notification/v1.0/README.md`).
8. **A notification never triggers a writer of the same bucket without a prefix that excludes what it
   writes.** Otherwise each write triggers another: the classic recursion. Media's processor writes
   renditions under a prefix its trigger does not match (`docs/services/media.md`).
9. **Encryption changes are planned with the data's readers.** Changing how a bucket encrypts new objects
   does not re-encrypt old ones; every reader must keep reading both. The audit archive was nearly lost to
   such a change (`docs/postmortems/2024-02-20-audit-key-scheduled-for-deletion.md`).
10. **Multipart uploads are aborted after a week.** The module's lifecycle always carries that rule
    (`S3-LIFE-002`); a service whose uploads take longer says so and gets a module input for it, not a
    bucket without the rule.

## Refused in review

- A bucket without a retention decision (rule 1).
- A bucket policy granting anything to a principal outside the account.
- `s3:*` on a bucket or its objects, even for one role.
- A second notification configuration on a bucket that already has one.
