# Runbook: slot hygiene

A logical replication slot keeps the source's WAL from its restart position onwards, for the whole
cluster, whether anyone reads it or not. It also keeps the system catalogs from being vacuumed
past its `catalog_xmin`. Every slot is therefore a promise of disk on a database we do not own
(ADR 0007), and the storefront DBAs measure us by how well we keep those promises.

This runbook gives the rules for the slots the data team creates, and for how we look at the
slots other people create. It is not a procedure. The commands are in `rehearsal.md`, `lag.md` and
`on-call.md`, and the reasons are in ADR 0003, 0011 and 0020.

## Whose slot is it

`cdcctl source health --section slots` lists every slot in the cluster with a role:

| Role | Which slots | Who may change it |
|---|---|---|
| `bridge` | the slot named by `CDC_SLOT` (`deploy/bridge.env`) | the bridge, by confirming positions after each commit (ADR 0003) |
| `rehearsal` | `rh_<name>`, created by `cdcctl rehearse new` | `cdcctl rehearse drop` and `rehearse gc` (ADR 0011) |
| `other` | everything else | its owner, never us |

Rules:

- **We create slots only through cdcctl.** The bridge's own slot was created when the bridge was
  set up. Rehearsal slots are created by `rehearse new`. No one creates a slot by hand "to try
  something", from `psql`, a notebook or a test against a shared cluster.
- **Tests use temporary slots.** A temporary slot belongs to one session and is dropped when the
  session ends, even if the test crashes (`S211` reports them, as a note). The integration tests
  create a scratch database and temporary slots only (`SourceHealthIntegrationTest`,
  `ChunkedSnapshotIntegrationTest`). A test that needs a permanent slot needs a design review first.
- **A slot of role `other` is its owner's.** We do not consume from it, drop it, or change it,
  whatever it retains. If it retains enough to worry about (`S206`), tell its owner through the
  storefront DBAs' channel, with the `source health` line. The DBAs know who owns every slot in
  their cluster. We do not keep a list of other teams' slots in this repository.
- **Names say who.** A rehearsal slot is `rh_` plus the rehearsal's name, and the rehearsal's name
  says what it rehearses (`rh_refund_channel`, not `rh_test2`). The owner of a stale one can then
  be found from the name.

## Retention

- **Watch retention, not just lag.** Lag (`cdcctl lag`) is how far a slot's confirmed position is
  behind the current WAL. Retention is how much WAL the slot keeps, from its restart position,
  which can be well behind the confirmed position while a long transaction is open. The disk
  alarm follows retention. `source health` and `cdcctl metrics` (`cdc_slot_retained_bytes`) show
  both, computed the same way (ADR 0019).
- **`S104`: retention is unlimited.** With `max_slot_wal_keep_size = -1`, a forgotten slot can fill
  the source's disk (2026-04 postmortem). That setting is the DBAs' to choose. While it stays, our
  rules on rehearsals are what protects the disk.
- **`S205` unreserved, `S204` lost.** With a limit set, a slot that falls too far behind is first
  `unreserved` (it is lost at the next checkpoint unless its consumer catches up) and then `lost`
  (the WAL it needed is gone, and it can never be read again). An unreserved *bridge* slot is an
  incident: page the data platform lead before the next checkpoint, and do not stop the bridge.
  An unreserved rehearsal slot is dropped (`rehearse drop`). An unreserved `other` slot is its
  owner's, and the DBAs are told at once.
- **`S209`: catalog vacuum.** A slot far behind holds back vacuum of the system catalogs. That is
  slower to hurt than disk, but it ends in transaction ID wraparound. The fix is the same: the
  slot's consumer catches up, or its owner drops it.
- **`S501`: long transactions.** No slot can move past the start of the oldest transaction that
  was open when decoding began. A long transaction at the source shows up as retention on every
  slot at once, ours included (2024-09 postmortem). It is the DBAs' to end. The bridge waits.

## Rehearsals

- At most three live rehearsals (`S207`). Each rehearsal's slot retains WAL for the whole cluster
  from the moment it is created.
- Drop a rehearsal the day its release ships, or the day you stop working on it, whichever comes
  first. `cdcctl rehearse list` shows which are live and whether each still has its warehouse
  copy. A rehearsal still live after a week needs a reason in the team channel.
- `cdcctl rehearse gc` drops clones whose warehouse copy is gone. It is safe to run at any time,
  and on call runs it before looking further at a disk alarm.
- Never drop a rehearsal clone with `DROP DATABASE`. The clone's slot lives in the cluster, not
  the clone, and `rehearse drop` drops both.

## Checking the cluster from a rehearsal

A rehearsal clone is a database in the same cluster as the shop. `cdcctl --rehearsal x source
health` therefore lists every slot of the cluster, production's included. That is expected. The
rules above still apply: a slot listed from a rehearsal is not a rehearsal slot unless its role
says `rehearsal`.

## When the disk alarm fires

The order matters, because the cheap checks catch most cases:

1. `cdcctl rehearse list`, then `cdcctl rehearse gc`.
2. `cdcctl source health --section slots`: which slot retains the most, and its role.
3. If it is the bridge's: is the bridge running (`cdcctl status`)? A stopped bridge retains from
   its last confirmed position, and starting it releases WAL as it catches up. A running bridge
   that retains: look for a long transaction (`S501`) or a slow batch in `.cdc/bridge.log`.
4. If it is `other`: tell the DBAs, with the line. Do nothing to the slot.

What we never do under a disk alarm: drop or move a slot we do not own, change the source's
settings, or stop the bridge to "free" WAL (a stopped bridge frees nothing).
