-- The accounts in the CRM's latest export, as they stand there.
with snapshots as (

    select * from {{ ref('stg_rookbook__accounts') }}

)

select
    account_id,
    account_name,
    domain,
    segment,
    owner_email,
    country,
    billing_ref,
    created_at_utc,
    updated_at_utc,
    churned_on
from snapshots
where _drop_dt = (select max(_drop_dt) from snapshots)
