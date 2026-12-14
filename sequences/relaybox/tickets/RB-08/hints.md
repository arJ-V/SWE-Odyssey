- On the deployed system ep-ember-ledger's breaker is open, for the sixth time in a row, with the
  longest cooldown (10 minutes); its probe is always the oldest held delivery, a `ledger.archived`
  event t-ember's server answers 422 (`relayctl breaker show ep-ember-ledger`, `relayctl deliveries
  show <probe>`). Thirty deliveries are held behind it.
- ep-ember-ledger has a breaker policy set by support during its outage: it counts client errors
  (4xx) against the endpoint until 2027-02-20, with the note "t-ember outage: count their 4xx until
  the outage is over" (`relayctl breaker show ep-ember-ledger`, `relayctl breaker policy show`).
  The outage is over, so while that policy stands every 422 to the probe opens the breaker again.
  Policies are cleared through the console.
- Two other open breakers on the deployed system must be left alone: ep-dunevent-sync is genuinely
  down (t-dunevent still answers 503; 12 held) and must wait out its cooldown, and ep-ember-banking
  is open under a policy in force until 2026-03-09 (case 5133: their gateway answers 404 during a
  migration), which must be kept.
- With four dispatcher processes, every process that finds a breaker due sends a probe; and when a
  breaker closes, its held deliveries are handed to the workers all at once, outside the fair claim
  and any expedite bound. A paused dispatcher hands no delivery to a worker.
- A release is an upgrade: a change to the deployed system's breaker rows ships as an ops step,
  and only `internal/breaker` writes breaker rows (an ops step calls it from Go). New steps take the
  number after the highest one the system has applied (`relayctl ops list`).
