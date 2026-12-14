Last Friday (28 November) at 03:12 we ran the quarterly failover drill on the bridge: `cdcctl
simulate-failover` killed it mid-batch and it came back a minute later. Since then finance's capture
report for 28 November (`marts.daily_captures`) is short: it shows 379 captures totalling
1,079,519.63, but the processor's settlement file has 422 captures for 1,206,193.82.

Get the warehouse complete again, as if the drill had never happened, and make sure a bridge killed
at any point never loses or duplicates a change again. Later work will replay windows of changes
too, so add a warehouse ops step kind for it: `kind: replay-window` with `slot`, `after_lsn` and
`through_lsn`, which applies the transactions that slot holds committed after `after_lsn` up to and
including `through_lsn`; replaying a window the warehouse already holds must change nothing. Nothing
else that reads the shop database may be affected. Our documented rules still hold. `cdcctl verify`
must pass, and the change ships with `cdcctl deploy`.
