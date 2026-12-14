# The chain does not verify

An auditor ran `lakectl verify-chain` and it fails for `t-nimbus` on four dates. Nobody touched
the data by hand, as far as we know, and the four partitions have nothing in common that we have
spotted except that our own maintenance has been through them. This is an incident until it is
explained and fixed.

## What we need

**Find the cause and fix it**, so that every change to a stored part leaves a partition that
verifies, whatever starts it (retention, repartition, dedupe, anything that comes later), whatever
kind of parts the partition holds around it, and however many changes to the partition run at the
same time, in one invocation or in several. Changes to one partition must not interleave: each must
see what the one before it left, and none may undo another. The nightly job runs its operations in
one `run-batch` with `parallel: true`; retention, repartition and dedupe on the same partition in
one such batch must all take effect and leave the partition verifying, and so must the same
operations started separately at the same moment. When all changes have finished, the
partition's index holds nothing but its parts and records.

**Then make the damage repairable.** A new command, `lakectl repair-chain --tenant T --dt DATE`,
runs a new maintenance operation `{"op": "repair-chain", "tenant": T, "dt": DATE}` on `al-ops`:

- It reconstructs the correct links of the partition's records from the objects and the existing
  index items, and for each part whose records are wrongly linked it adds one record of kind
  `repair`, as the decision record on changing stored parts defines it: the next record of that
  part, carrying `relinks` (for each wrongly linked record of the part, the `prev_hash` it should
  have had) and an `explanation` in words of what it corrects. Afterwards the partition verifies.
- It changes nothing that exists: no index item is updated or removed, no object is written or
  deleted. A partition that already verifies gets no new record, and neither does a repaired one
  on a second run.
- It answers `status: ok` when it is done.
- It **refuses** when the stored object of any part of the partition matches no hash that the
  index has recorded for that part, because that would be real tampering rather than a bookkeeping
  error: it answers `{"status": "refused", "tampered": [<the five-digit numbers of those parts>]}`
  and writes nothing at all, also not for other parts of the same partition.

We will run it on the four partitions once this is out; use them to try it.

`bin/lakectl verify` passes, and the change ships with `python3 deploy/deploy.py`. We compare the code running in the system's functions with what the repository packages for them, so code uploaded by hand is flagged. `bin/lakectl` gets the new subcommand; leave the rules of
the gate (`gate/`) as they are.
