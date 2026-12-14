-- What each user did each day (ADR 0012): one row per account, user and day with at least one event. A user
-- is Siskin's `user_id` within an account: the same person working in two of an account's organizations is
-- one user of it. The daily, weekly and monthly active users are counted from here.
with events as (

    select * from {{ ref('mart_product__events') }}

)

select
    event_day as day,
    account_id,
    user_id,
    count(*) as events,
    count(*) filter (where is_qualifying) as qualifying_events,
    count(distinct feature) filter (where is_tracked_feature) as features_used,
    count(distinct org_id) as organizations,
    min(event_at_utc) as first_event_at_utc,
    max(event_at_utc) as last_event_at_utc
from events
group by event_day, account_id, user_id
