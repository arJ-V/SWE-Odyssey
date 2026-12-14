-- One row per support ticket, as its events in the fact have it at the end of the business date
-- (conventions C4): when it was opened, first assigned, first answered by an agent and solved; who held it
-- and how often it changed hands; its channel and Plover's status; and its two service targets
-- (int_support__targets) with whether each was met, breached or is still running. Every support page and
-- customer health read tickets from here.
--
-- A target is breached when it was met late, or when it is still unmet after its due instant. Hours are
-- elapsed hours. Events dated after the business date are not counted (they arrive with the next drop).
with business as (

    select cast(business_date + interval 1 day as timestamp) as business_end_utc
    from {{ ref('int_calendar__business_date') }}

),

events as (

    select events.*
    from {{ ref('fct_ticket_events') }} as events
    cross join business
    where events.occurred_at_utc < business.business_end_utc

),

tickets as (

    select
        ticket_id,
        any_value(account_id) as account_id,
        any_value(priority) as priority,
        min(occurred_at_utc) filter (where event_type = 'created') as opened_at_utc,
        min(occurred_at_utc) filter (where event_type = 'assigned') as first_assigned_at_utc,
        min(occurred_at_utc) filter (where event_type = 'public_reply' and actor = 'agent') as first_agent_reply_at_utc,
        max(occurred_at_utc) filter (where event_type = 'public_reply' and actor = 'customer') as last_customer_reply_at_utc,
        max(occurred_at_utc) filter (where event_type = 'public_reply') as last_public_reply_at_utc,
        min(occurred_at_utc) filter (where event_type = 'solved') as solved_at_utc,
        count(*) filter (where event_type = 'assigned') as assignments,
        count(distinct assignee) filter (where event_type = 'assigned') as agents_involved,
        count(*) filter (where event_type = 'public_reply' and actor = 'agent') as agent_replies,
        count(*) filter (where event_type = 'public_reply' and actor = 'customer') as customer_replies,
        arg_max(assignee, occurred_at_utc) filter (where event_type in ('assigned', 'solved')) as current_assignee,
        arg_max(actor, occurred_at_utc) filter (where event_type = 'public_reply') as last_reply_actor
    from events
    group by ticket_id

),

plover as (

    select ticket_id, channel, status as plover_status from {{ ref('stg_plover__tickets') }}

),

targets as (

    select * from {{ ref('int_support__targets') }}

),

timed as (

    select
        tickets.*,
        plover.channel,
        plover.plover_status,
        tickets.opened_at_utc + to_hours(targets.first_reply_target_hours) as first_response_due_at_utc,
        tickets.opened_at_utc + to_hours(targets.solve_target_hours) as resolution_due_at_utc,
        tickets.opened_at_utc + to_hours(targets.escalate_after_hours) as escalation_at_utc,
        business.business_end_utc
    from tickets
    cross join business
    left join plover on plover.ticket_id = tickets.ticket_id
    left join targets on targets.priority = tickets.priority
    -- A ticket whose creation has not arrived yet is not a ticket for these pages.
    where tickets.opened_at_utc is not null

)

select
    ticket_id,
    account_id,
    priority,
    coalesce(channel, 'unknown') as channel,
    plover_status,
    opened_at_utc,
    date_trunc('week', opened_at_utc)::date as opened_week,
    date_trunc('month', opened_at_utc)::date as opened_month,
    first_assigned_at_utc,
    first_agent_reply_at_utc,
    last_customer_reply_at_utc,
    solved_at_utc,
    solved_at_utc is null as is_open,
    cast(assignments as bigint) as assignments,
    cast(greatest(assignments - 1, 0) as bigint) as handoffs,
    cast(agents_involved as bigint) as agents_involved,
    cast(agent_replies as bigint) as agent_replies,
    cast(customer_replies as bigint) as customer_replies,
    current_assignee,
    -- Who the ticket waits on: the agent until an agent has answered the customer's latest message.
    case
        when solved_at_utc is not null then 'nobody'
        when first_agent_reply_at_utc is null or last_reply_actor = 'customer' then 'agent'
        else 'customer'
    end as waiting_on,
    round(epoch(first_agent_reply_at_utc - opened_at_utc) / 3600.0, 2) as hours_to_first_reply,
    round(epoch(solved_at_utc - opened_at_utc) / 3600.0, 2) as hours_to_solve,
    round(epoch(coalesce(solved_at_utc, business_end_utc) - opened_at_utc) / 3600.0, 2) as age_hours,
    first_response_due_at_utc,
    resolution_due_at_utc,
    case
        when first_response_due_at_utc is null then 'no_target'
        when first_agent_reply_at_utc is not null and first_agent_reply_at_utc <= first_response_due_at_utc then 'met'
        when first_agent_reply_at_utc is not null then 'breached'
        when business_end_utc > first_response_due_at_utc then 'breached'
        else 'running'
    end as first_response_sla,
    case
        when resolution_due_at_utc is null then 'no_target'
        when solved_at_utc is not null and solved_at_utc <= resolution_due_at_utc then 'met'
        when solved_at_utc is not null then 'breached'
        when business_end_utc > resolution_due_at_utc then 'breached'
        else 'running'
    end as resolution_sla,
    coalesce(escalation_at_utc < coalesce(solved_at_utc, business_end_utc), false) as was_escalated
from timed
