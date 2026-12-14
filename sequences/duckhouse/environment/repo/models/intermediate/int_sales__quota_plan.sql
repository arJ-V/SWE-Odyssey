-- Sales' quota plan per segment, set each year by sales operations (amounts in USD of MRR per quarter):
--   expansion_rate        the share of an owner's book MRR at the quarter's start they are expected to add
--                         in the quarter through expansion, net of contraction and churn;
--   new_business_usd      the MRR an owner is expected to win from new and returning customers in a quarter.
-- An owner's quarterly quota is the expansion rate of each account's segment times the account's MRR at the
-- quarter's start, summed over the accounts they hold then, plus the new-business target of the largest
-- segment they hold (mart_sales__quota_attainment).
with plan (segment, segment_order, expansion_rate, new_business_usd) as (

    values
        ('Enterprise', 1, 0.060, 3000.00),
        ('Mid-Market', 2, 0.045, 1500.00),
        ('SMB', 3, 0.030, 600.00)

)

select
    segment,
    cast(segment_order as integer) as segment_order,
    cast(expansion_rate as decimal(6, 4)) as expansion_rate,
    cast(new_business_usd as decimal(18, 2)) as new_business_usd
from plan
