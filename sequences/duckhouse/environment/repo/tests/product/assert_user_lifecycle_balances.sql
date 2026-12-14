-- ADR 0012: each week's growth accounting balances. The week's active users are its new, retained and
-- resurrected users, and the week before's active users are this week's retained and churned users. Returns
-- each week that does not.
select
    week_start,
    active_users,
    new_users,
    retained_users,
    resurrected_users,
    churned_users
from {{ ref('mart_product__user_lifecycle') }}
qualify active_users <> new_users + retained_users + resurrected_users
     or coalesce(lag(active_users) over (order by week_start), 0) <> retained_users + churned_users
