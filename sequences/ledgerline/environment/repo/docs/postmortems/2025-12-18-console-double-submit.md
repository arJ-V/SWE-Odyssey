# 2025-12-18: A suspension undone by a double submit

**Duration:** 10:12 to 10:13 UTC for the cause; found 2025-12-22. **Impact:** a merchant that risk had
suspended was active again for four days and was paid in the weekly run of 2025-12-22. Finance
recovered the amount from the merchant.

## What happened

- 10:12:04 Onboarding approved a merchant's KYC review. The page answered slowly and the operator
  pressed the button again: two `kyc.move` jobs.
- Each job read the merchant record, checked the documents and wrote the whole record back. The first
  job took eleven seconds.
- 10:12:09 Risk suspended the merchant, with a reason, through the console. The record said
  `suspended` and the audit had the entry.
- 10:12:15 The first KYC job finished and wrote the record it had read at 10:12:04: `active`, with the
  KYC review. The suspension was gone from the record and still in the audit.
- 2025-12-22 The weekly run paid the merchant: payouts pay active merchants.
- 2025-12-22 Risk's review found the audit and the record disagreeing.

## Why

Jobs wrote merchant records unconditionally, from what they had read. Two changes of one record in
the same seconds were never expected, and nothing compared the record with what the job had read.

## What changed

- Every change of a merchant record is conditional on its `record_version` and is written in one
  transaction with its audit entry (`services/console/records.py`, ADR-0029). The later of two
  overlapping changes is refused with `409 changed_meanwhile`, and the operator reads the record
  again.
- `ll-console` publishes `ConsoleConflicts` (ADR-0021), so a refused change is visible, not only
  felt.
- The merchant was suspended again through the console the same day.

## What we keep

An operator's change is made against the record they saw. A change that would overwrite someone
else's is refused, never merged silently.
