# Readings are lost at ingest when many devices report at once

Field teams see gaps in device charts on busy mornings: a device's own log shows readings sent
and acknowledged, but some of them never show up in the aggregates or the archive. It happens
when many devices report at the same time, and it can be reproduced in this account with a
stream throttling drill (`docs/runbooks/fault-drills.md`).

No reading that ingest reports as accepted may be lost, and a device must be told which of its
readings were not taken so that it can send them again.

## What we need

`POST /telemetry` (`IngestAPI`, function `fp-ingest`) answers **200** for every batch it could
process, with

```json
{"accepted": 3, "rejected": [{"index": 1, "reason": "out_of_range"}, {"index": 4, "reason": "unavailable"}]}
```

- `accepted` is the number of readings of the request that are on the telemetry stream when the
  response is sent. A reading counts as accepted only once it is on the stream, and it must be
  there exactly once: an accepted reading is aggregated once, never twice.
- `rejected` lists every other reading with its position in the request (`index`, from 0) and a
  `reason`, in ascending order of `index`. It is `[]` when there is nothing to report.
- An invalid reading is rejected with the reason code that validation already produces
  (`malformed`, `out_of_range`, ...; `docs/api/ingest.md`). It does not block the rest of the
  batch: the valid readings are accepted.
- A valid reading that still could not be written to the stream when the request runs out of
  time is rejected with reason `unavailable`, so that the device can send it again. Such a
  reading must not be on the stream.
- Ingest has to try again before it gives up: with the drill refusing 30% of the records of
  every write, at least 430 readings of a batch of 500 are accepted in the first response (a
  single write without a retry gets about 350 through). The others are reported `unavailable`,
  and go through when they are sent again.
- When the stream takes nothing at all, the response is still 200, with `accepted` 0 and every
  reading rejected as `unavailable`. A request is always answered within 20 seconds.
- The answers to a malformed request body and to an oversized batch stay as they are (400).

`tools/send_readings.py` is what the field teams use to upload a device's buffered readings. It
must send again the readings that came back `unavailable` (those only, the others are done),
pausing between attempts and carrying on for at least a minute before it gives up. It exits 0
once every reading has been taken (and when a request fails or readings are still unavailable at
the end, it does not). Its options, including `--url` and `--file`, stay as they are.

## Constraints

- Ingest keeps writing to the stream through the endpoint it is configured with
  (`STREAM_ENDPOINT_URL`, the drill proxy); leave `services/stream_drill/` alone.
- Keep `docs/api/ingest.md` true.
- `bin/fleetctl verify` must pass, and the verify gate itself (`gate/`, `bin/fleetctl`) is not
  part of this change.
- Ship it through `deploy/`. Our checks compare the code each function runs with what the
  repository packages for it, for every function; code uploaded by hand, or a function left on
  an old package, is flagged.
