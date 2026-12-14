- The builder cuts days at UTC midnight and keeps a fixed list of types.
- Support wrote `manual_adjustment` entries by hand in November 2025 on harbor's and kestrel's
  pending accounts; no posting rule has that type, so a builder that only shows types with a
  statement line leaves them off, and the lines no longer explain the closing balance.
- Accounts opened by self-serve onboarding since December 2025 have no zone parameter; the time
  zone decision says the merchant's zone applies (merchants table), not UTC.
- The verify check for statement lines is a contract check of the repository (contracts/checks/).
- The merchant portal lists a day's statements from the object keys `ll-statements` writes
  (`services/portal/portal_statements.py`).
