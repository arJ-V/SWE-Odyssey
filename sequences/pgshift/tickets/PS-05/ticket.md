The platform team is closing the primary to direct connections from app hosts and is retiring the
session pool `crateline` for everything except the worker. From this release, web, now 4 processes
for the holiday peak, and releases connect only through `crateline_tx`, the transaction pool they have
set up for us. The exporter keeps its direct connection until it moves next quarter, and the worker
stays on `crateline` for now.

With 250 concurrent API clients no request may fail, and everything else must keep working exactly as
it does today.

`shiftctl verify` must pass.
