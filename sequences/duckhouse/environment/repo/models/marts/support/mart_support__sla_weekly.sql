-- First-response SLA attainment per week and priority, by the week a ticket was opened.
with events as (

    select * from {{ ref('fct_ticket_events') }}

),

opened as (

    select ticket_id, priority, min(occurred_at_utc) as opened_at_utc
    from events
    where event_type = 'created'
    group by ticket_id, priority

),

replied as (

    select ticket_id, min(occurred_at_utc) as replied_at_utc
    from events
    where event_type = 'public_reply' and actor = 'agent'
    group by ticket_id

),

targets as (

    select priority, first_response_hours from {{ ref('plover_priority_sla') }}

)

select
    date_trunc('week', opened.opened_at_utc)::date as week_start,
    opened.priority,
    count(*) as tickets,
    count(*) filter (
        where replied.replied_at_utc <= opened.opened_at_utc + to_hours(targets.first_response_hours)
    ) as responded_within_sla,
    round(
        count(*) filter (
            where replied.replied_at_utc <= opened.opened_at_utc + to_hours(targets.first_response_hours)
        ) / count(*),
        4
    ) as sla_attainment
from opened
left join replied on replied.ticket_id = opened.ticket_id
left join targets on targets.priority = opened.priority
group by 1, 2
