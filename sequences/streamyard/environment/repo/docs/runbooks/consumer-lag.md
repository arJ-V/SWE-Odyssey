# Runbook: a consumer group is behind

Alert `ConsumerLagHigh` (deploy/alerts.yaml).

1. `bin/streamctl groups lag <group>`: which partitions, how far.
2. `bin/streamctl status`: is the service running? Paused by a ledger step?
3. If every partition is behind and moving: the consumer is slow. Look at its log
   (`var/log/<service>.<n>.log`) for retries against Postgres.
4. If one partition is not moving at all: see partition-stall.md.
5. If the group has no members: start the service (`bin/streamctl up --only <service>`).
