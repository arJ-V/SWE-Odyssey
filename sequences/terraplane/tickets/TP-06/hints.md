- The payments stacks of dev, staging and prod each declare the ledger table through the v2 table
  module, which names a table from the stack's context (`tp-<env>-<service>-<purpose>`) and takes no
  name of its own. A published module version is never edited; a changed module is a new version,
  published in the registry lock.
- A resource whose name changes is replaced: deleted and created again, with its data gone. Dev and
  staging are not protected and are applied before prod, so a replacement there is carried out; prod
  refuses it.
- Every service is listed in the catalog with its owner and environments, and its resources carry the
  owner from there.
- State changes other than applies are migrations: ordered operations that can move one address from
  one stack's state to another's, copy a whole state into an empty one, remove addresses, or import.
  Deploys run pending migrations before applying. `planectl tf` refuses state commands, import blocks in
  stacks are refused, and `verify` checks every state object's history against what planectl wrote.
- A stack reads another stack's outputs only through the remote-state module, and lists that stack
  under `after`, which orders the applies.
- Staging runs prod's code: staging's and prod's stack code is byte-identical, and anything that differs
  between them is a setting.
- In production, prod's ledger table runs with deletion protection and point-in-time recovery (finance,
  2026-03), and dev's runs with point-in-time recovery only (a restore drill, 2026-02); staging's has
  neither. The v2.0 table module leaves both alone, so no file states them. A table that moves to another
  service's stack moves to code that manages both (not v2.0), with the values that run in that stack's settings.
- Two other services read the ledger table: fraud (scorer, review tool, chargeback handler) and reconciliation (matcher, reviewer). Their stacks read the table's ARN from payments' outputs through the remote-state module; `tools/access-review --resource tp-<env>-payments-ledger` lists every role that may use it.
