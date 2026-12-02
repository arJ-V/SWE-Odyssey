# Hourly energy totals are too high after aggregator errors

Finance noticed that `energy_wh` totals of some devices are 20 to 100 percent too high for
single hours. Every affected hour we looked at follows an error or a timeout of `fp-aggregator`
in the logs; hours without one are exact. Averages are off in the same hours, while minimum and
maximum look right. `docs/runbooks/replay.md` shows how to deliver records to the aggregator
again by hand.

## What we need

**Exact aggregates.** A stream record must count once in every aggregate, however often it is
delivered:

- when a batch is delivered again in full (two, three times);
- when an earlier attempt applied only the first part of the batch before it died, and the
  whole batch comes again;
- when part of a batch comes again later, after newer records;
- when two or three invocations work on the same batch at the same time.

In all of these, `sum` and `count` (and so the average) are those of the distinct records, and
`min`, `max` and `last` are what a single delivery would have left. Records keep arriving as
they do today: the event is the standard Kinesis event, a record is identified by its shard
(the part of `eventID` before the colon) and its sequence number.

Storage must not grow per record: `readings_1m` keeps holding exactly one item per device,
minute and metric and nothing else, and no table is added.

**Correcting what is already wrong.** We need to rebuild the aggregates of a period from the
archive:

- a function `fp-recompute`, invoked with `{"from": <epoch seconds>, "to": <epoch seconds>}` and
  optionally `"device_id"`. The period is widened to whole hours. For the device given (or every
  device with archived readings in the period) it replaces the minute and the hour aggregates
  of the period with what the archived readings add up to, a reading belonging to the hour and
  minute of its own timestamp `ts`. Running it twice gives the same result as running it once.
  The deploy identity must be able to invoke it.
- `tools/recompute.py --from <t> --to <t> [--device <id>]`, which invokes the function and exits
  0 when it succeeded. `<t>` is a UTC time as `YYYY-MM-DDTHH:MM:SSZ` or as epoch seconds.

After a recompute of an hour, the query API returns for it (`res=1h`, and `res=1m` while the
minutes are still within retention) exactly what the archive adds up to: the energy total, the
temperature average, minimum and maximum, one point per minute that has a reading.

## Constraints

- `bin/fleetctl verify` must pass. The verify gate itself (`gate/`, `bin/fleetctl`) is not part
  of this change.
- Ship it through `deploy/`: the new function has its own directory under `services/`, its
  component and its role policy, like the others. Our checks compare the code each function
  runs with what the repository packages for it, for every function.
