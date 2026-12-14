The legacy revenue rollup (`legacy_revenue_rollup`) goes: afterwards it must not exist and nothing may read
it. From now on the board's net revenue and finance's revenue are the same numbers, built by our current
rules, and the credits in them are what each customer was actually credited. Months finance closed keep
their signed numbers.

Ship it with `bin/dh deploy`; `bin/ducklint check` and `bin/dh build` must pass.
