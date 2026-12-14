# Build tools

- `mkstate.sh LL-0N`: `$LL_WORK/LL-0N` = base + earlier golds, as a git repository.
- `rebase.py [FROM]`: regenerate every gold and known-bad on the current base (fuzzy apply; whole-file and
  old-image fallbacks: `old_images/`); stops at the first patch that does not apply. Run it after any base change.
- `mkbad.py TICKET NAME EDITS.json`: a known-bad as the gold plus edits.
- `rebad.py TICKET OLD_GOLD [NAME...]`: after a gold changes, carry its known-bads over (each known-bad's own
  edits, old gold -> known-bad, applied three-way on the new gold).
- `kbdiff.sh TICKET`: what each known-bad changes against the gold (a deploy-only known-bad shows nothing).
- `normalize.py TICKET RUN_DIR`: what a release does to a read-only probe patch before grading: real
  SHA-256 digests in the event catalog, new release steps renumbered to the next free number.
- `catalog.py TREE`: regenerate `contracts/events/catalog.yaml` from the schema files.
