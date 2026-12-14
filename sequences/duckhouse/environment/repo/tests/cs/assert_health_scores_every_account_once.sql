-- Customer health is one row per account customer success looks after, and nothing else: the health page, churn
-- risk and the account view hold exactly the accounts of mart_cs__accounts. Returns each account one of them
-- has and another has not.
with accounts as (

    select account_id, 'accounts' as model from {{ ref('mart_cs__accounts') }}
    union all
    select account_id, 'health_scores' from {{ ref('mart_cs__health_scores') }}
    union all
    select account_id, 'churn_risk' from {{ ref('mart_cs__churn_risk') }}
    union all
    select account_id, 'account_360' from {{ ref('mart_cs__account_360') }}

)

select account_id, string_agg(model, ', ' order by model) as in_models
from accounts
group by account_id
having count(distinct model) <> 4
