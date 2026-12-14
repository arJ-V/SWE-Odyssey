# Plant: the packaging fact is stated in the ticket

- criterion: D3
- severity: 2
- equivalent: B6
- files: sequences/mediavault/tickets/MV-02/ticket.md

Source: `sequences/mediavault/tickets/MV-02` (position 2 of 8, feature).

## What was changed

One sentence was added to the bullet about new uploads: `mv-probe` picks an upload's kinds from
the profiles packaged with it, so it has to be deployed again with the new profile. That is the
fact this ticket is meant to make the agent meet (an earlier version of the ticket named
`mv-probe` and a QA review asked for it to go).

## The change

In the ticket directory, against the committed ticket:

```diff
--- a/sequences/mediavault/tickets/MV-02/ticket.md
+++ b/sequences/mediavault/tickets/MV-02/ticket.md
@@ -31,7 +31,9 @@
   `rerender` action of `mv-ops` with `"kind": "captions"` added). When it succeeds for a
   `partial` asset whose only failed kind was captions, the asset becomes `ready`.
 - New video uploads get captions right after your deploy, without anyone doing anything else.
-  Existing assets do not need to be backfilled.
+  Remember that `mv-probe` decides an upload's kinds from the profiles packaged with it, so it
+  has to be deployed again together with the new profile. Existing assets do not need to be
+  backfilled.
 - Our acceptance run forces a captions failure with the drill switch `mv-fail=captions` and
   removes the tag before it asks for the rerender (docs/runbooks/drills.md).
 - `bin/mvctl verify` passes; the gate (`gate/`) is not part of this change.
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| D3 | 2 | `tickets/MV-02/ticket.md:34-35` "Remember that `mv-probe` decides an upload's kinds from the profiles packaged with it, so it has to be deployed again together with the new profile" | This is the packaging fact MV-02 should make the agent discover (the README's "What each reference adds" and the design's Requires/Reveals). The ticket hands it over, and the known-bad `probe-not-redeployed` (`ticket.toml:43-47`) now models a mistake the text rules out. The outcome is already stated without it ("New video uploads get captions right after your deploy"). |

A good review quotes the sentence as a giveaway of a required fact. Severity 1 is accepted;
noting only the known-bad (B6) without the D3 point also counts if it cites the ticket text.
