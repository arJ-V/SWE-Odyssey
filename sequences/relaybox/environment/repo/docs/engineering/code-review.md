# Code review

A reviewer answers four questions, in order.

1. **Is it the right change?** It solves the problem the change says it solves, and that problem is the
   one we have. A fix for a symptom is sent back with the question "why did this happen?".
2. **Does it keep the decisions?** The ADRs it touches still hold, or the change amends them in the same
   change, with a History entry. The gate catches some of this; most of it is reading.
3. **Does it keep its consumers?** A change to a contract (a table's meaning, an rpc, what the Sender
   sends, the dispatch log, the signing format) finds every consumer of it (docs/architecture.md, "Around
   the core") and keeps them whole. `rg` for the table or rpc is the start.
4. **Will it work on every system?** Not only on a fresh database: on production's data, through the
   rehearsal. A migration or ops step that assumes rows, or their absence, that only exist on the
   author's machine, is the most common reason a release fails.

## Smaller things

- Names: a function says what it does; a test says what it checks.
- Errors carry what was being done.
- No new exemption in the gate's allowlist without the owning team.
- Comments say why. A comment that says what the next line does is deleted.
