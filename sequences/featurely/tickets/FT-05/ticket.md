Risk wants order and refund activity fresh within a minute of a batch landing, not at the next nightly
run. Add two streaming features for customers, served like our other features:

- `customer_orders_7d` version 1: standing orders placed during the current UTC day so far and the six
  days before it (an order counts on the day it was placed), in a new view `customer_activity`;
- `customer_refund_rate_7d` version 1: refunds issued over those same days divided by those orders,
  missing when there are none, in the `customer_refunds` view.

Risk's `refund_abuse` rule should use the new refund rate: review at 0.5 or more. Risk will start
using the rate as soon as the release is deployed.
`bin/featctl validate` must pass.
