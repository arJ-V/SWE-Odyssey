-- Tickets passed from one agent to another, per ISO week of the handoff: a handoff is an assignment period
-- (int_plover__assignment_periods) followed by another to a different agent on the same ticket. Counts
-- the handoffs and how many came after the customer already had a first reply (a handoff mid-conversation,
-- which support's handbook asks to keep rare).
with periods as (

    select
        ticket_id,
        assignee as to_assignee,
        valid_from as handed_at_utc,
        lag(assignee) over (partition by ticket_id order by valid_from) as from_assignee
    from {{ ref('int_plover__assignment_periods') }}

),

tickets as (

    select ticket_id, first_agent_reply_at_utc from {{ ref('mart_support__tickets') }}

)

select
    date_trunc('week', periods.handed_at_utc)::date as week_start,
    periods.from_assignee,
    periods.to_assignee,
    count(*) as handoffs,
    count(*) filter (where tickets.first_agent_reply_at_utc < periods.handed_at_utc) as after_first_reply
from periods
left join tickets on tickets.ticket_id = periods.ticket_id
where periods.from_assignee is not null
  and periods.from_assignee <> periods.to_assignee
group by 1, 2, 3
