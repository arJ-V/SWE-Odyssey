-- Accounts whose health band changed from one month to the next (mart_cs__health_monthly): the band before
-- and after, whether it improved or worsened, and the score's change and the component that moved most.
-- An account's first month has no change. Churn risk reads the latest month's worsening from here.
with monthly as (

    select
        *,
        lag(month) over by_month as previous_month,
        lag(health_band) over by_month as previous_band,
        lag(band_order) over by_month as previous_band_order,
        lag(health_score) over by_month as previous_score,
        product_score - lag(product_score) over by_month as product_change,
        billing_score - lag(billing_score) over by_month as billing_change,
        payments_score - lag(payments_score) over by_month as payments_change,
        support_score - lag(support_score) over by_month as support_change
    from {{ ref('mart_cs__health_monthly') }}
    window by_month as (partition by account_id order by month)

)

select
    month,
    account_id,
    segment,
    owner_email,
    previous_band as from_band,
    health_band as to_band,
    case when band_order > previous_band_order then 'improved' else 'worsened' end as direction,
    cast(health_score - previous_score as decimal(5, 1)) as score_change,
    case greatest(abs(product_change), abs(billing_change), abs(payments_change), abs(support_change))
        when abs(product_change) then 'product'
        when abs(billing_change) then 'billing'
        when abs(payments_change) then 'payments'
        else 'support'
    end as main_component
from monthly
where previous_band is not null
  and previous_month = cast(month - interval 1 month as date)
  and health_band <> previous_band
