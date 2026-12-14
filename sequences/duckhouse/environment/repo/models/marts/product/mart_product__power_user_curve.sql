-- The power-user curve (ADR 0012): for each week, how the week's active users spread over the number of days
-- they were active (1 to 7). A curve that leans right means users come back day after day. Every week shows
-- all seven buckets; the business date's week is marked as not complete (it cannot hold seven days yet).
with weeks as (

    select week_start, is_complete from {{ ref('int_product__weeks') }}

),

buckets as (

    select cast(bucket.active_days as integer) as active_days
    from generate_series(1, 7) as bucket(active_days)

),

user_weeks as (

    select week_start, active_days from {{ ref('mart_product__user_weeks') }}

),

counts as (

    select week_start, active_days, count(*) as users
    from user_weeks
    group by week_start, active_days

),

totals as (

    select week_start, count(*) as weekly_users
    from user_weeks
    group by week_start

)

select
    weeks.week_start,
    buckets.active_days,
    weeks.is_complete,
    coalesce(counts.users, 0) as users,
    coalesce(totals.weekly_users, 0) as weekly_users,
    round(coalesce(counts.users, 0) / nullif(totals.weekly_users, 0), 4) as share_of_weekly_users
from weeks
cross join buckets
left join counts on counts.week_start = weeks.week_start and counts.active_days = buckets.active_days
left join totals on totals.week_start = weeks.week_start
