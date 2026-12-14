-- SLA breaches day by day, per priority and target: at the end of each day, the targets in breach and not yet
-- met (overdue), the breaches that started that day (the due instant passed unmet) and the ones cleared (the
-- late reply or solve came). Read by the support operations page: a backlog of overdue first replies is
-- the desk falling behind; a backlog of overdue solves is tickets nobody is closing.
with breaches as (

    select * from {{ ref('mart_support__sla_breaches') }}

),

days as (

    select cast(series.day as date) as day
    from (select min(due_at_utc)::date as first_day from breaches) as bounds,
        generate_series(bounds.first_day, {{ dh_business_date() }}, interval 1 day) as series(day)

),

keys as (

    select distinct priority, target from breaches

)

select
    days.day,
    keys.priority,
    keys.target,
    count(breaches.ticket_id) filter (
        where breaches.due_at_utc < days.day + interval 1 day
          and (breaches.met_at_utc is null or breaches.met_at_utc >= days.day + interval 1 day)
    ) as overdue_at_day_end,
    count(breaches.ticket_id) filter (where breaches.due_at_utc::date = days.day) as breaches_started,
    count(breaches.ticket_id) filter (where breaches.met_at_utc::date = days.day) as breaches_cleared
from days
cross join keys
left join breaches
    on breaches.priority = keys.priority
    and breaches.target = keys.target
    and breaches.due_at_utc < days.day + interval 1 day
    and (breaches.met_at_utc is null or breaches.met_at_utc >= days.day)
group by days.day, keys.priority, keys.target
