-- Sales' book: every customer account with its owner, recent revenue and support load.
with accounts as (

    select * from {{ ref('dim_accounts') }}
    where not is_internal

),

recent as (

    select account_id, sum(value) as revenue_usd
    from {{ ref('mtr_net_revenue') }}
    where period_start > date_trunc('month', {{ dh_business_date() }}) - interval 3 month
    group by account_id

),

open_tickets as (

    select account_id, count(*) as open_tickets
    from {{ ref('stg_plover__tickets') }}
    where solved_at_utc is null
    group by account_id

)

select
    accounts.account_id,
    accounts.account_name,
    accounts.owner_email,
    accounts.segment,
    accounts.region,
    cast(coalesce(recent.revenue_usd, 0) as decimal(18, 2)) as trailing_3m_revenue_usd,
    coalesce(open_tickets.open_tickets, 0) as open_tickets
from accounts
left join recent on recent.account_id = accounts.account_id
left join open_tickets on open_tickets.account_id = accounts.account_id
