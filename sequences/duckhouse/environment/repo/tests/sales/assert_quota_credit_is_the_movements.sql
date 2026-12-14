-- Every MRR movement a seller moves is credited exactly once: per month, the credited movements add up to
-- revenue movements' new, reactivation, expansion, contraction and churn, and per quarter the owners'
-- attainment rows add up to the credit. Returns each month or quarter that does not.
with movements as (

    select month, sum(mrr_change_usd) as moved_usd
    from {{ ref('mart_movements__mrr_movements') }}
    where movement_type in ('new', 'reactivation', 'expansion', 'contraction', 'churn')
    group by month

),

credit as (

    select month, quarter_start, sum(mrr_change_usd) as credited_usd
    from {{ ref('mart_sales__mrr_credit') }}
    group by month, quarter_start

),

quarters as (

    select quarter_start, sum(net_new_mrr_usd) as attained_usd
    from {{ ref('mart_sales__quota_attainment') }}
    group by quarter_start

)

select 'month' as level, coalesce(movements.month, credit.month) as period_start,
    movements.moved_usd as expected_usd, credit.credited_usd as actual_usd
from movements
full join credit on credit.month = movements.month
where coalesce(movements.moved_usd, 0) <> coalesce(credit.credited_usd, 0)
union all
select 'quarter', credit_q.quarter_start, credit_q.credited_usd, quarters.attained_usd
from (select quarter_start, sum(credited_usd) as credited_usd from credit group by quarter_start) as credit_q
full join quarters on quarters.quarter_start = credit_q.quarter_start
where coalesce(credit_q.credited_usd, 0) <> coalesce(quarters.attained_usd, 0)
