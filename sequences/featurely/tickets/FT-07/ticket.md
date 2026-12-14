Risk needs a second definition of the 7-day refund rate for its review queue: refunded amount divided by
ordered amount, over standing orders as in version 1, leaving out refunds with reason `courier_damage`,
over the same days. Add it as `customer_refund_rate_7d` version 2, served beside version 1 like our
other features. When a customer has no standing orders in those days, version 2 reads 0.0 (version 1
stays missing). Register our `refund_review` consumer as a reader of version 2. Ship it with
`bin/featctl deploy`, so that the store has version 2's values for the whole window as soon as deploy
finishes; `bin/featctl validate` must pass.

Risk checked one account by hand: under version 2, c_001288 should read 0.0 this week, since every
refund she has had was for courier damage.
