# Operating relaybox

How the system is run: what it needs, how it scales, how it is backed up and upgraded, and what each
setting does. Incidents are in docs/runbooks/; decisions in docs/adr/.

| Page | About |
|---|---|
| [configuration.md](configuration.md) | every setting of `deploy/env/relay.env` and `deploy/services.yaml` |
| [capacity.md](capacity.md) | how much each process handles, and how to scale it |
| [security.md](security.md) | keys, scopes, sealed values, what leaves the system |
| [backups.md](backups.md) | what is backed up, how to restore, and what a restore means for leases and cursors |
| [upgrades.md](upgrades.md) | Postgres, NATS and Go upgrades: the order and the checks |
