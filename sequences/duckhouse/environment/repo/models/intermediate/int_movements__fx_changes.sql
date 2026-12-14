-- Finance's month rates next to the rate of the month before, per currency: what revalues an unchanged
-- book of foreign-currency MRR from one month to the next (ADR 0010, the currency effect).
with rates as (

    select month, currency, usd_per_unit from {{ ref('fx_monthly') }}

)

select
    month,
    currency,
    usd_per_unit,
    lag(usd_per_unit) over (partition by currency order by month) as previous_usd_per_unit
from rates
