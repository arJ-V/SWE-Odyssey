# Postmortem: sy-api answered 500 for every order (2026-04-16)

**Impact.** Customer service could not look up orders for 25 minutes.

**What happened.** A release added a column to the order resource's query before the migration
that adds the column ran, because the API was restarted by hand before `streamctl deploy` had
finished.

**What we changed.** The release runbook restarts services only after deploy finished; the deploy
prints the components it ran, in order.
