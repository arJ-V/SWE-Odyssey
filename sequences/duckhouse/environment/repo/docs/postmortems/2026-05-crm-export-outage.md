# Postmortem: the CRM refused our billing file for four days (2026-05)

## Summary

The CRM's morning import of account billing fields (balance, past due, last payment) failed four mornings
running. Our file named two accounts that sales operations had deleted from the CRM that week (sign-ups that never
became customers), and Rookbook
rejects a whole import for one row naming an account it does not hold. Its rejection went to a mailbox no one
read. Sales and collections worked from balances up to four days old; one customer who had paid was called
about it.

## Impact

- Monday to Thursday, every account's billing fields in the CRM stayed as they were on the Sunday.
- Collections called one customer about an invoice paid on the Monday, and finance operations apologised.
- Account owners preparing renewals saw stale past-due amounts; none acted on them that we know of.
- Nothing in the warehouse was wrong. The file was right about every account it named; it named two too many.

## Timeline (UTC)

| When | What |
|---|---|
| 2026-05-10 (Sunday) | The import succeeds, as every morning before it. |
| 2026-05-11 (Monday) | Sales operations deletes two accounts in the CRM during the day. |
| 2026-05-11 23:30 | The export script (before ADR 0013, a script beside the deploy) writes the billing file, built from every account in the account history's latest periods, deleted ones included. |
| 2026-05-12 05:00 | Rookbook's import rejects the file: "unknown account". The rejection is emailed to a shared address. |
| Wednesday and Thursday, 05:00 | The same, each morning. |
| 2026-05-14 15:20 | A collections call reaches a customer who paid on Monday. Finance operations asks why the CRM shows the invoice open. |
| 2026-05-14 17:00 | Cause found in the shared mailbox. A change ships that writes only accounts whose current period is not `deleted`. |
| 2026-05-15 05:00 | The import succeeds. |

## What happened

- **The file had the warehouse's idea of an account, not the reader's.** It listed every account the account
  history knew, with its latest attributes. The CRM's idea is the accounts it holds now. They differ exactly
  for accounts the CRM no longer holds, which the history keeps, with their status, by design (ADR 0006).
- **The reader's rule was not ours.** Rookbook refuses the whole file for one bad row. That rule lived in
  Rookbook's documentation and in the head of the person who set up the import, not in our repository.
- **The failure happened on the other side.** Our script succeeded every night. The only signal was the
  reader's, and it went where nobody looked.
- **Balances that go to zero must still be sent.** While the fix was written we found a second gap: an
  account that paid everything dropped out of the file (it had no open invoices), so the CRM kept its last
  non-zero balance. The file now carries every account the CRM holds, with zeros when there is nothing owed.

## Why it was not caught

- The file had no contract: no list of columns, no statement of which accounts it carries, no named reader.
- No test or review asked "does the reader hold every key in this file?"
- Rookbook's rejections were not routed to anyone who owned the file.

## What went well

- The fix was small, because the account history already had what was needed: each account's current period
  and its status.
- Nothing had to be corrected in the CRM: the first good import overwrote four days of stale fields.

## Actions

| Action | State |
|---|---|
| The billing file carries only accounts the CRM holds, and every one of them, with zeros for none owed | done: `mart_exports__living_accounts`, `mart_exports__crm_account_billing` |
| Every file the warehouse sends is a spec with typed columns, a key and a named owner, checked before anything is written | done: ADR 0013, `exports/`, `dh/export.py` |
| Every file keyed on CRM accounts reads the same list of living accounts | done: ADR 0013, "The CRM" |
| Rookbook's import results go to the export's owner, not a shared address | done: sales operations owns `crm_account_billing` (its exposure) |
| A reader's own rules (what it rejects, what it keys on) are written in its spec's header | done: docs/runbooks/export-contracts.md |

## Lessons

- A file for another tool is shaped by that tool's rules. Find them before the first file is sent, and
  write them where the next change will see them.
- "Our deploy passed" is not "the reader has the data". Know how each reader fails, and make sure the
  failure reaches the file's owner.
- Send what changed to nothing as well as what changed to something: a reader that updates by key never hears
  about a row you stop sending.
