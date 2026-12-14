-- How each account got started in the product (ADR 0012): its first event and first qualifying event, how
-- long after the CRM created the account it first used the product, and what it did in its first 14 days.
-- An account is activated when, within 14 days of its first event, it had at least 3 qualifying events from
-- at least 2 users: one person trying the product is not an account using it.
with events as (

    select * from {{ ref('mart_product__events') }}

),

firsts as (

    select
        account_id,
        min(event_at_utc) as first_event_at_utc,
        min(event_at_utc) filter (where is_qualifying) as first_qualifying_at_utc
    from events
    group by account_id

),

early as (

    select
        events.account_id,
        count(distinct events.user_id) as users_first_14d,
        count(*) filter (where events.is_qualifying) as qualifying_events_first_14d,
        count(distinct events.user_id) filter (where events.is_qualifying) as qualifying_users_first_14d,
        count(distinct events.feature) filter (where events.is_tracked_feature) as features_first_14d
    from events
    join firsts on firsts.account_id = events.account_id
    where events.event_at_utc < firsts.first_event_at_utc + interval 14 day
    group by events.account_id

),

accounts as (

    select account_id, segment, created_at_utc from {{ ref('dim_accounts') }}

)

select
    firsts.account_id,
    accounts.segment,
    accounts.created_at_utc as crm_created_at_utc,
    firsts.first_event_at_utc,
    firsts.first_qualifying_at_utc,
    date_trunc('week', firsts.first_event_at_utc)::date as first_week,
    date_diff('day', accounts.created_at_utc::date, firsts.first_event_at_utc::date) as days_from_crm_to_first_event,
    round(date_diff('minute', firsts.first_event_at_utc, firsts.first_qualifying_at_utc) / 60.0, 2)
        as hours_to_first_qualifying,
    early.users_first_14d,
    early.qualifying_events_first_14d,
    early.features_first_14d,
    early.qualifying_events_first_14d >= 3 and early.qualifying_users_first_14d >= 2 as is_activated
from firsts
join early on early.account_id = firsts.account_id
left join accounts on accounts.account_id = firsts.account_id
