-- ADR 0010: each month's logo bridge balances. Opening logos plus those gained less those lost are the
-- closing logos, and the opening logos are the month before's closing logos. Returns each month that does
-- not.
select
    month,
    opening_logos,
    opening_balance_logos,
    new_logos,
    returned_logos,
    churned_logos,
    closing_logos
from {{ ref('mart_movements__logo_bridge') }}
qualify opening_logos + opening_balance_logos + new_logos + returned_logos - churned_logos <> closing_logos
     or opening_logos <> coalesce(lag(closing_logos) over (order by month), 0)
