-- Accounts as the CRM has them today.
with accounts as (

    select * from {{ ref('int_accounts__current') }}

),

regions as (

    select * from {{ ref('country_regions') }}

)

select
    accounts.account_id,
    accounts.account_name,
    accounts.domain,
    accounts.segment,
    accounts.owner_email,
    accounts.country,
    coalesce(regions.region, 'Other') as region,
    accounts.billing_ref,
    coalesce(accounts.segment = 'Internal', false) as is_internal,
    accounts.created_at_utc,
    accounts.churned_on
from accounts
left join regions on regions.country = accounts.country
