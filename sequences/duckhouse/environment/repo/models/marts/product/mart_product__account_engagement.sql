-- Product engagement per account at the business date (ADR 0012): every account with a product event, with
-- its last 28 reporting days against the 28 before, its active weeks of the last 4 and 12 reporting weeks
-- (the metric active_accounts), how broad its use is, and an engagement tier:
--   power     active in each of the last 4 weeks, and 3 or more core features in the last 28 days;
--   core      active in at least 2 of the last 4 weeks;
--   casual    some event in the last 28 days;
--   dormant   none.
-- Customer health and the dormant-account list read engagement from here.
with days as (

    select day, days_before_business_date from {{ ref('int_product__days') }}

),

recent_weeks as (

    select
        week_start,
        row_number() over (order by week_start desc) as weeks_back
    from {{ ref('int_product__weeks') }}

),

user_days as (

    select user_days.*, days.days_before_business_date
    from {{ ref('mart_product__user_days') }} as user_days
    join days on days.day = user_days.day

),

windows as (

    select
        account_id,
        min(day) as first_event_day,
        max(day) as last_event_day,
        count(distinct user_id) filter (where days_before_business_date < 28) as users_28d,
        coalesce(sum(events) filter (where days_before_business_date < 28), 0) as events_28d,
        coalesce(sum(events) filter (where days_before_business_date between 28 and 55), 0) as events_previous_28d,
        coalesce(sum(qualifying_events) filter (where days_before_business_date < 28), 0) as qualifying_events_28d
    from user_days
    group by account_id

),

sessions as (

    select sessions.account_id, count(*) as sessions_28d
    from {{ ref('mart_product__sessions') }} as sessions
    join days on days.day = sessions.session_day
    where days.days_before_business_date < 28
    group by sessions.account_id

),

active as (

    select
        metric.account_id,
        count(*) filter (where recent_weeks.weeks_back <= 4) as active_weeks_4,
        count(*) filter (where recent_weeks.weeks_back <= 12) as active_weeks_12
    from {{ ref('mtr_active_accounts') }} as metric
    join recent_weeks on recent_weeks.week_start = metric.period_start
    group by metric.account_id

),

profile as (

    select account_id, core_breadth_28d, primary_feature
    from {{ ref('mart_product__account_feature_profile') }}

),

accounts as (

    select account_id, account_name, segment, owner_email from {{ ref('dim_accounts') }}

),

business as (

    select max(day) as business_date from days

)

select
    windows.account_id,
    accounts.account_name,
    accounts.segment,
    accounts.owner_email,
    windows.first_event_day,
    windows.last_event_day,
    date_diff('day', windows.last_event_day, business.business_date) as days_since_last_event,
    coalesce(windows.users_28d, 0) as users_28d,
    windows.events_28d,
    windows.events_previous_28d,
    windows.qualifying_events_28d,
    coalesce(sessions.sessions_28d, 0) as sessions_28d,
    coalesce(active.active_weeks_4, 0) as active_weeks_4,
    coalesce(active.active_weeks_12, 0) as active_weeks_12,
    coalesce(profile.core_breadth_28d, 0) as core_breadth_28d,
    profile.primary_feature,
    case
        when windows.events_28d = 0 and windows.events_previous_28d = 0 then 'quiet'
        when windows.events_previous_28d = 0 then 'new'
        when windows.events_28d >= 1.2 * windows.events_previous_28d then 'rising'
        when windows.events_28d <= 0.8 * windows.events_previous_28d then 'falling'
        else 'steady'
    end as event_trend,
    case
        when coalesce(active.active_weeks_4, 0) = 4 and coalesce(profile.core_breadth_28d, 0) >= 3 then 'power'
        when coalesce(active.active_weeks_4, 0) >= 2 then 'core'
        when windows.events_28d > 0 then 'casual'
        else 'dormant'
    end as engagement_tier
from windows
cross join business
left join sessions on sessions.account_id = windows.account_id
left join active on active.account_id = windows.account_id
left join profile on profile.account_id = windows.account_id
left join accounts on accounts.account_id = windows.account_id
