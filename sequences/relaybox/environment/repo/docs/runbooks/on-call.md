# Runbook: the first ten minutes

You were paged. Before changing anything:

1. **Read the alert.** It names a runbook; open it next.
2. **Look at the system, not at the code.** Configuration differs between systems by design (ADR
   0011), and so does what is in the database. What you remember of another system tells you little.

   ```sh
   relayctl top                  # latest dispatches by tenant, in flight per process, breakers, leases, background work
   relayctl status               # what runs, which loops each dispatcher runs, the singleton rows and their holders
   relayctl dispatch status      # paused or not, claim mode, open expedite lanes
   relayctl ops list             # the ops steps this system has applied, and when
   ```

3. **Decide whether customers are affected now.** A growing due backlog, open breakers on many
   tenants' endpoints, or deliveries in flight with no owner are. A failing SIEM export or a pending
   finance export are not, and can wait for working hours.
4. **Write down what you see** in the incident channel, with times (platform time and real time
   both, when they differ: ADR 0007).

## Things that are never the first step

- Changing rows by hand. What is not in the repository is not in the release, and the next deploy
  or reset will not know about it (ADR 0009). On a copy you need to undo, `odyssey-reset` puts it
  back to production; on production, a fix is an ops step.
- Restarting everything. A restart hides what was happening. Capture `relayctl top` first.
- Replaying deliveries before the cause is fixed. A redrive into an endpoint that still fails only
  moves deliveries back to `dead` (docs/runbooks/replay-jobs.md).

## Handing over

Leave the channel a summary: what was wrong, what you changed (with the commands), what is still
open and who owns it. If the cause was in our code or configuration, the postmortem follows within
five working days (docs/postmortems/README.md).
