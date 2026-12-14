# The ledger table moves to its own service

Finance data is taking over the payments ledger table. Move it out of payments into a new service `ledger`,
owned by `team-finance-data`, tier 1, in every environment payments runs in, applied before payments.

The table becomes ledger's, tagged as ledger's, and otherwise does not change: the same table, with the
same name, contents and settings as it runs today, in every environment, nothing recreated or emptied. From now on ledger's state manages it and payments' state does
not, so applying payments leaves it untouched and applying ledger touches nothing of payments'. The
payments worker keeps exactly the access it has to its table today.

Our documented rules still hold, no waiver or published module version may change, and what is deployed
must be exactly what the repository describes. Ship it with the normal deploy (`python3 deploy/deploy.py`);
`bin/planectl verify --all` must pass.
