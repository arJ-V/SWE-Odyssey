- The CRM records a merge only on the losing account's last export (`merged_into`, with the merge time as
  `updated_at`); then the account is missing. Merges chain.
- After a merge Tallybird keeps billing the losing account's customer; the crosswalk today only looks at
  the latest export, where the losing account is gone.
- The closes compare what we compute with what finance signed, account by account, and book the
  difference into the first open month; both sides must be under the same accounts, or a merge alone books
  adjustments under an account that no longer exists.
- Both metrics read the closes; attribution placed in a metric re-attributes signed months.
- The warehouse runs nightly: anything stored in the incremental fact at load goes stale when a merge
  arrives later.
- One customer was linked to the wrong account in June and moved to the right one (no merge): the history
  holds both. A customer belongs to the account whose billing reference names it in the latest export that
  names it, then to that account's survivor.
- Production's warehouse holds product fact rows older than the landing window (from early August; the old nightly key lost the rest), the merged accounts' included; the
  landing holds five weeks of files. A survivor's activity must be attributed when the metric is built,
  over every stored row (as the directory's accounts are), never stored in the fact: a later merge would
  leave stored rows stale, and a full refresh loses the history.
- Readers that must follow the survivor: revenue movements' basis (`mart_movements__mrr_basis`: the metric
  serves closed months under the accounts finance signed, and movements report every month under today's
  accounts, ADR 0010), product analytics (`mart_product__events`, as the metric), and receivables and the
  CRM's billing fields (through the crosswalk).
