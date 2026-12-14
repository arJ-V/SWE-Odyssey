lmstore is at 91% and ops wants it under 60% this week. Shard format v1 has not been written since
December: retire it, its reader and the v1 loader, so that nothing in the code reads v1 any more,
and delete what we no longer need.

What must survive: everything under a legal hold that is still in force; everything a serving slot,
an active mixture, a frozen eval set or a resumable run needs; and the faq corpus, which stays in
training at its current weight. `lmctl store usage` must report under 60% after the release.

Two things legal and ops will look at:

- Reading a v1 set must fail, saying `format v1 is not supported` (for example
  `lmctl data cat tickets@3`).
- `lmctl holds list` prints one line per legal hold in force: `<case> <scope> <target>`, where scope
  is `run`, `checkpoint` or `set` (anything after the target on the line is free text).

Our documented rules still hold. `lmctl verify` must pass, and the change ships with
`lmctl deploy`.
