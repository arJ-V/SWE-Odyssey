-- The aging buckets receivables are reported in, and the share of each bucket's revenue that the
-- bad-debt allowance reserves (ADR 0011). Days past due count from the invoice's due date to the instant
-- the aging is measured at; an invoice not yet due is current. Bounds are inclusive.
select
    bucket,
    cast(bucket_order as integer) as bucket_order,
    cast(min_days_past_due as integer) as min_days_past_due,
    cast(max_days_past_due as integer) as max_days_past_due,
    cast(reserve_rate as decimal(5, 3)) as reserve_rate
from (
    values
        ('current', 1, -36500, 0, 0.010),
        ('past_due_1_30', 2, 1, 30, 0.030),
        ('past_due_31_60', 3, 31, 60, 0.100),
        ('past_due_61_90', 4, 61, 90, 0.250),
        ('past_due_over_90', 5, 91, 36500, 0.500)
) as buckets (bucket, bucket_order, min_days_past_due, max_days_past_due, reserve_rate)
