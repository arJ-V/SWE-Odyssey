-- MRR for finance's workbook (exports/finance_workbook_mrr.yml, ADR 0013): per month, account and plan, the
-- MRR at the month's open and close, as revenue movements report it (ADR 0010: one basis), and whether
-- finance has closed the month. The workbook is where finance reviews MRR before it signs. Plans are ours
-- (seeds/plan_catalog.csv).
with plan_months as (

    select month, account_id, plan_code, opening_mrr_usd, closing_mrr_usd
    from {{ ref('mart_movements__account_plan_months') }}

),

months as (

    select month, is_closed from {{ ref('int_movements__months') }}

)

select
    plan_months.month,
    plan_months.account_id,
    plan_months.plan_code,
    months.is_closed,
    plan_months.opening_mrr_usd,
    plan_months.closing_mrr_usd
from plan_months
join months on months.month = plan_months.month
