# 2024-09-17: replication lag spike from a long transaction

**What happened.** A storefront data fix updated 1.2 million order lines in one transaction. The
bridge received nothing for 40 minutes (logical decoding sends a transaction at its commit), then
one enormous transaction, which it applied as one batch of 9 minutes. Finance's 07:00 reports ran
on stale data.

**Fixes.** Batches are bounded by changes as well as transactions (`CDC_BATCH_CHANGES`). The
storefront DBAs now announce bulk fixes. `cdcctl lag` added.
