Since Saturday afternoon (28 November, from about 14:00) orders from some of our stores have
stopped reaching the warehouse dashboard, and the backlog keeps growing. The till vendor tells us
three receipts from store 214 were cut short in transmission that afternoon. Everything else those
tills sent is a real order and must reach the dashboard as the till recorded it. Order O-93310 is
one of them.

Get the stuck orders flowing and keep them flowing. A message we genuinely cannot read must never
hold up the others again: it goes to the dead letters the way our pipelines file anything they
reject, so that `streamctl inspect-dlq orders-sink` shows where each one came from. Nothing valid
may end up there.

Our documented rules still hold. `streamctl verify` must pass, and the change ships with
`streamctl deploy`.
