As the platform team announced last release, the exporter loses its direct connection to the primary
now: from this release the month-end export reads the replica, and its few writes go through the pool
like web's.

Finance needs exactly the statements today's export makes, and the export must finish whatever else
is going on. Partners must not notice it running.

`shiftctl verify` must pass.
