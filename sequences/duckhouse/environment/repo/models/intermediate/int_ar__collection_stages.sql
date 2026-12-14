-- The collections ladder (ADR 0011, "Collections"): what happens to an
-- invoice that is past due, by how long. Each stage names who acts. Bounds are inclusive; an account with
-- an invoice in `escalated` is on credit hold.
select
    stage,
    cast(stage_order as integer) as stage_order,
    cast(min_days_past_due as integer) as min_days_past_due,
    cast(max_days_past_due as integer) as max_days_past_due,
    action,
    acted_by
from (
    values
        ('reminder', 1, 1, 14, 'automatic reminder email from Tallybird', 'billing'),
        ('second_reminder', 2, 15, 30, 'reminder email and a call from the account owner', 'account_owner'),
        ('final_notice', 3, 31, 60, 'final notice letter; service continues', 'finance_ops'),
        ('escalated', 4, 61, 36500, 'credit hold; finance decides on suspension or an agency', 'finance_ops')
) as stages (stage, stage_order, min_days_past_due, max_days_past_due, action, acted_by)
