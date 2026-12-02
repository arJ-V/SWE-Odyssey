# What a teammate would tell you before you start

- `PutRecords` on the stream does not fail as a whole when it cannot take every record. It
  answers 200; the response has `FailedRecordCount` and one entry per record of the request, in
  the same order, each with either a `SequenceNumber` (taken) or an `ErrorCode` (not taken).
  Nothing raises. Code that does not read the response loses the refused records silently.
- Write again only the entries that came back with an error. The others are already on the
  stream; sending the whole batch again puts them there twice, and the aggregator counts every
  record it sees.
- You can make the stream refuse records at will: ingest writes through a drill proxy, and
  `tools/stream_drill.py --fail-pct 30 --seconds 120` makes it refuse that share of the records
  of each write (`--fail-pct 100` refuses everything, `--off` ends the drill).
- Ingest is the function `fp-ingest`, deployed by the component `ingest_api`; the stream write
  itself is in the shared `common/` package. `common/` is packaged into every function, so after
  changing it every function has to be deployed again (`bin/fleetctl deploy` deploys everything)
  or the deployed packages no longer match the repository.
- `tools/send_readings.py` posts to the ingest URL; with `--url` it needs no AWS credentials.
- A write through the drill proxy can take seconds on a busy account. Give a request a retry
  budget of ten seconds or more (the answer is due within twenty), or the first write uses the
  whole budget and nothing is retried.
