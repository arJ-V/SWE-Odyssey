-- The age buckets support reports its open tickets in, by hours since the ticket was opened: half-open
-- ranges [min_hours, max_hours), the last one open-ended. The backlog pages and customer health count open
-- tickets in these buckets, so a bucket changes here and nowhere else.
with buckets (age_bucket, min_hours, max_hours, bucket_order) as (

    values
        ('under_1d', 0, 24, 1),
        ('1_3d', 24, 72, 2),
        ('3_7d', 72, 168, 3),
        ('7_14d', 168, 336, 4),
        ('over_14d', 336, null, 5)

)

select
    age_bucket,
    cast(min_hours as integer) as min_hours,
    cast(max_hours as integer) as max_hours,
    cast(bucket_order as integer) as bucket_order
from buckets
