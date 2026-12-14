-- The open tickets at the end of the business date, oldest first within each priority: who holds each
-- (int_plover__assignment_periods), who it waits on, its age and age bucket, which targets it has missed,
-- and whether it has passed the handbook's escalation point. The duty lead works the morning from this
-- list; customer health counts an account's open tickets here.
with tickets as (

    select * from {{ ref('mart_support__tickets') }}
    where is_open

),

business as (

    select cast(business_date + interval 1 day as timestamp) as business_end_utc
    from {{ ref('int_calendar__business_date') }}

),

holders as (

    select periods.ticket_id, periods.assignee, periods.valid_from as held_since_utc
    from {{ ref('int_plover__assignment_periods') }} as periods
    cross join business
    where periods.valid_from < business.business_end_utc
      and periods.valid_to >= business.business_end_utc

),

buckets as (

    select * from {{ ref('int_support__age_buckets') }}

),

targets as (

    select priority, priority_rank from {{ ref('int_support__targets') }}

)

select
    tickets.ticket_id,
    tickets.account_id,
    tickets.priority,
    tickets.channel,
    tickets.opened_at_utc,
    tickets.age_hours,
    buckets.age_bucket,
    holders.assignee,
    holders.held_since_utc,
    tickets.waiting_on,
    tickets.first_response_sla,
    tickets.resolution_sla,
    tickets.was_escalated,
    row_number() over (
        partition by tickets.priority order by tickets.opened_at_utc, tickets.ticket_id
    ) as age_rank_in_priority,
    row_number() over (
        order by coalesce(targets.priority_rank, 9), tickets.was_escalated desc, tickets.opened_at_utc, tickets.ticket_id
    ) as work_order
from tickets
left join holders on holders.ticket_id = tickets.ticket_id
left join targets on targets.priority = tickets.priority
left join buckets
    on tickets.age_hours >= buckets.min_hours
    and (buckets.max_hours is null or tickets.age_hours < buckets.max_hours)
