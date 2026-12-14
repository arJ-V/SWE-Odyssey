# ADR 0009: History

Status: accepted (2024-01), amended 2024-08

## Decision

`hist.<table>_changes` holds one row per change the warehouse receives, appended by the history
writer in the same warehouse transaction as the change's merge into `raw`:

- `_cdc_lsn`: the commit position of the change's transaction; `_cdc_seq`: the change's position
  within it; `_cdc_op`; `_cdc_commit_ts`; `_cdc_synced_at`;
- the new tuple's columns, decided as in `raw` (ADR 0004, 0005); for a delete, the key;
- `_old_key`: the identity columns of the old tuple the source sent, as JSON (NULL when the source
  sent none).

Rows read by bootstrap and resync are recorded too, with `_cdc_op = 'r'`.

Marts that need transitions (what a row was, and when it changed) read `hist`; `raw` only has
the latest state.
