-- The aging page of the receivables dashboard (ADR 0011): per month and aging bucket, what was owed, by
-- how many invoices and accounts, and the bucket's share of everything owed then. Every bucket shows in
-- every month, empty ones with zero.
with months as (

    select month from {{ ref('int_movements__months') }}

),

buckets as (

    select bucket, bucket_order from {{ ref('int_ar__aging_buckets') }}

),

states as (

    select month, bucket, invoice_id, account_id, outstanding_usd from {{ ref('int_ar__invoice_states') }}

),

totals as (

    select month, bucket, count(*) as open_invoices, count(distinct account_id) as accounts, sum(outstanding_usd) as outstanding_usd
    from states
    group by month, bucket

),

grid as (

    select months.month, buckets.bucket, buckets.bucket_order
    from months
    cross join buckets

)

select
    grid.month,
    grid.bucket,
    grid.bucket_order,
    cast(coalesce(totals.open_invoices, 0) as bigint) as open_invoices,
    cast(coalesce(totals.accounts, 0) as bigint) as accounts,
    cast(coalesce(totals.outstanding_usd, 0) as decimal(18, 2)) as outstanding_usd,
    cast(round(
        coalesce(totals.outstanding_usd, 0) / nullif(sum(totals.outstanding_usd) over (partition by grid.month), 0),
        4) as double) as share_of_outstanding
from grid
left join totals on totals.month = grid.month and totals.bucket = grid.bucket
