-- Every service target a ticket missed (int_support__targets): one row per ticket and target
-- (first_response, resolution) that was met late or is overdue at the end of the business date, with when
-- it fell due, when it was met (empty while overdue) and how many hours late it is or was. The breach
-- history and weekly pages, the account view and customer health count breaches from here.
with tickets as (

    select * from {{ ref('mart_support__tickets') }}

),

business as (

    select cast(business_date + interval 1 day as timestamp) as business_end_utc
    from {{ ref('int_calendar__business_date') }}

),

targets as (

    select
        ticket_id, account_id, priority, channel, opened_at_utc, current_assignee,
        'first_response' as target,
        first_response_due_at_utc as due_at_utc,
        first_agent_reply_at_utc as met_at_utc,
        first_response_sla as sla_state
    from tickets
    union all
    select
        ticket_id, account_id, priority, channel, opened_at_utc, current_assignee,
        'resolution' as target,
        resolution_due_at_utc as due_at_utc,
        solved_at_utc as met_at_utc,
        resolution_sla as sla_state
    from tickets

)

select
    targets.ticket_id,
    targets.target,
    targets.account_id,
    targets.priority,
    targets.channel,
    targets.opened_at_utc,
    targets.due_at_utc,
    targets.met_at_utc,
    targets.met_at_utc is null as is_overdue,
    date_trunc('week', targets.due_at_utc)::date as breach_week,
    targets.current_assignee,
    round(epoch(coalesce(targets.met_at_utc, business.business_end_utc) - targets.due_at_utc) / 3600.0, 2) as hours_late
from targets
cross join business
where targets.sla_state = 'breached'
