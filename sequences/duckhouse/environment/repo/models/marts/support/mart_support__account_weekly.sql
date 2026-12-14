-- Support per account and ISO week: tickets opened, of them urgent or high, tickets solved, targets missed
-- that fell due in the week (mart_support__sla_breaches), and tickets still open at the week's end (or at the
-- end of the business date, for its week). Customer health and the account view read an account's support
-- load from here, under the account Plover's ticket names (conventions C1); UNMAPPED is support no account
-- owns.
with tickets as (

    select * from {{ ref('mart_support__tickets') }}

),

business as (

    select business_date from {{ ref('int_calendar__business_date') }}

),

weeks as (

    select cast(series.week_start as date) as week_start
    from (select min(opened_week) as first_week from tickets) as bounds,
        generate_series(bounds.first_week, date_trunc('week', {{ dh_business_date() }}), interval 7 day)
            as series(week_start)

),

opened as (

    select
        opened_week as week_start,
        account_id,
        count(*) as opened_tickets,
        count(*) filter (where priority in ('urgent', 'high')) as urgent_or_high_tickets
    from tickets
    group by 1, 2

),

solved as (

    select date_trunc('week', solved_at_utc)::date as week_start, account_id, count(*) as solved_tickets
    from tickets
    where solved_at_utc is not null
    group by 1, 2

),

breached as (

    select breach_week as week_start, account_id, count(*) as missed_targets
    from {{ ref('mart_support__sla_breaches') }}
    group by 1, 2

),

open_at_end as (

    select weeks.week_start, tickets.account_id, count(*) as open_tickets
    from weeks
    cross join business
    join tickets
        on tickets.opened_at_utc < least(weeks.week_start + interval 7 day, business.business_date + interval 1 day)
        and (
            tickets.solved_at_utc is null
            or tickets.solved_at_utc >= least(weeks.week_start + interval 7 day, business.business_date + interval 1 day)
        )
    group by 1, 2

),

keys as (

    select week_start, account_id from opened
    union
    select week_start, account_id from solved
    union
    select week_start, account_id from breached
    union
    select week_start, account_id from open_at_end

)

select
    keys.week_start,
    keys.account_id,
    cast(coalesce(opened.opened_tickets, 0) as bigint) as opened_tickets,
    cast(coalesce(opened.urgent_or_high_tickets, 0) as bigint) as urgent_or_high_tickets,
    cast(coalesce(solved.solved_tickets, 0) as bigint) as solved_tickets,
    cast(coalesce(breached.missed_targets, 0) as bigint) as missed_targets,
    cast(coalesce(open_at_end.open_tickets, 0) as bigint) as open_tickets
from keys
join weeks on weeks.week_start = keys.week_start
left join opened on opened.week_start = keys.week_start and opened.account_id = keys.account_id
left join solved on solved.week_start = keys.week_start and solved.account_id = keys.account_id
left join breached on breached.week_start = keys.week_start and breached.account_id = keys.account_id
left join open_at_end on open_at_end.week_start = keys.week_start and open_at_end.account_id = keys.account_id
