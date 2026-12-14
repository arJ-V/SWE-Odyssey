-- Aging by sales segment (ADR 0011): per month, segment and bucket, what was owed. An account is in the
-- segment the account history gives it at the instant the month is measured at
-- (mart_movements__account_status_months), the same instant the aging is measured at; what no account
-- owns, and an account the history does not hold then, is `Unattributed`.
with states as (

    select month, account_id, bucket, bucket_order, invoice_id, outstanding_usd from {{ ref('int_ar__invoice_states') }}

),

segments as (

    select month, account_id, segment from {{ ref('mart_movements__account_status_months') }}

)

select
    states.month,
    coalesce(segments.segment, 'Unattributed') as segment,
    states.bucket,
    min(states.bucket_order) as bucket_order,
    cast(count(distinct states.account_id) as bigint) as accounts,
    cast(count(*) as bigint) as open_invoices,
    cast(sum(states.outstanding_usd) as decimal(18, 2)) as outstanding_usd
from states
left join segments on segments.month = states.month and segments.account_id = states.account_id
group by states.month, coalesce(segments.segment, 'Unattributed'), states.bucket
