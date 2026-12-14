# Runbook: the DR warehouse

A second warehouse in the other region follows the same shop through a bridge of its own, with
its own slot, so that a lost primary warehouse can be replaced without re-reading the shop.

- It runs the same release as the primary, one day behind.
- During host maintenance its bridge is paused. Its slot keeps the WAL from where it stopped, so it
  catches up when resumed; nothing is lost while it is paused.
- Its slot belongs to the DR bridge: never consume from it or drop it from the primary.
- Failing over to it: restore the DR warehouse file into the primary's place, point the primary
  bridge at the DR slot's position, and run the primary's migrations and ops.
