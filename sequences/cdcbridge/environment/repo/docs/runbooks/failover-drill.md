# Runbook: the quarterly failover drill

Every quarter we prove the bridge survives being killed (ADR 0015).

1. Announce it in #data-platform; finance's capture reconciliation runs at 07:00, so drill after
   the capture run has started and before 06:00.
2. `cdcctl stop`
3. `cdcctl simulate-failover --at after-receive` (the bridge streams, is killed at the fault point,
   and is restarted).
4. `cdcctl status`; `cdcctl verify-parity --table payments`.
5. Record the drill in the drill log.

The DR warehouse is not part of the drill (see `dr-warehouse.md`).
