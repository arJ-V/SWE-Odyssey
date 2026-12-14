-- Logo movements per account and month (ADR 0010): an account that became a paying customer (new, or
-- returned after a gap) or stopped being one (lost). A lost logo carries why, from the account history at
-- the month's end: the CRM closed the account, or it stayed in the CRM and its billing stopped.
with months as (

    select month, is_first_month from {{ ref('int_movements__months') }}

),

logos as (

    select
        month,
        account_id,
        status,
        is_customer,
        coalesce(lag(is_customer) over by_account, false) as was_customer,
        coalesce(
            bool_or(is_customer) over (
                partition by account_id order by month rows between unbounded preceding and 1 preceding
            ),
            false
        ) as was_ever_customer
    from {{ ref('mart_movements__logo_months') }}
    window by_account as (partition by account_id order by month)

),

moved as (

    select
        logos.month,
        logos.account_id,
        case
            when months.is_first_month and logos.is_customer then 'opening_balance'
            when months.is_first_month then null
            when logos.is_customer and not logos.was_customer and logos.was_ever_customer then 'returned'
            when logos.is_customer and not logos.was_customer then 'new'
            when logos.was_customer and not logos.is_customer then 'lost'
        end as logo_movement,
        case
            when logos.was_customer and not logos.is_customer then
                case logos.status
                    when 'deleted' then 'account_closed'
                    else 'billing_stopped'
                end
        end as lost_reason
    from logos
    join months on months.month = logos.month

)

select
    cast(month as date) as month,
    account_id,
    logo_movement,
    lost_reason
from moved
where logo_movement is not null
