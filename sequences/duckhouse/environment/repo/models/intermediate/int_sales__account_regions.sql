-- Each account's country and sales region, from the latest CRM export that holds the account: an account
-- the CRM no longer holds keeps the country it last had, so its territory periods keep their region after
-- it leaves. The region comes from the seed country_regions; a country it does not list is Other.
with snapshots as (

    select account_id, country, _drop_dt from {{ ref('stg_rookbook__accounts') }}

),

latest as (

    select account_id, country
    from snapshots
    {{ dh_latest('account_id', '_drop_dt desc') }}

),

regions as (

    select country, region from {{ ref('country_regions') }}

)

select
    latest.account_id,
    latest.country,
    coalesce(regions.region, 'Other') as region
from latest
left join regions on regions.country = latest.country
