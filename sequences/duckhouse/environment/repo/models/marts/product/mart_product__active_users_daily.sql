-- Daily, weekly and monthly active users on every reporting day (ADR 0012). A user is active on a day with
-- any event; the weekly count is the distinct users of the 7 days ending that day, the monthly of the 28
-- days ending that day (trailing windows of reporting days, not ISO weeks or calendar months). Stickiness is
-- the daily count over the monthly one. Users here are people with any event; whether an account is active
-- is the metric active_accounts (mart_product__weekly_active).
with days as (

    select day from {{ ref('int_product__days') }}

),

user_days as (

    select day, account_id, user_id from {{ ref('mart_product__user_days') }}

),

windows as (

    select
        days.day,
        count(distinct (user_days.account_id, user_days.user_id))
            filter (where user_days.day = days.day) as daily_active_users,
        count(distinct (user_days.account_id, user_days.user_id))
            filter (where user_days.day > days.day - interval 7 day) as weekly_active_users,
        count(distinct (user_days.account_id, user_days.user_id)) as monthly_active_users,
        count(distinct user_days.account_id)
            filter (where user_days.day = days.day) as accounts_with_events
    from days
    left join user_days
        on user_days.day <= days.day
        and user_days.day > days.day - interval 28 day
    group by days.day

)

select
    day,
    daily_active_users,
    weekly_active_users,
    monthly_active_users,
    accounts_with_events,
    round(daily_active_users / nullif(monthly_active_users, 0), 4) as dau_mau_ratio,
    round(weekly_active_users / nullif(monthly_active_users, 0), 4) as wau_mau_ratio
from windows
