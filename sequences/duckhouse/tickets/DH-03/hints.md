- The CRM changed how it marks the company's own accounts: until the export of 14 September 2026 it set
  `is_test = 'Y'`; from the export of 15 September it sets `segment = 'Internal'` and leaves `is_test`
  empty, for old and new accounts alike. Either marker means the account is ours.
- A merge shows on the losing account's last export only: that row carries `merged_into` (the account
  it went into, written as the CRM's record number, e.g. `4139` for `RB-004139`) and its `updated_at` is the
  time of the merge; from the next export on the account is
  simply missing. Merges can chain (A into B, later B into C).
- Rookbook writes times in Chicago wall-clock time (`updated_at` moves on any edit, also of fields the
  history does not track) and `N/A` or an empty string for "nothing".
- The history's `status` has readers in four subsystems (`bin/dh lineage dim_accounts__history --column status`):
  revenue movements' logos (`mart_movements__logo_movements` and the logo bridges: a merge is not churn, ADR
  0010), the CRM's account list (`mart_exports__living_accounts`: only accounts the CRM holds, ADR 0013), sales
  territories (`mart_sales__territory_history`: an account leaves its owner's book when it leaves the CRM, with
  no gap in its periods) and customer health (`mart_cs__accounts`, `mart_cs__health_monthly`).
