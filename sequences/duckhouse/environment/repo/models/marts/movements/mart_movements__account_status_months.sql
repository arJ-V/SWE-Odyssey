-- Each CRM account as the account history (dim_accounts__history, ADR 0006) has it at the instant a
-- month's MRR is measured: its status, segment, owner and billing reference then. One row per account and
-- month from the month the account first appears; the history's periods are half-open, so the period in
-- effect at the month's last instant is the one that started before it and had not ended.
with months as (

    select month, measured_at_utc from {{ ref('int_movements__months') }}

),

history as (

    select account_id, valid_from, valid_to, status, segment, owner_email, billing_ref
    from {{ ref('dim_accounts__history') }}

)

select
    months.month,
    history.account_id,
    history.status,
    history.segment,
    history.owner_email,
    history.billing_ref,
    history.valid_from as status_since_utc
from months
join history
    on history.valid_from < months.measured_at_utc
    and months.measured_at_utc <= history.valid_to
qualify row_number() over (partition by months.month, history.account_id order by history.valid_from desc) = 1
