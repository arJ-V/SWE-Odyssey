-- Each agent's week (ISO weeks): tickets assigned, replies, solves, their average and peak number of tickets
-- held at a day's end, the tickets they handed to someone else and took over from someone else
-- (mart_support__agent_handoffs), and, for the tickets they answered first, how fast and how often within
-- the first-response target. Support's staffing review reads it.
with daily as (

    select
        date_trunc('week', day)::date as week_start,
        assignee,
        sum(assigned_tickets) as assigned_tickets,
        sum(replies) as replies,
        sum(solved_tickets) as solved_tickets,
        avg(held_tickets) as average_held_tickets,
        max(held_tickets) as peak_held_tickets
    from {{ ref('mart_support__agent_workload_daily') }}
    group by 1, 2

),

handoffs_out as (

    select week_start, from_assignee as assignee, sum(handoffs) as handed_off
    from {{ ref('mart_support__agent_handoffs') }}
    group by 1, 2

),

handoffs_in as (

    select week_start, to_assignee as assignee, sum(handoffs) as taken_over
    from {{ ref('mart_support__agent_handoffs') }}
    group by 1, 2

),

first_replies as (

    select
        date_trunc('week', periods.valid_from)::date as week_start,
        periods.assignee,
        count(*) as first_replies,
        avg(tickets.hours_to_first_reply) as average_hours_to_first_reply,
        count(*) filter (where tickets.first_response_sla = 'met') as first_replies_in_target
    from {{ ref('mart_support__tickets') }} as tickets
    join {{ ref('int_plover__assignment_periods') }} as periods
        on periods.ticket_id = tickets.ticket_id
        and periods.valid_from <= tickets.first_agent_reply_at_utc
        and tickets.first_agent_reply_at_utc < periods.valid_to
    group by 1, 2

)

select
    daily.week_start,
    daily.assignee,
    cast(daily.assigned_tickets as bigint) as assigned_tickets,
    cast(daily.replies as bigint) as replies,
    cast(daily.solved_tickets as bigint) as solved_tickets,
    round(daily.average_held_tickets, 2) as average_held_tickets,
    cast(daily.peak_held_tickets as bigint) as peak_held_tickets,
    cast(coalesce(handoffs_out.handed_off, 0) as bigint) as handed_off,
    cast(coalesce(handoffs_in.taken_over, 0) as bigint) as taken_over,
    cast(coalesce(first_replies.first_replies, 0) as bigint) as first_replies,
    round(first_replies.average_hours_to_first_reply, 2) as average_hours_to_first_reply,
    round(first_replies.first_replies_in_target / nullif(first_replies.first_replies, 0), 4) as first_reply_attainment
from daily
left join handoffs_out on handoffs_out.week_start = daily.week_start and handoffs_out.assignee = daily.assignee
left join handoffs_in on handoffs_in.week_start = daily.week_start and handoffs_in.assignee = daily.assignee
left join first_replies on first_replies.week_start = daily.week_start and first_replies.assignee = daily.assignee
