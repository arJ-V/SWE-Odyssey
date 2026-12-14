-- ADR 0011: the aging buckets, and the collections ladder, leave no day out and count none twice: in report
-- order, each starts the day after the one before ends. Returns each bucket or stage that does not.
with buckets as (

    select 'bucket' as kind, bucket as name, bucket_order as position, min_days_past_due, max_days_past_due
    from {{ ref('int_ar__aging_buckets') }}

),

stages as (

    select 'stage' as kind, stage as name, stage_order as position, min_days_past_due, max_days_past_due
    from {{ ref('int_ar__collection_stages') }}

),

bounds as (

    select * from buckets
    union all
    select * from stages

)

select kind, name, position, min_days_past_due, max_days_past_due
from bounds
qualify min_days_past_due > max_days_past_due
     or min_days_past_due <> coalesce(lag(max_days_past_due) over (partition by kind order by position) + 1,
                                      min_days_past_due)
     or (kind = 'stage' and position = 1 and min_days_past_due <> 1)
