-- Open tickets at the end of each day, by priority.
with tickets as (

    select
        ticket_id,
        priority,
        min(occurred_at_utc) filter (where event_type = 'created') as opened_at_utc,
        min(occurred_at_utc) filter (where event_type = 'solved') as solved_at_utc
    from {{ ref('fct_ticket_events') }}
    group by ticket_id, priority

),

days as (

    select cast(series.day as date) as day
    from (select min(opened_at_utc)::date as first_day from tickets) as bounds,
        generate_series(bounds.first_day, {{ dh_business_date() }}, interval 1 day) as series(day)

)

select
    days.day,
    tickets.priority,
    count(*) as open_tickets
from days
join tickets
    on tickets.opened_at_utc < days.day + interval 1 day
    and (tickets.solved_at_utc is null or tickets.solved_at_utc >= days.day + interval 1 day)
group by days.day, tickets.priority
