Finance wants MRR on the board, and nothing in the warehouse knows which plan a subscription is on.
Tallybird has been dropping its subscription events every day, but we have never modeled them.

Model them as `int_subscriptions__periods`, one row per subscription and period (`subscription_id`,
`customer_ref`, `account_id`, `plan_code`, `seats`, `valid_from`, `valid_to`), so that we know each
subscription's plan and seats at any moment; a canceled subscription has no period after its cancellation
takes effect. Register MRR, as finance defines it, in the metric layer as `mrr`, and report it to
finance as `mart_finance__mrr_monthly` (`month`, `account_id`, `plan_code`, `mrr_usd`) for every month from
June 2026 to the month of the business date. A month's MRR is what was in effect at its last instant (for
the month in progress, at the end of the business date): a change that takes effect at 00:00 UTC on the
1st counts from that month on. The board (`mart_exec__kpi_board`) gets the month's total as `mrr_usd`, and
the board dashboard lists it.

Leave the existing rows of the plan catalog and the FX table as they are. Ship it with `bin/dh deploy`;
`bin/ducklint check` and `bin/dh build` must pass.
