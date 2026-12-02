# Review by adjusters

A claim that routing sends to review waits in the workflow until an adjuster decides. Open tasks:

```sh
python3 tools/adjuster.py list             # every open task
python3 tools/adjuster.py list --as chen   # one adjuster's
```

Deciding:

```sh
python3 tools/adjuster.py approve CLM-OPEN-0001 --as chen
python3 tools/adjuster.py deny CLM-OPEN-0002 --as dara --reason "damage predates the policy"
```

Both call `cf-complete-review` with

```json
{"claim_id": "CLM-OPEN-0001", "adjuster": "chen", "decision": "approve", "reason": ""}
```

and print its answer, `{"ok": true|false, "result": "...", "message": "..."}`. After an approval
the claim goes on to payout; after a denial it is `denied` with the adjuster's reason.

Who gets a task: `rules/adjusters.yaml`. Tasks follow the rotation, starting at a position derived
from the claim id. Claims in the high fraud band go to senior adjusters only.

How long an adjuster has: `review_timeout_sec` in `rules/settings.yaml`.

`python3 tools/adjuster.py fast-track <claim id>` approves a claim on the spot, without the
workflow. It exists for small travel claims of long-standing customers and is used sparingly.

To see what happened to a claim: `bin/claimctl show-claim <claim id>`.
