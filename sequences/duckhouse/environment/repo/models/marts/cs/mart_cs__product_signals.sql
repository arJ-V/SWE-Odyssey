-- What product use says about each account customer success looks after (mart_cs__accounts), from product
-- analytics (ADR 0012): its engagement tier, trend and active weeks at the business date
-- (mart_product__account_engagement), and its weekly activity over the last twelve reporting weeks
-- (mart_product__account_activity_weekly): weeks with events, the most users in a week, and events in the
-- last four weeks against the four before. Activity counts for the account product analytics counts it
-- for, which is the account the metric active_accounts counts it for; an account with no product events
-- has the tier `none`.
with accounts as (

    select account_id from {{ ref('mart_cs__accounts') }}

),

engagement as (

    select * from {{ ref('mart_product__account_engagement') }}

),

recent_weeks as (

    select week_start, row_number() over (order by week_start desc) as weeks_back
    from {{ ref('int_product__weeks') }}

),

weekly as (

    select
        activity.account_id,
        count(*) filter (where activity.events > 0) as weeks_with_events_12,
        max(activity.users) as peak_weekly_users_12,
        coalesce(sum(activity.events) filter (where recent_weeks.weeks_back <= 4), 0) as events_last_4w,
        coalesce(sum(activity.events) filter (where recent_weeks.weeks_back between 5 and 8), 0) as events_prior_4w,
        coalesce(sum(activity.sessions) filter (where recent_weeks.weeks_back <= 4), 0) as sessions_last_4w
    from {{ ref('mart_product__account_activity_weekly') }} as activity
    join recent_weeks on recent_weeks.week_start = activity.week_start
    where recent_weeks.weeks_back <= 12
    group by activity.account_id

)

select
    accounts.account_id,
    coalesce(engagement.engagement_tier, 'none') as engagement_tier,
    coalesce(engagement.event_trend, 'quiet') as event_trend,
    cast(coalesce(engagement.active_weeks_4, 0) as bigint) as active_weeks_4,
    cast(coalesce(engagement.active_weeks_12, 0) as bigint) as active_weeks_12,
    cast(coalesce(engagement.users_28d, 0) as bigint) as users_28d,
    cast(coalesce(engagement.core_breadth_28d, 0) as bigint) as core_breadth_28d,
    engagement.primary_feature,
    engagement.last_event_day,
    engagement.days_since_last_event,
    cast(coalesce(weekly.weeks_with_events_12, 0) as bigint) as weeks_with_events_12,
    cast(coalesce(weekly.peak_weekly_users_12, 0) as bigint) as peak_weekly_users_12,
    cast(coalesce(weekly.events_last_4w, 0) as bigint) as events_last_4w,
    cast(coalesce(weekly.events_prior_4w, 0) as bigint) as events_prior_4w,
    cast(coalesce(weekly.sessions_last_4w, 0) as bigint) as sessions_last_4w
from accounts
left join engagement on engagement.account_id = accounts.account_id
left join weekly on weekly.account_id = accounts.account_id
