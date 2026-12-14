-- What billing says about each account customer success looks after (mart_cs__accounts): its MRR now and
-- three months before (revenue movements' closing balances, ADR 0010, under today's accounts), its lifecycle
-- (mart_movements__account_lifetimes), what it owes and how it pays (receivables, ADR 0011): past due,
-- the oldest invoice's days past due, a credit hold, and the share of its invoices paid late over the last
-- six months. An account with no billing has empty MRR and zero balances.
with accounts as (

    select account_id from {{ ref('mart_cs__accounts') }}

),

latest as (

    select max(month) as month from {{ ref('int_movements__months') }}

),

balances as (

    select account_months.account_id, account_months.month, account_months.closing_mrr_usd
    from {{ ref('mart_movements__account_months') }} as account_months
    cross join latest
    where account_months.month in (latest.month, cast(latest.month - interval 3 month as date))

),

lifetimes as (

    select account_id, first_mrr_month, months_paid, peak_mrr_usd, lifecycle_state, churns, reactivations
    from {{ ref('mart_movements__account_lifetimes') }}

),

receivables as (

    select account_id, past_due_usd, oldest_days_past_due, is_on_credit_hold, hold_reason, average_days_to_pay_3m,
        last_paid_at_utc
    from {{ ref('mart_receivables__customer_balances') }}

),

payments as (

    select
        behaviour.account_id,
        sum(behaviour.invoices_paid) as invoices_paid_6m,
        sum(behaviour.paid_late) as paid_late_6m
    from {{ ref('mart_receivables__payment_behaviour') }} as behaviour
    cross join latest
    where behaviour.month > cast(latest.month - interval 6 month as date)
    group by behaviour.account_id

)

select
    accounts.account_id,
    cast(coalesce(now_.closing_mrr_usd, 0) as decimal(18, 2)) as current_mrr_usd,
    cast(coalesce(before.closing_mrr_usd, 0) as decimal(18, 2)) as mrr_3m_ago_usd,
    cast(coalesce(now_.closing_mrr_usd, 0) - coalesce(before.closing_mrr_usd, 0) as decimal(18, 2)) as mrr_change_3m_usd,
    lifetimes.first_mrr_month,
    cast(coalesce(lifetimes.months_paid, 0) as bigint) as months_paid,
    cast(coalesce(lifetimes.peak_mrr_usd, 0) as decimal(18, 2)) as peak_mrr_usd,
    coalesce(lifetimes.lifecycle_state, 'never_paid') as lifecycle_state,
    cast(coalesce(lifetimes.churns, 0) as bigint) as churns,
    cast(coalesce(receivables.past_due_usd, 0) as decimal(18, 2)) as past_due_usd,
    cast(greatest(coalesce(receivables.oldest_days_past_due, 0), 0) as integer) as oldest_days_past_due,
    coalesce(receivables.is_on_credit_hold, false) as is_on_credit_hold,
    receivables.hold_reason,
    receivables.average_days_to_pay_3m,
    receivables.last_paid_at_utc,
    cast(coalesce(payments.invoices_paid_6m, 0) as bigint) as invoices_paid_6m,
    cast(round(payments.paid_late_6m / nullif(payments.invoices_paid_6m, 0), 4) as double) as late_payment_share_6m
from accounts
cross join latest
left join balances as now_ on now_.account_id = accounts.account_id and now_.month = latest.month
left join balances as before
    on before.account_id = accounts.account_id and before.month = cast(latest.month - interval 3 month as date)
left join lifetimes on lifetimes.account_id = accounts.account_id
left join receivables on receivables.account_id = accounts.account_id
left join payments on payments.account_id = accounts.account_id
