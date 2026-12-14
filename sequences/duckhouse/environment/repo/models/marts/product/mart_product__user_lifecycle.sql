-- Weekly growth accounting of users (ADR 0012). Each week's active users are new (their first week),
-- retained (active the week before too) or resurrected (active before, not the week before); users active
-- the week before and not this week churned. So active = new + retained + resurrected, and the week
-- before's active = retained + churned (tests/product/assert_user_lifecycle_balances.sql). The quick ratio
-- is users gained over users lost.
with weeks as (

    select week_start, previous_week_start, is_complete from {{ ref('int_product__weeks') }}

),

user_weeks as (

    select week_start, account_id, user_id from {{ ref('mart_product__user_weeks') }}

),

firsts as (

    select account_id, user_id, min(week_start) as first_week
    from user_weeks
    group by account_id, user_id

),

classified as (

    select
        weeks.week_start,
        this_week.account_id,
        this_week.user_id,
        case
            when firsts.first_week = weeks.week_start then 'new'
            when last_week.user_id is not null then 'retained'
            else 'resurrected'
        end as lifecycle
    from weeks
    join user_weeks as this_week on this_week.week_start = weeks.week_start
    join firsts on firsts.account_id = this_week.account_id and firsts.user_id = this_week.user_id
    left join user_weeks as last_week
        on last_week.week_start = weeks.previous_week_start
        and last_week.account_id = this_week.account_id
        and last_week.user_id = this_week.user_id

),

churned as (

    select weeks.week_start, count(*) as churned_users
    from weeks
    join user_weeks as last_week on last_week.week_start = weeks.previous_week_start
    left join user_weeks as this_week
        on this_week.week_start = weeks.week_start
        and this_week.account_id = last_week.account_id
        and this_week.user_id = last_week.user_id
    where this_week.user_id is null
    group by weeks.week_start

),

counts as (

    select
        week_start,
        count(*) as active_users,
        count(*) filter (where lifecycle = 'new') as new_users,
        count(*) filter (where lifecycle = 'retained') as retained_users,
        count(*) filter (where lifecycle = 'resurrected') as resurrected_users
    from classified
    group by week_start

)

select
    weeks.week_start,
    weeks.is_complete,
    coalesce(counts.active_users, 0) as active_users,
    coalesce(counts.new_users, 0) as new_users,
    coalesce(counts.retained_users, 0) as retained_users,
    coalesce(counts.resurrected_users, 0) as resurrected_users,
    coalesce(churned.churned_users, 0) as churned_users,
    round(
        (coalesce(counts.new_users, 0) + coalesce(counts.resurrected_users, 0)) / nullif(churned.churned_users, 0), 2
    ) as user_quick_ratio
from weeks
left join counts on counts.week_start = weeks.week_start
left join churned on churned.week_start = weeks.week_start
