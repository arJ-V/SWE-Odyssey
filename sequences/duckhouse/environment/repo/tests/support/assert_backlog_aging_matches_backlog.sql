-- The backlog by age holds the same tickets as the backlog page: per day and priority, its buckets add up to
-- mart_support__backlog_daily's open tickets. Returns each day and priority where they differ.
with aging as (

    select day, priority, sum(open_tickets) as open_tickets
    from {{ ref('mart_support__backlog_aging') }}
    group by day, priority

),

backlog as (

    select day, priority, open_tickets from {{ ref('mart_support__backlog_daily') }}

)

select
    coalesce(aging.day, backlog.day) as day,
    coalesce(aging.priority, backlog.priority) as priority,
    aging.open_tickets as aging_open_tickets,
    backlog.open_tickets as backlog_open_tickets
from aging
full join backlog on backlog.day = aging.day and backlog.priority = aging.priority
where coalesce(aging.open_tickets, 0) <> coalesce(backlog.open_tickets, 0)
