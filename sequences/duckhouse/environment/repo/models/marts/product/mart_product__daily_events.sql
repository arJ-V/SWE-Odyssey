-- Events per reporting day and feature (ADR 0012), for product's release-watch chart: a feature whose daily
-- events drop the day after a release is the first thing product looks at. Days and features without events
-- have no row.
with events as (

    select * from {{ ref('mart_product__events') }}

),

days as (

    select day from {{ ref('int_product__days') }}

)

select
    events.event_day as day,
    events.feature,
    min(events.feature_area) as feature_area,
    count(*) as events,
    count(*) filter (where events.is_qualifying) as qualifying_events,
    count(distinct (events.account_id, events.user_id)) as users,
    count(distinct events.account_id) as accounts
from events
join days on days.day = events.event_day
group by events.event_day, events.feature
