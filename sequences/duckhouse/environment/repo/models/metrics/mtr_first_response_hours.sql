-- Metric first_response_hours: hours from a ticket's opening to an agent's first public reply, per
-- ticket, by the month it was opened.
with events as (

    select * from {{ ref('fct_ticket_events') }}

),

opened as (

    select ticket_id, account_id, priority, min(occurred_at_utc) as opened_at_utc
    from events
    where event_type = 'created'
    group by ticket_id, account_id, priority

),

replied as (

    select ticket_id, min(occurred_at_utc) as replied_at_utc
    from events
    where event_type = 'public_reply' and actor = 'agent'
    group by ticket_id

)

select
    date_trunc('month', opened.opened_at_utc)::date as period_start,
    opened.account_id,
    opened.ticket_id,
    opened.priority,
    round(epoch(replied.replied_at_utc - opened.opened_at_utc) / 3600.0, 2) as value
from opened
join replied on replied.ticket_id = opened.ticket_id
where {{ dh_metric_filters('first_response_hours', alias='opened') }}
