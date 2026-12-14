-- What support says about each account customer success looks after (mart_cs__accounts): over the last 13
-- weeks (mart_support__account_weekly), tickets opened, urgent or high ones and service targets missed; its
-- open tickets at the end of the business date (mart_support__backlog_current), the oldest one's age and
-- whether one has passed the escalation point; and the median hours to solve its tickets of the last 13
-- weeks. Tickets count for the account Plover's ticket names (conventions C1).
with accounts as (

    select account_id from {{ ref('mart_cs__accounts') }}

),

recent_weeks as (

    select cast(series.week_start as date) as week_start
    from generate_series(
        date_trunc('week', {{ dh_business_date() }}) - interval 12 week,
        date_trunc('week', {{ dh_business_date() }}),
        interval 7 day
    ) as series(week_start)

),

weekly as (

    select
        account_weekly.account_id,
        sum(account_weekly.opened_tickets) as opened_tickets_13w,
        sum(account_weekly.urgent_or_high_tickets) as urgent_or_high_tickets_13w,
        sum(account_weekly.missed_targets) as missed_targets_13w
    from {{ ref('mart_support__account_weekly') }} as account_weekly
    join recent_weeks on recent_weeks.week_start = account_weekly.week_start
    group by account_weekly.account_id

),

open_now as (

    select
        account_id,
        count(*) as open_tickets,
        max(age_hours) as oldest_open_age_hours,
        bool_or(was_escalated) as has_escalated_ticket
    from {{ ref('mart_support__backlog_current') }}
    group by account_id

),

solve_times as (

    select tickets.account_id, median(tickets.hours_to_solve) as median_hours_to_solve_13w
    from {{ ref('mart_support__tickets') }} as tickets
    join recent_weeks on recent_weeks.week_start = tickets.opened_week
    where not tickets.is_open
    group by tickets.account_id

)

select
    accounts.account_id,
    cast(coalesce(weekly.opened_tickets_13w, 0) as bigint) as opened_tickets_13w,
    cast(coalesce(weekly.urgent_or_high_tickets_13w, 0) as bigint) as urgent_or_high_tickets_13w,
    cast(coalesce(weekly.missed_targets_13w, 0) as bigint) as missed_targets_13w,
    cast(coalesce(open_now.open_tickets, 0) as bigint) as open_tickets,
    open_now.oldest_open_age_hours,
    coalesce(open_now.has_escalated_ticket, false) as has_escalated_ticket,
    round(solve_times.median_hours_to_solve_13w, 2) as median_hours_to_solve_13w
from accounts
left join weekly on weekly.account_id = accounts.account_id
left join open_now on open_now.account_id = accounts.account_id
left join solve_times on solve_times.account_id = accounts.account_id
