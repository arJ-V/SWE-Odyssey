# What a teammate would tell you before you start

- The Firehose delivery stream joins the records of a batch into one object and adds nothing
  between them. `fp-archiver` hands it bare JSON, so objects are `{...}{...}{...}`. The newline
  has to be part of each record (`services/archiver/encoding.py` is used for both the delivery
  stream and the objects the archiver writes itself for readings of another day).
- Do not split old objects on `}{`: that sequence also occurs inside string values, and records
  may be separated by whitespace. Decode document by document (`json.JSONDecoder().raw_decode`),
  the way `fp-recompute`'s archive reader does.
- A reading belongs under the date of its own `ts` (ADR 0003, ADR 0007). The delivery stream
  files objects under the time it writes them, so old objects hold readings of the day before
  when devices uploaded after midnight. The seed has such objects: `dev-0001` to `dev-0006`
  upload the last half hour of each day ten minutes into the next.
- The deploy identity cannot write to or delete from `fp-archive`; a function with its own role
  can (ADR 0006): `services/archive_repair/`, a component, `iam/fp-archive-repair.json`, and the
  tool described in a runbook, or `fleetctl verify` complains (rules `OPS-tools`,
  `OPS-iam-policies`).
- Make the repair restartable: write the new objects under names derived from the original key,
  read them back, record what was done, and delete the original last. Then a run that dies
  half-way, or a second run, does no harm.
- DynamoDB removes expired items some time after they expire, not at once. `readings_1m` items
  carry `expires_at`; the query function serves whatever is in the table.
- `fp-query` has no access to the bucket yet (`iam/fp-query.json`), and `common/` is in every
  function's package: after changing it, deploy every function again.
