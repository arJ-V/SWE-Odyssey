-- The currency each account is billed in, from the subscription lines billed to it (its Tallybird
-- customers, through the crosswalk; conventions C1). An account billed in more than one currency has none:
-- its movements carry no currency effect, and every change is expansion or contraction (ADR 0010).
with billed as (

    select account_id, customer_ref, currency from {{ ref('int_movements__billed_subscriptions') }}
    where account_id <> 'UNMAPPED'

)

select
    account_id,
    case when count(distinct currency) = 1 then min(currency) end as currency,
    cast(count(distinct customer_ref) as bigint) as billing_customers
from billed
group by account_id
