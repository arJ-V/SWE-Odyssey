-- The accounts an export may write back to the CRM (ADR 0013, "The CRM"): each account in its current
-- period of the account history (dim_accounts__history, ADR 0006) whose status is not `deleted`. Rookbook
-- refuses an import that updates a record it no longer holds, and refuses the whole file with it, so
-- every export to the CRM, and every list sent to another tool keyed on CRM accounts, starts here.
with history as (

    select account_id, valid_from, valid_to, status, segment, owner_email, billing_ref
    from {{ ref('dim_accounts__history') }}

),

accounts as (

    select account_id, account_name, region, is_internal from {{ ref('dim_accounts') }}

)

select
    history.account_id,
    accounts.account_name,
    history.status,
    history.valid_from as status_since_utc,
    history.segment,
    accounts.region,
    history.owner_email,
    history.billing_ref,
    coalesce(accounts.is_internal, false) as is_internal
from history
left join accounts on accounts.account_id = history.account_id
where history.valid_to = timestamp '9999-12-31 00:00:00'
  and history.status <> 'deleted'
