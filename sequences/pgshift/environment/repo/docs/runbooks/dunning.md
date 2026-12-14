# Runbook: the weekly dunning run

`DunningLettersJob` runs on Mondays at 06:00, after the night's balance refresh (`Credit::Dunning`, shift
0030-dunning-letters). It picks each overdue customer's stage from its oldest overdue invoice and the letters
sent before, creates the letters in `dunning_letters`, and sends them to the print vendor
(`Credit::LetterPrinting`).

## Before Monday

`bin/rails 'credit:dunning_preview[YYYY-MM-DD]'` or `GET /staff/dunning/preview` shows what the run would send,
without sending. Credit control checks it on Friday afternoon; a customer who has promised payment is held
back with a note on the account, not by deleting a letter.

## Monday

1. Check the job ran: `jobs` has a `DunningLettersJob` row `done` since 06:00, and
   `GET /staff/dunning?since=<today>` lists the letters.
2. Check printing: every letter has `printed_at`. Unprinted letters are printed by
   `bin/rails credit:print_letters` into `CRATELINE_PRINT_DIR`.

## A missed Monday

Run it again for that day: `bin/rails 'credit:dunning[YYYY-MM-DD]'`. It is safe to run twice: letters are unique
per customer, day and stage.

**Before queuing or running it by hand, check `jobs` for a `DunningLettersJob` already `running`.** Two runs at
once hold both worker threads (postmortem `2026-09-stuck-worker.md`, runbook `worker.md`).

## Letters and statements

- `GET /staff/dunning/:id` and `.../pdf`: one letter as sent.
- `GET /staff/dunning/statement/:customer_id`: the customer's statement of account.
- `bin/rails 'credit:dunning_report[from,to]'`: letters by stage and what was paid within two weeks.
- Courtesy reminders for invoices due in the coming week: `StatementRemindersJob`, or
  `bin/rails 'credit:reminders[YYYY-MM-DD]'`.
