-- When the product is used (ADR 0012): events and users per ISO weekday and UTC hour over the last 28
-- reporting days, as a share of the window's events. Every weekday and hour has a row. Support staffing and
-- release windows are planned from it.
with events as (

    select events.*
    from {{ ref('mart_product__events') }} as events
    join {{ ref('int_product__days') }} as days on days.day = events.event_day
    where days.days_before_business_date < 28

),

grid as (

    select cast(weekday.n as integer) as iso_weekday, cast(hour.n as integer) as hour_utc
    from generate_series(1, 7) as weekday(n)
    cross join generate_series(0, 23) as hour(n)

),

counts as (

    select
        isodow(event_at_utc) as iso_weekday,
        hour(event_at_utc) as hour_utc,
        count(*) as events,
        count(distinct (account_id, user_id)) as users
    from events
    group by 1, 2

)

select
    grid.iso_weekday,
    grid.hour_utc,
    coalesce(counts.events, 0) as events,
    coalesce(counts.users, 0) as users,
    round(coalesce(counts.events, 0) / nullif(sum(counts.events) over (), 0), 4) as share_of_events
from grid
left join counts on counts.iso_weekday = grid.iso_weekday and counts.hour_utc = grid.hour_utc
