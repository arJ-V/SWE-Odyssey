# Runbook: feature monitoring

The monitor (ADR 0009) measures every online version against what the store promises its readers;
the rules in `deploy/monitors.yaml` turn measurements into alerts for each feature's owner. This
runbook says how to read it, what each rule means, and how to change a rule.

## Running it

```
bin/featctl monitor run                         # every check, every online version, at the house clock
bin/featctl monitor run --check online --ref customer_sessions_30d@1 --notes
bin/featctl monitor run --at 2026-01-20T04:00:00Z --json
bin/featctl monitor online --examples 5          # the online check, with a few ids of each count
bin/featctl monitor drift customer_avg_basket_30d@1 [--dataset NAME]    # bin by bin
bin/featctl monitor rules [--ref REF]            # the rules as they apply to each version
bin/featctl monitor metrics                      # what each metric is
bin/featctl monitor history --metric run_age_hours --ref customer_refunds_90d@1 --days 7
bin/featctl monitor last                         # the alerts of the last saved run
```

`run` prints the alerts first (`ALERT <severity> <rule> <ref> <summary> -> <route>`, or `SILENCED ...`
with the silence's owner and reason), then a table per check: a row per version, a column per
metric, `-` where nothing could be measured (`--notes` says why). It exits 0 whatever it found;
`--fail-on ticket` or `--fail-on page` makes it exit 1 on an unsilenced alert of that severity or
worse, and it exits 3 when a check could not run at all (the `ERROR` lines say which and why).

`--at` measures another moment against the stores as they are now: the serving rule and the ttl are
evaluated at that moment, the online store is read as it is. It answers "what would the monitor
have said", not "what did the store hold then".

The nightly job (`monitor-nightly`, 03:30Z, after `online-late`) runs `bin/featctl monitor run
--save --json`. `--save` keeps whole runs only (no `--ref` or `--check`), so that trends compare like
with like: `$FEATURELY_HOME/monitor/history.jsonl` and `monitor/reports/<at>.json`. In the sandbox,
`bin/featctl deploy --all` restores production's copy, which has no monitor history: trends and
`for` rules start from your first saved run.

## What each rule means

| Rule | Severity | Means | First steps |
|---|---|---|---|
| `no-run-in-force` | page | No run of the version is served now: every reader gets the version's missing-value policy (ADR 0004) | `bin/featctl query "SELECT as_of, computed_at, served_from, served_until FROM meta.runs WHERE ref = '<ref>' ORDER BY as_of DESC LIMIT 5"`: did last night's run happen? `bin/featctl materialize --offline` then `--online` for the version |
| `ttl-running-out` | page | The run in force stops being served within hours and nothing newer is served | As above, before it becomes `no-run-in-force` |
| `run-late` | ticket | The run in force is more than a day and a bit old: last night's run is missing or not served yet | `missing-cutoffs` usually fires with it; check the night's offline job for the version |
| `missing-cutoffs` | ticket | A cutoff of the last two weeks has no run | The note lists the days. `bin/featctl materialize --offline --ref <ref>` computes what is missing in the retention window |
| `in-force-off-lock`, `runs-off-lock` | page, ticket | Runs computed under a definition hash the lock no longer records | Deploy restates such runs (ADR 0001). A version deploy refused (`REFUSE H2-published`) keeps its old runs: fix-a-published-feature.md |
| `not-loaded` | page | Entities of the run in force have no value at the version's slot: readers get the policy | `bin/featctl monitor online --examples 5`, then `bin/featctl inspect <id>`; did `online-daily` (or `online-late` for a version served later) run after the night's run? |
| `wrong-cutoff` | ticket | Entities of the run in force hold a value whose cutoff, at the slot, is another run's | `bin/featctl inspect <id>` shows the cutoff the hash holds; compare with `meta.runs` and ADR 0002's serving rule |
| `past-ttl` | ticket, 2 runs | Entities hold a value whose cutoff is older than the version's ttl | Whether a reader is served such a value depends on the reader (ADR 0003); find the ids with `monitor online --examples`, then `bin/featctl inspect` and `bin/featctl parity-check --ref <ref>` |
| `not-in-run` | info | Entities hold a value of the version and are not in its run in force | Runs are sparse (ADR 0002): an entity absent from the run has no value in it. Same first steps as `past-ttl` |
| `consumer-stalled` | page | A batch the version's handler reads landed more than 15 minutes ago and is not applied | `bin/featctl stream --once` by hand, and read what it prints; `bin/featctl landing ls --source <source>` against the cursor in the note |
| `batches-skipped` | page | The consumer's cursor has gone past batches that are not in its applied set | Something other than the consumer moved the cursor. The note names the batches; `bin/featctl stream --rebuild <ref>` recomputes the version's counters from the landing area |
| `counters-off-lock` | page | The version's counters were built under another definition or slot than the lock records (or never) | `bin/featctl deploy --component stream` rebuilds what changed; a refused version stays as it was |
| `key-format` | page | The online store's key format is not the encoder's | `bin/featctl deploy --component online stream` migrates the store (ADR 0003); expect counters to rebuild from the start of the landing area |
| `nulls-up` | ticket | A larger share of the run in force's values are NULL than in the version's recent runs | `bin/featctl contracts report` for the source the feature reads (ADR 0014): a field a producer stopped sending shows there with its batches |
| `rows-down` | ticket | The run in force has far fewer rows than the version's recent runs | `bin/featctl landing ls --source <source>`: did the source land yesterday? `bin/featctl query` on `raw.batches` for the day |
| `drift` | ticket, 3 runs | What the store serves has moved away from the training set of the version's newest model (PSI > 0.25) | `bin/featctl monitor drift <ref>` bin by bin; tell the model's owner (the dataset's `owner`, `bin/featctl dataset show NAME`). Not a store fault by itself |
| `drift-watch` | info | The same at PSI > 0.1 | Nothing, unless it keeps rising |
| `parity-mismatches` | ticket | More than 1% of the parity sample differs between serving and training | on-call.md, "parity-nightly reports MISMATCH" |
| `parity-rising` | page | The parity mismatch rate went up against its last two weeks | As above; something changed since the last saved run |

## Changing the rules

- A rule's threshold for one version is an override, not a new rule:

  ```yaml
  overrides:
    customer_days_since_last_order@2:
      run-late: {when: "> 33"}           # served 3 h after its cutoff
  ```

  `off` turns a rule off for one version; `owner` sends its alerts elsewhere. A new version gets
  every rule of its mode from its first deploy.
- A known alert that someone is handling is a silence, with an end:

  ```yaml
  silences:
    - {rule: rows-down, ref: <ref>, until: "<ISO instant>", by: <team>, reason: "<what and the ticket>"}
  ```

  A silenced alert is still printed (`SILENCED`), with the silence's owner and reason, and not
  routed. `bin/featctl monitor rules` reports silences that have ended: remove them.
- `bin/featctl monitor rules` must print no `PROBLEM` line; a rule over a metric that does not exist
  is refused when the file is read, by every command.
- Rules that page need the platform team's review and the feature owner's.

## Reading a measurement

- Everything is measured at one moment (`--at`, default the house clock), against the stores as they
  are. A measurement that could not be taken has no value and a note; no rule fires on it.
- The online check reads at the slots the lock records. If a key of a view decodes to an entity
  whose slot is somewhere else, it is counted in the note of `holders` and not read: a reader looking
  that entity up would never find it there either.
- The history window is `settings.history_days` (14): missing cutoffs, the null and row baselines and
  the parity trend look that far back.
