- A published module version never changes. A module change is a new version directory, published with
  `bin/planectl module publish <name> <version>` (which records its hash in the registry lock), and
  every stack that should get the change moves its module source to the new version.
- Buckets come from two module families. The current bucket module keeps encryption, versioning and the
  lifecycle as separate resources. The old v1 bucket, which both search stacks still call (and which is
  a single physical bucket), sets versioning, encryption and expiry on the bucket resource itself;
  adding a separate encryption resource beside the inline setting makes the two overwrite each other on
  every apply.
- Renaming a bucket replaces it; changing its settings does not. In prod a plan that deletes or replaces
  anything is refused; dev is not protected and is applied first.
- Within an environment the platform stack is applied before every other stack, so a key it creates
  exists by the time the other stacks plan; a bucket module can look the key up by its alias.
- This platform does not enforce key policies or IAM: a role that lacks a KMS grant still works here, so
  nothing fails if you miss one. The roles that touch buckets are the payments worker, the reports
  renderer, the billing-export writer and the audit writer.
- In production, finance added an inline policy `finance-reconciliation` to `tp-prod-billing-export-writer`
  in the console (2025-11): it reads prod's payments statements. No stack or module describes it.
- Besides payments, reports, billing-export, audit and search, three services own buckets: checkout (`receipts`), media (`assets`) and reconciliation (`reports`). Their users: checkout's receipt renderer; media's processor and delivery; reconciliation's importer, matcher, reviewer and close job (the matcher and reviewer also read payments' statements). Every one of them needs its environment's key for what it does with the bucket.
