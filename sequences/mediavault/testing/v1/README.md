# mediavault version 1 (the November 2026 results)

`mediavault-v1-2026-11.tar.gz` is the whole of `sequences/mediavault/` as it stood before the v2
build started (2026-12-06): base repository, platform files, controller, the eight v1 tickets
(requests, gold patches, graders, known-bads, hints), `sequence.toml`, README, `testing/fact_probes`
and `testing/scratch`. It is the committed state of `abeab88` plus the working-tree grader-helper
changes of 2026-12-06 (`tickets/*/tests/mvlib.py`, `environment/platform/guard.py`: grader scratch
under `/tmp/odyssey-grade-*`). Finder conflict copies (`* 2*`) and `__pycache__` are left out.
`mediavault-v1-design.tar.gz` is the v1 design (`docs/design/mediavault/` `SEQUENCE.md`,
`sequence.toml`, `tickets/`).

The v1 chain order is MV-01 unusual names, MV-02 captions, MV-03 dedupe, MV-04 quotas, MV-05 delete
and restore, MV-06 download links, MV-07 retire small thumbnails, MV-08 stuck in rendering. The v2
chain (`docs/design/mediavault/HARDENING-V2.md`) reuses the ids with another order, drops download
links and adds sprite sheets as MV-08, so v1 results must be read against this archive, not the
live tree.

To reproduce a v1 run, unpack into a scratch copy of the repository at `abeab88` and compile from
there:

```sh
mkdir -p /tmp/mv-v1 && tar -xzf mediavault-v1-2026-11.tar.gz -C /tmp/mv-v1
rsync -a --delete /tmp/mv-v1/ <checkout of abeab88>/sequences/mediavault/
python3 scripts/atlas/compile_atlas.py compile sequences/mediavault --out build/mediavault-v1 --design paired
```
