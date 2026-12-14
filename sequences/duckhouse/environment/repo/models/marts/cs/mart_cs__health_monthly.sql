-- Customer health month by month: for every customer account the CRM held when the month's MRR was measured
-- (mart_movements__account_status_months: status not `deleted`; our own accounts left out), the same four
-- components as mart_cs__health_scores, scored from what the month shows:
--
--   product   the share of the month's reporting weeks the metric active_accounts counted the account active
--             (mart_product__account_activity_weekly), times 100;
--   billing   from the month's opening and closing MRR (mart_movements__account_months), as the current
--             score reads three months: 50 before the account ever paid, 0 once it paid and stopped, 100 when
--             it grew, 80 when it held, less as it shrank (at least 20);
--   payments  from what the account owed past due at the month's instant (mart_receivables__ar_aging), as
--             the current score (no credit holds: they are known only at the business date);
--   support   100, less 10 for each target missed in the month's weeks (at most 50), less 5 for each urgent or
--             high ticket opened (at most 25).
--
-- The band changes and the churn-risk backtest read the months from here.
with months as (

    select month from {{ ref('int_movements__months') }}

),

held as (

    select status_months.month, status_months.account_id, status_months.segment, status_months.owner_email
    from {{ ref('mart_movements__account_status_months') }} as status_months
    where status_months.status <> 'deleted'
      and status_months.account_id not in (select account_id from {{ ref('dim_accounts') }} where is_internal)

),

weeks as (

    select month, count(*) as reporting_weeks from {{ ref('int_product__weeks') }} group by month

),

product as (

    select date_trunc('month', week_start)::date as month, account_id, count(*) filter (where is_active) as active_weeks
    from {{ ref('mart_product__account_activity_weekly') }}
    group by 1, 2

),

billing as (

    select month, account_id, opening_mrr_usd, closing_mrr_usd, had_mrr_before
    from {{ ref('mart_movements__account_months') }}

),

payments as (

    select month, account_id, past_due_usd, oldest_days_past_due from {{ ref('mart_receivables__ar_aging') }}

),

support as (

    select
        date_trunc('month', week_start)::date as month,
        account_id,
        sum(missed_targets) as missed_targets,
        sum(urgent_or_high_tickets) as urgent_or_high_tickets
    from {{ ref('mart_support__account_weekly') }}
    group by 1, 2

),

weights as (

    select
        max(weight) filter (where component = 'product') as product_weight,
        max(weight) filter (where component = 'billing') as billing_weight,
        max(weight) filter (where component = 'payments') as payments_weight,
        max(weight) filter (where component = 'support') as support_weight
    from {{ ref('int_cs__health_components') }}

),

scored as (

    select
        held.month,
        held.account_id,
        held.segment,
        held.owner_email,
        coalesce(billing.closing_mrr_usd, 0) as closing_mrr_usd,
        least(100, 100.0 * coalesce(product.active_weeks, 0) / nullif(weeks.reporting_weeks, 0)) as product_score,
        case
            when billing.account_id is null then 50
            when billing.closing_mrr_usd <= 0 then 0
            when not billing.had_mrr_before or billing.closing_mrr_usd > billing.opening_mrr_usd then 100
            when billing.closing_mrr_usd = billing.opening_mrr_usd or billing.opening_mrr_usd <= 0 then 80
            else greatest(20, 80 + 100 * (billing.closing_mrr_usd - billing.opening_mrr_usd) / billing.opening_mrr_usd)
        end as billing_score,
        case
            when payments.oldest_days_past_due > 60 then 25
            when payments.oldest_days_past_due > 30 then 50
            when payments.past_due_usd > 0 then 75
            else 100
        end as payments_score,
        greatest(0,
            100
            - least(50, 10 * coalesce(support.missed_targets, 0))
            - least(25, 5 * coalesce(support.urgent_or_high_tickets, 0))
        ) as support_score
    from held
    join months on months.month = held.month
    left join weeks on weeks.month = held.month
    left join product on product.month = held.month and product.account_id = held.account_id
    left join billing on billing.month = held.month and billing.account_id = held.account_id
    left join payments on payments.month = held.month and payments.account_id = held.account_id
    left join support on support.month = held.month and support.account_id = held.account_id

),

totals as (

    select
        scored.*,
        coalesce(scored.product_score, 0) * weights.product_weight
            + scored.billing_score * weights.billing_weight
            + scored.payments_score * weights.payments_weight
            + scored.support_score * weights.support_weight as health_score
    from scored
    cross join weights

),

bands as (

    select * from {{ ref('int_cs__health_bands') }}

)

select
    totals.month,
    totals.account_id,
    totals.segment,
    totals.owner_email,
    cast(totals.closing_mrr_usd as decimal(18, 2)) as closing_mrr_usd,
    cast(coalesce(totals.product_score, 0) as decimal(5, 1)) as product_score,
    cast(totals.billing_score as decimal(5, 1)) as billing_score,
    cast(totals.payments_score as decimal(5, 1)) as payments_score,
    cast(totals.support_score as decimal(5, 1)) as support_score,
    cast(round(totals.health_score, 1) as decimal(5, 1)) as health_score,
    bands.health_band,
    bands.band_order
from totals
join bands on round(totals.health_score, 1) >= bands.min_score and round(totals.health_score, 1) < bands.max_score
