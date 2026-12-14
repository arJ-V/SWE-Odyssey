-- The accounts customer success looks after: one row per customer account the CRM holds today, as the
-- account history's current period has it (dim_accounts__history, ADR 0006: status not `deleted`), our own
-- accounts left out. Its name and region are the CRM's today (dim_accounts), its territory sales operations'
-- (mart_sales__territory_history), and it has been a customer since the account history's first period.
-- Every customer-health model is one row per account of this list, so health, churn risk and the account view
-- never show an account the CRM no longer holds.
with history as (

    select account_id, valid_from, valid_to, status, segment, owner_email
    from {{ ref('dim_accounts__history') }}

),

current_periods as (

    select * from history
    where valid_to = timestamp '9999-12-31 00:00:00'
      and status <> 'deleted'

),

first_periods as (

    select account_id, min(valid_from) as customer_since_utc from history group by account_id

),

accounts as (

    select account_id, account_name, region, is_internal from {{ ref('dim_accounts') }}

),

territory as (

    select account_id, territory from {{ ref('mart_sales__territory_history') }} where is_current

),

business as (

    select business_date from {{ ref('int_calendar__business_date') }}

)

select
    current_periods.account_id,
    accounts.account_name,
    current_periods.status,
    current_periods.valid_from as status_since_utc,
    current_periods.segment,
    accounts.region,
    territory.territory,
    current_periods.owner_email,
    first_periods.customer_since_utc,
    date_diff('day', first_periods.customer_since_utc::date, business.business_date) as tenure_days
from current_periods
cross join business
join first_periods on first_periods.account_id = current_periods.account_id
left join accounts on accounts.account_id = current_periods.account_id
left join territory on territory.account_id = current_periods.account_id
where not coalesce(accounts.is_internal, false)
