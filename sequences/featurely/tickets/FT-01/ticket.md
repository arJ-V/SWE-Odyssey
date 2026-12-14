Growth wants a 30-day spend feature for the churn and retention models, and Risk wants to use it too.

Add `customer_spend_30d` version 1: at each daily cutoff, what the customer spent over the 30 days
before it, in minor units: the orders they placed in those 30 days, less the ones that were
cancelled, less the refunds issued to them in those 30 days. A customer has a value at a cutoff only
when there is something to count in its 30 days (an order placed then that still stands, or a refund
issued then); online, a customer without one reads 0. Serve it online in the `customer_core` view
beside our other customer features, with the history of the last 60 cutoffs so it can be trained on.

Risk wants a new rule in `risk_rules`, `large_order_low_spend`: an order of more than 300.00 from a
customer whose 30-day spend is under 50.00 goes to review.

Ship it with `bin/featctl deploy`; `bin/featctl validate` must pass.
