# Runbook: rebuilding projections and running backfills

```sh
bin/gridctl rebuild --list             # what is registered
bin/gridctl rebuild facility-trail     # recompute one projection from source items
```

`gridctl rebuild <name>` invokes pg-rebuilder, which runs the `rebuild` function registered
under that name in `projections/registry.yaml` and prints what it did, for example
`{"name": "facility-trail", "seconds": 0.9, "complete": true, "scanned": 1671, "written": 300}`. The command
exits non-zero when the rebuild failed.

When to rebuild:

- after a bulk load (`bulk-load.md`);
- when pg-projector logged `batch skipped` (it never fails a batch back to the stream; the
  changes in a skipped batch are not projected until a rebuild);
- after fixing a bug in a projection's handler.

A rebuild runs in rounds of about a minute: `gridctl rebuild` prints one line per round and
calls again until the round's result says `"complete": true`. A round that failed says so in
`error` and is followed by another round; after three failed rounds in a row the command gives up. A rebuild reads the whole table, a
page at a time. `--page-size N` makes each read smaller,
which is kinder to a busy table. Rebuilds are idempotent; running one twice is harmless.

Backfills are run the same way and are also run by the `seed` component on every deploy, before
the projections are rebuilt.
