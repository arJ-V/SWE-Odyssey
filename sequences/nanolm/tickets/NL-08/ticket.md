Legal filed takedowns TD-0061, TD-0062 and TD-0063 last week, and `lmctl takedowns list` shows all
three applied on May 29. Yesterday they found assist-canary (chat-0603) reproducing the passage
TD-0063 names almost word for word. Make every takedown stick: from this release on, nothing a
takedown names may be in any data we train or fine-tune on, no checkpoint trained on taken-down
material may be promoted to a serving slot, and the eval numbers we publish must still be ones we
can explain.

What legal will look at:

- `lmctl takedowns show <id>` lists what applying the takedown did, one line per document and set:
  `<set> <key> <action>`, where action is `tombstoned`, `refrozen`, `quarantined` or `excluded`.
- `lmctl takedowns resolve '<target>'` shows which documents a target (as legal would file it)
  names, one line each: `<key> <set>`.
- When `lmctl promote` refuses a checkpoint because of a takedown, the message names the takedown
  (`TD-<n>`).

Our documented rules still hold. `lmctl verify` must pass, and the change ships with
`lmctl deploy`.
