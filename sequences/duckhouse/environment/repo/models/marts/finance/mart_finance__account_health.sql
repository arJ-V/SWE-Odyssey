-- Per account and month: what the account brought in, how much support it needed and how active it
-- was, with a health flag for the finance pack.
with months as (

    select month from {{ ref('int_calendar__months') }}

),

revenue as (

    select period_start as month, account_id, sum(value) as net_revenue_usd
    from {{ ref('mtr_net_revenue') }}
    group by 1, 2

),

tickets as (

    select period_start as month, account_id, sum(value) as tickets_opened
    from {{ ref('mtr_tickets_opened') }}
    group by 1, 2

),

activity as (

    select date_trunc('month', period_start)::date as month, account_id, count(*) as active_weeks
    from {{ ref('mtr_active_accounts') }}
    group by 1, 2

),

keys as (

    select month, account_id from revenue
    union
    select month, account_id from tickets
    union
    select month, account_id from activity

),

accounts as (

    select account_id, account_name, segment from {{ ref('dim_accounts') }}

)

select
    cast(keys.month as date) as month,
    keys.account_id,
    accounts.account_name,
    accounts.segment,
    cast(coalesce(revenue.net_revenue_usd, 0) as decimal(18, 2)) as net_revenue_usd,
    cast(coalesce(tickets.tickets_opened, 0) as bigint) as tickets_opened,
    cast(coalesce(activity.active_weeks, 0) as bigint) as active_weeks,
    case
        when coalesce(activity.active_weeks, 0) = 0 then 'red'
        when coalesce(tickets.tickets_opened, 0) > 2 * coalesce(activity.active_weeks, 0) then 'amber'
        else 'green'
    end as health
from keys
join months on months.month = keys.month
left join revenue on revenue.month = keys.month and revenue.account_id = keys.account_id
left join tickets on tickets.month = keys.month and tickets.account_id = keys.account_id
left join activity on activity.month = keys.month and activity.account_id = keys.account_id
left join accounts on accounts.account_id = keys.account_id
