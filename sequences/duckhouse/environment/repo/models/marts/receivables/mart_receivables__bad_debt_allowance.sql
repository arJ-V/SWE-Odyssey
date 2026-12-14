-- The bad-debt allowance per account and month (ADR 0011): what finance reserves against what it may
-- never collect. The allowance is on the revenue part of what is owed (tax on an invoice never paid is
-- reclaimed from the tax authority, so it is not a loss): an invoice Tallybird marked uncollectible is
-- reserved in full (specific), every other one at its aging bucket's rate (general).
with states as (

    select month, account_id, bucket, is_doubtful, outstanding_revenue_usd from {{ ref('int_ar__invoice_states') }}

),

buckets as (

    select bucket, reserve_rate from {{ ref('int_ar__aging_buckets') }}

),

reserved as (

    select
        states.month,
        states.account_id,
        states.outstanding_revenue_usd,
        case when states.is_doubtful then states.outstanding_revenue_usd else 0 end as specific_usd,
        case when states.is_doubtful then 0 else round(states.outstanding_revenue_usd * buckets.reserve_rate, 2) end as general_usd
    from states
    join buckets on buckets.bucket = states.bucket

)

select
    month,
    account_id,
    cast(sum(outstanding_revenue_usd) as decimal(18, 2)) as outstanding_revenue_usd,
    cast(sum(specific_usd) as decimal(18, 2)) as specific_allowance_usd,
    cast(sum(general_usd) as decimal(18, 2)) as general_allowance_usd,
    cast(sum(specific_usd) + sum(general_usd) as decimal(18, 2)) as allowance_usd
from reserved
group by month, account_id
