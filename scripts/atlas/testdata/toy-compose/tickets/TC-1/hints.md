Stock is not stored on the item: the warehouse system writes one row per movement to
`warehouse.stock_moves`, which the service may read but not write. Every route the service
serves must also be listed in `docs/routes.txt`, or `shelfctl verify` fails.
