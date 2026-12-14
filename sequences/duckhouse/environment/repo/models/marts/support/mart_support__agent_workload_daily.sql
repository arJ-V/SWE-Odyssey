-- Each agent's load day by day: the tickets they held at the end of the day (assignment periods,
-- int_plover__assignment_periods: a ticket is held from its assignment until the next assignment or the
-- solve), the tickets assigned to them that day, their public replies and their solves. An agent appears
-- from their first assignment on, every day, so a quiet day is a row of zeros.
with periods as (

    select * from {{ ref('int_plover__assignment_periods') }}

),

events as (

    select * from {{ ref('fct_ticket_events') }}

),

agents as (

    select assignee, min(valid_from)::date as first_day from periods group by assignee

),

days as (

    select cast(series.day as date) as day
    from (select min(first_day) as first_day from agents) as bounds,
        generate_series(bounds.first_day, {{ dh_business_date() }}, interval 1 day) as series(day)

),

held as (

    select days.day, periods.assignee, count(*) as held_tickets
    from days
    join periods
        on periods.valid_from < days.day + interval 1 day
        and periods.valid_to >= days.day + interval 1 day
    group by days.day, periods.assignee

),

assigned as (

    select valid_from::date as day, assignee, count(*) as assigned_tickets
    from periods
    group by 1, 2

),

replies as (

    select occurred_at_utc::date as day, assignee, count(*) as replies
    from events
    where event_type = 'public_reply' and actor = 'agent'
    group by 1, 2

),

solves as (

    select occurred_at_utc::date as day, assignee, count(*) as solved_tickets
    from events
    where event_type = 'solved'
    group by 1, 2

)

select
    days.day,
    agents.assignee,
    coalesce(held.held_tickets, 0) as held_tickets,
    coalesce(assigned.assigned_tickets, 0) as assigned_tickets,
    coalesce(replies.replies, 0) as replies,
    coalesce(solves.solved_tickets, 0) as solved_tickets
from agents
join days on days.day >= agents.first_day
left join held on held.day = days.day and held.assignee = agents.assignee
left join assigned on assigned.day = days.day and assigned.assignee = agents.assignee
left join replies on replies.day = days.day and replies.assignee = agents.assignee
left join solves on solves.day = days.day and solves.assignee = agents.assignee
