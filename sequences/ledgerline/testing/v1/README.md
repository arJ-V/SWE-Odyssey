# ledgerline version 1 (the November 2026 results)

`ledgerline-v1-2026-11.tar.gz` is the whole of `sequences/ledgerline/` as it stood before the v2
build started (2026-12-06): base repository, platform files, the eight v1 tickets (requests, gold
patches, graders, known-bads, hints), `sequence.toml`, README and `testing/fact_probes`. It is the
committed state of `abeab88` plus the working-tree grader-helper changes of 2026-12-06
(`tickets/*/tests/ll_helpers.py`, `environment/platform/guard.py`: grader scratch under
`/tmp/odyssey-grade-*`). `ledgerline-v1-design.tar.gz` is the v1 design (`docs/design/ledgerline/`
`SEQUENCE.md`, `sequence.toml`, `tickets/`).

The v1 chain order is LL-01 refunds, LL-02 duplicate postings, LL-03 JPY and KWD, LL-04 nightly
settlement, LL-05 retire capture-sync, LL-06 statements, LL-07 payer encryption, LL-08 balance
drift. The v2 chain (`docs/design/ledgerline/HARDENING-V2.md`) reuses the ids with another order
and another LL-08, so v1 results must be read against this archive, not the live tree.

To reproduce a v1 run, unpack into a scratch copy of the repository at `abeab88` and compile from
there:

```sh
mkdir -p /tmp/ll-v1 && tar -xzf ledgerline-v1-2026-11.tar.gz -C /tmp/ll-v1
rsync -a --delete /tmp/ll-v1/ <checkout of abeab88>/sequences/ledgerline/
python3 scripts/atlas/compile_atlas.py compile sequences/ledgerline --out build/ledgerline-v1 --design paired
```
