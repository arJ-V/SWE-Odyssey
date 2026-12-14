-- Feature adoption per account (ADR 0012): for every account and tracked feature it ever used, when it first
-- and last used it, in how many weeks, by how many users, and its adoption stage at the business date:
--   habitual   used in at least 3 of the last 4 reporting weeks (the business date's week counts);
--   adopted    used in at least 2 different weeks;
--   tried      used in one week only.
-- An account's first use of a feature is measured from its first product event, so `days_to_first_use` says
-- how long the account took to find the feature.
with usage as (

    select * from {{ ref('mart_product__feature_usage_weekly') }}

),

recent as (

    select week_start
    from {{ ref('int_product__weeks') }}
    qualify row_number() over (order by week_start desc) <= 4

),

account_starts as (

    select account_id, min(event_at_utc) as first_event_at_utc
    from {{ ref('mart_product__events') }}
    group by account_id

),

adoption as (

    select
        usage.account_id,
        usage.feature,
        min(usage.feature_area) as feature_area,
        min(usage.first_used_at_utc) as first_used_at_utc,
        max(usage.last_used_at_utc) as last_used_at_utc,
        count(*) as weeks_used,
        count(recent.week_start) as recent_weeks_used,
        sum(usage.events) as events,
        sum(usage.sessions) as sessions,
        max(usage.users) as peak_weekly_users
    from usage
    left join recent on recent.week_start = usage.week_start
    group by usage.account_id, usage.feature

)

select
    adoption.account_id,
    adoption.feature,
    adoption.feature_area,
    adoption.first_used_at_utc,
    adoption.last_used_at_utc,
    adoption.weeks_used,
    adoption.recent_weeks_used,
    adoption.events,
    adoption.sessions,
    adoption.peak_weekly_users,
    date_diff('day', account_starts.first_event_at_utc::date, adoption.first_used_at_utc::date) as days_to_first_use,
    case
        when adoption.recent_weeks_used >= 3 then 'habitual'
        when adoption.weeks_used >= 2 then 'adopted'
        else 'tried'
    end as adoption_stage
from adoption
join account_starts on account_starts.account_id = adoption.account_id
