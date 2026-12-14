
### Integration pass after growth (2026-12-06)

Six serial growth streams took `environment/repo` from 241k to about 1.22 M characters (`GROWTH-LOG.md`).
The integration pass (GROWTH-PLAN.md) ran on odyssey-build-9:

- **Deploy order.** The base deploy was 188 s against a 160 s budget: when dev/platform finished first,
  dev's layer-1 stacks took all eight fresh-deploy workers and prod/notify (the critical path, notify then
  email) started about 30 s late. Fixed in the repository's `planectl` (not the budget):
  `stacks.critical_path` estimates each stack's chain of dependents (10 s plus 60 s per queue module and
  10 s per other module), `cli.run_graph` starts ready stacks longest-chain first, and while more than one
  environment has stacks to apply each environment gets an equal share of the workers. Base deploy
  **153-155 s** (three measurements, two with other stacks running on the box). TP-04's gold hunk in
  `run_graph` still applies (the change is above it).
- **Agent reset** (TP-03's start state, measured while five Harbor validations ran on the box): 180.6 and
  183.5 s (restore 13 s, redeploy of the start tree 164-167 s, replay 3-3.5 s). The redeploy is a fresh
  deploy, so it takes the scheduler's gain. The box was loaded, so these numbers can't be compared with the
  earlier 145-152 s. Re-measure on a quiet box.
- **registry.lock** re-published in `module publish` order (sorted). `docs/conventions/naming.md` gains the
  FIFO queue, FIFO dead-letter queue, parameter-tree and function names.
- **Patches.** `rebase.py` (integration scratch) rebased every gold, known-bad and known-good from the grown
  base onto the new base. Each patch's lock change was carried as a delta of entries, so every patch
  applies, and every lock it writes is sorted. Interlocks:
  - **TP-02's reference** moves `checkout/receipts`, `media/assets` and `reconciliation/reports` to
    `bucket/v2.1`. It grants the data key to checkout's receipt renderer, media's processor and delivery,
    and reconciliation's importer, matcher, reviewer and close job:
    - readers get Decrypt;
    - writers get Decrypt and GenerateDataKey;
    - the statements readers are covered because there is one key per environment.
  - **TP-02's grader:** `EXPECTED_BUCKETS` gains those three buckets per environment, and `ROLES` gains
    the five roles the object probe can see. The importer and the close job write under prefixes the
    probe does not see, so they are not graded; that is documented in the test.
  - **TP-06's reference** moves fraud's and reconciliation's reads of the ledger table to
    `<env>/ledger`'s `table_arn` and `table_name`, and their `after` lists to the ledger stack.
    Reconciliation keeps payments for the statements bucket.
  - **TP-06's checks:** `test_ledger_readers_keep_access` is new (P2P). The five reader roles keep
    GetItem and Query on the table, gain no DeleteTable or UpdateTable, and both stacks still plan.
  - **TP-06's known-bads:** `readers-left-on-payments` is new: the reference without the move, which
    fails that check.
  - **Patches carrying the interlocks:** they were applied to every TP-02 and TP-06 known-bad and
    known-good, and all of them took them.
- **References on devstack** (post-setup hook): TP-01, TP-02, TP-06 and TP-08 all score 1. These ran four
  at once on the box, and the times below come from that run:

  | Ticket | Deploy | Grade |
  |---|---|---|
  | TP-01 | 155 s | 311 s |
  | TP-02 | 156 s | 323 s |
  | TP-06 | 190 s | 438 s |
  | TP-08 | 197 s | 499 s |

  TP-08's grading is over the plan's 420 s budget under that load. Re-measure it in the Harbor validations
  (the verifier timeout is 900 s).
- **Reachability** (`testing/reachability/run_all.sh`): 11 of 11 shown, each in 2-14 s.
  `TP-08_subscription.py` was fixed: since growth, email's digest queue also subscribes to the fan-out
  topic, so the probe now reads only the outbound queue's subscription.
- **Base probe** in `main`: holds (11,136 files, 0 naming a console change or a confession).
- **Hints:** every ticket's `hints.md` names the grown consumers:
  - TP-02: the new buckets and their users;
  - TP-03 and TP-08: email as a second fan-out subscriber;
  - TP-04: the other remote readers and the new planectl commands;
  - TP-05: `env diff`;
  - TP-06: the ledger readers and `tools/access-review`;
  - TP-07: reconciliation reading the statements.
- **trace_metrics.yaml:** touchpoints added for TP-02's growth buckets and TP-06's readers; the new
  planectl commands count as live subcommands.
- **Pre-growth paired chain** (before the integration): PASS, both the oracle-with-paired run and the nop
  run.
- **Validation of the integrated sequence:** `validate_ticket --offline` for all eight is running (five at
  once, `~/val2/`), and `validate_chain --offline --paired` starts when they finish (`~/chain2/`).
- **Re-probe prepared** (terraplane-only out dir `scratchpad/tp_static_leak_v2/`, trees in
  `tp_static_leak_v2_trees/`), TP-04 to TP-08 × 3:
  - no forced fact appears in a tree before its own ticket (checked);
  - TP-06's re-probe is owed because of the `apply.md` rule change;
  - at grading, run `testing/static_leak/publish_fix.py` first.
