-- The open backlog by age, day by day: at the end of each day, per priority and age bucket
-- (int_support__age_buckets, by hours since the ticket was opened), the tickets still open and how many of
-- them wait on an agent's first reply. mart_support__backlog_daily counts the same tickets without ages;
-- the two agree on every day (tests/support/assert_backlog_aging_matches_backlog.sql).
with tickets as (

    select ticket_id, priority, opened_at_utc, first_agent_reply_at_utc, solved_at_utc
    from {{ ref('mart_support__tickets') }}

),

buckets as (

    select * from {{ ref('int_support__age_buckets') }}

),

days as (

    select cast(series.day as date) as day
    from (select min(opened_at_utc)::date as first_day from tickets) as bounds,
        generate_series(bounds.first_day, {{ dh_business_date() }}, interval 1 day) as series(day)

),

open_at_day_end as (

    select
        days.day,
        tickets.ticket_id,
        tickets.priority,
        epoch(cast(days.day + interval 1 day as timestamp) - tickets.opened_at_utc) / 3600.0 as age_hours,
        tickets.first_agent_reply_at_utc is null
            or tickets.first_agent_reply_at_utc >= days.day + interval 1 day as awaiting_first_reply
    from days
    join tickets
        on tickets.opened_at_utc < days.day + interval 1 day
        and (tickets.solved_at_utc is null or tickets.solved_at_utc >= days.day + interval 1 day)

)

select
    open_at_day_end.day,
    open_at_day_end.priority,
    buckets.age_bucket,
    buckets.bucket_order,
    count(*) as open_tickets,
    count(*) filter (where open_at_day_end.awaiting_first_reply) as awaiting_first_reply
from open_at_day_end
join buckets
    on open_at_day_end.age_hours >= buckets.min_hours
    and (buckets.max_hours is null or open_at_day_end.age_hours < buckets.max_hours)
group by open_at_day_end.day, open_at_day_end.priority, buckets.age_bucket, buckets.bucket_order
