-- Tallybird customers to CRM accounts (conventions C1): the account whose billing_ref names the
-- customer; UNMAPPED when none does.
with customers as (

    select customer_ref from {{ ref('stg_tallybird__customers') }}

),

accounts as (

    select account_id, billing_ref
    from {{ ref('int_accounts__current') }}
    where billing_ref is not null

)

select
    customers.customer_ref,
    coalesce(accounts.account_id, 'UNMAPPED') as account_id
from customers
left join accounts on accounts.billing_ref = customers.customer_ref
