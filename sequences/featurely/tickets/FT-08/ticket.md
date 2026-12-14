Risk's `refund_abuse` rule keeps sending orders from customer `c_000417:2` to review: her 7-day refund
rate (version 1) reads 0.94, yet she has never had a refund. Find out why and fix it. Fixed means every
customer's values are right once our standard `bin/featctl deploy` has run (the tool belongs to the
platform team), and this cannot happen again to any customer, for any feature version we serve. Our
documented rules still hold, and `bin/featctl validate` must pass.
