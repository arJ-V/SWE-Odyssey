- What retention keeps and how deletion happens: `docs/policies/retention.md`, ADR 0002 (lineage,
  set revisions, conversions), ADR 0009 (release jobs); `lmctl store gc --dry-run` and
  `lmctl store usage`.
- `lmctl runs show <run>` prints a run's status, tags and notes; `lmctl runs list` lists them.
- `lmctl data check <set>` verifies a set's shards against their addresses and its manifest.
- Which sets base-0601 and the recipes read: `lmctl runs show base-0601`, `lmctl mixture show`,
  `recipes/`.
- `lmctl raw ls faq` lists the faq drops in the store.
