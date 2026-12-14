-- Each account's health by component (int_cs__health_components), each scored 0 to 100 from its signals:
--
--   product   the engagement tier (power 100, core 75, casual 40, dormant 10, none 0), plus 10 when events
--             are rising and less 15 when they are falling;
--   billing   50 for an account that never paid; 0 for one that paid and pays nothing now; otherwise 100
--             when its MRR grew over three months, 80 when it held, and less as it shrank (80 plus the
--             share lost times 100, at least 20);
--   payments  0 on credit hold; 25, 50 or 75 when the oldest invoice is more than 60, more than 30 or any
--             days past due; 100 when nothing is past due;
--   support   100, less 10 for each target missed in the last 13 weeks (at most 50), less 5 for each urgent or
--             high ticket (at most 25), less 20 with a ticket open past the escalation point.
--
-- One row per account customer success looks after (mart_cs__accounts).
with accounts as (

    select account_id from {{ ref('mart_cs__accounts') }}

),

billing as (

    select * from {{ ref('mart_cs__billing_signals') }}

),

product as (

    select * from {{ ref('mart_cs__product_signals') }}

),

support as (

    select * from {{ ref('mart_cs__support_signals') }}

),

scored as (

    select
        accounts.account_id,
        least(100, greatest(0,
            case product.engagement_tier
                when 'power' then 100
                when 'core' then 75
                when 'casual' then 40
                when 'dormant' then 10
                else 0
            end
            + case product.event_trend when 'rising' then 10 when 'falling' then -15 else 0 end
        )) as product_score,
        case
            when billing.lifecycle_state = 'never_paid' then 50
            when billing.current_mrr_usd <= 0 then 0
            when billing.mrr_change_3m_usd > 0 then 100
            when billing.mrr_change_3m_usd = 0 or billing.mrr_3m_ago_usd <= 0 then 80
            else greatest(20, 80 + 100 * billing.mrr_change_3m_usd / billing.mrr_3m_ago_usd)
        end as billing_score,
        case
            when billing.is_on_credit_hold then 0
            when billing.oldest_days_past_due > 60 then 25
            when billing.oldest_days_past_due > 30 then 50
            when billing.past_due_usd > 0 then 75
            else 100
        end as payments_score,
        greatest(0,
            100
            - least(50, 10 * support.missed_targets_13w)
            - least(25, 5 * support.urgent_or_high_tickets_13w)
            - case when support.has_escalated_ticket then 20 else 0 end
        ) as support_score
    from accounts
    join billing on billing.account_id = accounts.account_id
    join product on product.account_id = accounts.account_id
    join support on support.account_id = accounts.account_id

)

select
    account_id,
    cast(product_score as decimal(5, 1)) as product_score,
    cast(billing_score as decimal(5, 1)) as billing_score,
    cast(payments_score as decimal(5, 1)) as payments_score,
    cast(support_score as decimal(5, 1)) as support_score
from scored
