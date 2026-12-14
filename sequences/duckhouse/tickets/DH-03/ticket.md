Sales operations and finance need the account history (`dim_accounts__history`) to say, at any moment,
whether an account was one of ours, and to tell merges from deletions. Add `is_internal`, true while the CRM
marked the account as ours, and `merged_into`, the account it went into: an account merged into another has
status `merged` from the merge on and never shows as `deleted`. Both are tracked like the history's other
attributes, and everything that reads the history keeps working. Our documented rules still hold.

Ship it with `bin/dh deploy`; `bin/ducklint check` and `bin/dh build` must pass.
