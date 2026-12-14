-- Quota attainment per owner and quarter, on MRR (int_sales__quota_plan). An owner's quota is, over the
-- accounts in their book at the quarter's start (the book of the month before the quarter, or of the
-- quarter's first month for the first reporting quarter), each account's MRR then times its segment's
-- expansion rate, plus the new-business target of the largest segment they hold. What counts against it is
-- the MRR movements credited to them in the quarter (mart_sales__mrr_credit): won (new and reactivation),
-- expansion, contraction and churn. A quarter in progress is reported to date.
with months as (

    select month, previous_month, is_first_month, measured_at_utc from {{ ref('int_movements__months') }}

),

quarters as (

    select
        date_trunc('quarter', month)::date as quarter_start,
        min(month) as first_month,
        count(*) as months_reported,
        count(*) = 3 as is_complete
    from months
    group by 1

),

opening_months as (

    -- The month whose closing book opens the quarter: the one before it, or the first one reported.
    select
        quarters.quarter_start,
        quarters.months_reported,
        quarters.is_complete,
        case when months.is_first_month then months.month else months.previous_month end as opening_month
    from quarters
    join months on months.month = quarters.first_month

),

opening_book as (

    select
        opening_months.quarter_start,
        periods.owner_email,
        periods.account_id
    from opening_months
    join months on months.month = opening_months.opening_month
    join {{ ref('mart_sales__ownership_periods') }} as periods
        on periods.valid_from < months.measured_at_utc
        and months.measured_at_utc <= periods.valid_to

),

segments as (

    select opening_months.quarter_start, history.account_id, history.segment
    from opening_months
    join months on months.month = opening_months.opening_month
    join {{ ref('mart_sales__territory_history') }} as history
        on history.valid_from < months.measured_at_utc
        and months.measured_at_utc <= history.valid_to

),

balances as (

    select opening_months.quarter_start, account_months.account_id, account_months.closing_mrr_usd
    from opening_months
    join {{ ref('mart_movements__account_months') }} as account_months
        on account_months.month = opening_months.opening_month

),

plan as (

    select * from {{ ref('int_sales__quota_plan') }}

),

quotas as (

    select
        opening_book.quarter_start,
        opening_book.owner_email,
        count(*) as opening_accounts,
        sum(coalesce(balances.closing_mrr_usd, 0)) as opening_book_mrr_usd,
        sum(coalesce(balances.closing_mrr_usd, 0) * coalesce(plan.expansion_rate, 0)) as expansion_quota_usd,
        arg_min(plan.new_business_usd, plan.segment_order) as new_business_quota_usd
    from opening_book
    left join segments
        on segments.quarter_start = opening_book.quarter_start and segments.account_id = opening_book.account_id
    left join balances
        on balances.quarter_start = opening_book.quarter_start and balances.account_id = opening_book.account_id
    left join plan on plan.segment = segments.segment
    group by opening_book.quarter_start, opening_book.owner_email

),

credited as (

    select
        quarter_start,
        credited_owner_email as owner_email,
        sum(mrr_change_usd) filter (where movement_type in ('new', 'reactivation')) as won_mrr_usd,
        sum(mrr_change_usd) filter (where movement_type = 'expansion') as expansion_mrr_usd,
        sum(mrr_change_usd) filter (where movement_type = 'contraction') as contraction_mrr_usd,
        sum(mrr_change_usd) filter (where movement_type = 'churn') as churned_mrr_usd,
        sum(mrr_change_usd) as net_new_mrr_usd
    from {{ ref('mart_sales__mrr_credit') }}
    group by 1, 2

),

keys as (

    select quarter_start, owner_email from quotas
    union
    select quarter_start, owner_email from credited

),

scored as (

    select
        keys.quarter_start,
        keys.owner_email,
        opening_months.months_reported,
        opening_months.is_complete,
        coalesce(quotas.opening_accounts, 0) as opening_accounts,
        coalesce(quotas.opening_book_mrr_usd, 0) as opening_book_mrr_usd,
        coalesce(quotas.expansion_quota_usd, 0) + coalesce(quotas.new_business_quota_usd, 0) as quota_usd,
        coalesce(credited.won_mrr_usd, 0) as won_mrr_usd,
        coalesce(credited.expansion_mrr_usd, 0) as expansion_mrr_usd,
        coalesce(credited.contraction_mrr_usd, 0) as contraction_mrr_usd,
        coalesce(credited.churned_mrr_usd, 0) as churned_mrr_usd,
        coalesce(credited.net_new_mrr_usd, 0) as net_new_mrr_usd
    from keys
    join opening_months on opening_months.quarter_start = keys.quarter_start
    left join quotas on quotas.quarter_start = keys.quarter_start and quotas.owner_email = keys.owner_email
    left join credited on credited.quarter_start = keys.quarter_start and credited.owner_email = keys.owner_email

)

select
    quarter_start,
    owner_email,
    cast(months_reported as integer) as months_reported,
    is_complete,
    cast(opening_accounts as bigint) as opening_accounts,
    cast(opening_book_mrr_usd as decimal(18, 2)) as opening_book_mrr_usd,
    cast(quota_usd as decimal(18, 2)) as quota_usd,
    cast(won_mrr_usd as decimal(18, 2)) as won_mrr_usd,
    cast(expansion_mrr_usd as decimal(18, 2)) as expansion_mrr_usd,
    cast(contraction_mrr_usd as decimal(18, 2)) as contraction_mrr_usd,
    cast(churned_mrr_usd as decimal(18, 2)) as churned_mrr_usd,
    cast(net_new_mrr_usd as decimal(18, 2)) as net_new_mrr_usd,
    cast(round(net_new_mrr_usd / nullif(quota_usd, 0), 4) as double) as attainment,
    case when owner_email = 'house' then null
        else rank() over (partition by quarter_start, owner_email = 'house' order by net_new_mrr_usd desc)
    end as net_new_rank
from scored
