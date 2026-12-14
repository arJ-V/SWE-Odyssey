# relaybox reachability probes: results

The L1 guard of `docs/design/HARDENING.md`: each fact moved into live state or one component away
must be reachable from the ticket's start state with house tools only (`bin/relayctl`, run in
`/app` as the builder, as the agent works), driving the symptom and showing the fact within 5
minutes, on every run. `run.sh` resets the devstack to each ticket's start state
(`devstack.py state`) and runs that ticket's script.

Run 2026-12-05 on `odyssey-build-2`, `--repeat 3` after a first pass: four runs of each, all
reachable.

| Probe | Symptom driven | Fact shown | Time |
|---|---|---|---|
| RB-03 | 60 t-cobalt events (receivers answering after 1 s) paused, then 3 for t-aurora; resume: t-aurora's 30 deliveries still pending 8 s later | `relayctl dispatch status`: `claim mode: batch (set 2026-03-02T09:00:00Z: stopgap during the 2025-11 latency incident)`; `deploy/services.yaml` names no claim mode; `relayctl ops list` shows step 0001 | 13-15 s |
| RB-05 | replicas set to 4; four 503s on `aurora-orders`; dispatching paused; clock +15 s | 10 requests arrive while paused: attempts 2, 3 and 4 of the same deliveries (retries leave outside the claim) | 11 s |
| RB-06 | a paused backlog, a scripted 503, eight 503s on `delta-pos` | `deliveries list --state pending`, `--state scheduled`; `breaker show ep-delta-pos` open; `--state held` | 5 s |
| RB-08 | clock +10 min | `breaker show ep-ember-ledger`: open, consecutive opens 6, reopens 09:10, probe `dlv-seed-held-01`; `deliveries show`: five 422 probes; after the advance the 422 event arrives three times at once and the breaker is open again (7) | 7-8 s |

## Version 2 (2026-12-06, the walled base and RB-03, RB-08 at version 2)

`RB-03.sh` and `RB-08.sh` were rewritten for the v2 facts (the v1 RB-05 and RB-06 probes are not
rerun: those tickets are version 1 on the new base). Two runs each on `odyssey-build-2`, all
reachable. A first RB-03 pass failed only its own static check, which was too broad: it matched the
code and the schema naming both claim modes. It now checks for production tenants and plan scale.

| Probe | Shown with house tools from the start state | Time |
|---|---|---|
| RB-03 | `dispatch status`: `claim mode: batch (... ops step 0007)`, `expedited: t-cobalt until 2026-03-03T09:00:00Z`; `plans list`: `scale weight 4`; `quotas list`: t-delta, t-fjord, t-gale (scale) without a quota row; with fair mode and every quota row made by hand on the system, a replay of 300 t-cobalt events beside three other tenants gives the others 0 of the first 200 dispatches (the unbounded expedite lane) | 8-9 s |
| RB-08 | `breaker show ep-ember-ledger`: open, consecutive opens 6, probe `dlv-ember-held-01`, `policy: override [client_error, ...] until 2026-02-20`; `deliveries show`: 422 probes; `clock advance 10m`: the 422 event is probed again and the breaker opens again (7th) | 7-8 s |

## Version 3 (2026-12-06, redesigned cruxes)

`RB-03.sh` and `RB-08.sh` rewritten for the version 3 facts. Two runs each on `odyssey-build-2`
(`--repeat 2`), all reachable. RB-03's replay section was dropped: weight 60 does not measurably
starve others under the base fair queue, so the probe shows the values, not a symptom.

| Probe | Shown with house tools from the start state | Time |
|---|---|---|
| RB-03 | `dispatch status`: claim mode batch; `plans list`: `scale weight 4`; `quotas list`: t-gale without a row, t-cobalt weight 60 with note "import catch-up (support case 4471): until their import is through", t-aurora 6 "contract MSA-2025-114"; `quotas history t-cobalt`: weight 4 "contract MSA-2025-207" before the raise | 4-5 s |
| RB-08 | `breaker show`: ep-ember-ledger open (6th), policy counting client errors until 2027-02-20 ("until the outage is over"); ep-dunevent-sync open (5th); ep-ember-banking open under a policy until 2026-03-09 (case 5133); `deliveries show`: 422 probes; `clock advance 10m`: probed again, open again | 7-8 s |
