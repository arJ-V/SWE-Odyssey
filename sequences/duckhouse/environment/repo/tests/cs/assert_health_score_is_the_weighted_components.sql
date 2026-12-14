-- A health score is its components weighted by int_cs__health_components (whose weights add up to one), and its
-- band is the band whose range holds it. Returns each account whose score or band is not.
with weights as (

    select
        sum(weight) as total_weight,
        max(weight) filter (where component = 'product') as product_weight,
        max(weight) filter (where component = 'billing') as billing_weight,
        max(weight) filter (where component = 'payments') as payments_weight,
        max(weight) filter (where component = 'support') as support_weight
    from {{ ref('int_cs__health_components') }}

),

scores as (

    select
        health.account_id,
        health.health_score,
        health.health_band,
        health.product_score * weights.product_weight
            + health.billing_score * weights.billing_weight
            + health.payments_score * weights.payments_weight
            + health.support_score * weights.support_weight as expected_score,
        weights.total_weight
    from {{ ref('mart_cs__health_scores') }} as health
    cross join weights

),

bands as (

    select * from {{ ref('int_cs__health_bands') }}

)

select scores.*, bands.health_band as expected_band
from scores
left join bands on scores.health_score >= bands.min_score and scores.health_score < bands.max_score
where scores.total_weight <> 1
   or abs(scores.health_score - scores.expected_score) > 0.05
   or bands.health_band is distinct from scores.health_band
