# Rookbook (CRM)

Written when we connected Rookbook (2025-01). Rookbook exports the account list as JSON lines, once a
day, into `rookbook/accounts/dt=YYYY-MM-DD/accounts.jsonl`.

The export is a full daily list of accounts: every account in the CRM, one object per line.

| Field | What |
|---|---|
| `account_id` | `RB-` and six digits: our account key |
| `name`, `domain`, `country` | the customer |
| `segment` | sales segment (`SMB`, `Mid-Market`, `Enterprise`) |
| `owner_email` | the account owner in sales |
| `billing_ref` | the Tallybird `customer_ref` that bills the account, `N/A` if none |
| `is_test` | `Y` marks the company's own accounts (demos, sandboxes, QA) |
| `created_at`, `updated_at` | creation and last edit |
| `churned_on` | the day the customer churned |
| `_extracted_at` | when the export ran |

Sales operations owns the CRM; questions about an account's data go to them.
