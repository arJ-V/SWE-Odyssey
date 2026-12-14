t-ember's ledger endpoint had a 20-minute outage last week. It has been healthy since, but its
webhooks are still stuck. They say they keep getting the same old event, several copies at once,
and their side rejects it with 422 because it refers to a ledger they deleted. When we forced
things through by hand, their whole backlog went out at once and every other tenant's webhooks
were delayed.

Get t-ember's ledger endpoint delivering again as soon as this release is deployed, and make sure
any endpoint that recovers gets going again on its own, however many dispatchers run, without
holding anyone else up. `Admin.GetBreaker` must reflect the endpoint's state. Our documented rules
still hold.

`relayctl verify` must pass, and the change ships with `relayctl deploy`.
