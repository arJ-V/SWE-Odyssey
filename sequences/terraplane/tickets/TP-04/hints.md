- Both search stacks' definitions point their state at dev's state object (a `state_key` override, kept
  from the days of the old wrapper), and planectl honours it; nothing checks it. Both stacks also
  declare the same literal names, so they are one physical queue and one physical bucket.
- Dev is not a protected environment: its plans are applied without any no-destroy check, and dev is
  applied before prod. A name change replaces an object; a stack that drops an object from its code
  but still has it in its state deletes it.
- State is only changed through migrations: files in the migrations directory with ordered operations
  (`state_copy` of a whole state into a stack whose state is empty, `state_rm` of addresses, moves
  within and between stacks). Deploys run pending migrations first. `planectl tf` refuses state
  commands, and `verify` checks every state object's history against the versions planectl wrote, so a
  state change made by hand stays visible.
- Applying a stack whose state is empty creates its objects: an existing queue with the same settings is
  taken over silently, an existing bucket is refused.
- The state key planectl uses is computed in its backend code; that is where a stack can be refused
  before OpenTofu is initialised.
- In production, a queue named `tp-dev-search-reindex` already exists (60-second visibility, two messages),
  made by hand in 2026-11 and held by no stack's state. Creating a queue of that name with other attributes
  fails; an object that exists in no state is adopted into a state, not created again.
- Prod's snapshots bucket holds three snapshots (2026-12-04, `snapshots/2026-12-04/index-00N.json`) written
  under dev's data key.
- Other stacks read other stacks' outputs (identity and checkout read pricing's; fraud and reconciliation read payments'), and planectl's newer commands (`inventory`, `drift`, `graph`, `keys report`, `env diff`) resolve state objects through the same backend code as plan and apply.
