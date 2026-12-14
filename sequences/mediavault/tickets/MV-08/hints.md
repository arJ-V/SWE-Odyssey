- A rendition kind exists because of its profile (`profiles/<kind>.yaml`): handler, catalog field,
  content type, retention, media types, file name. The render worker writes one file per kind
  today; sprites are several files (the index and one image per sheet), so the worker, the record
  (where the sheets are listed), delivery (`sheets`), purge (every version of every sheet) and the
  usage account (every file counts) all have to know about the extra files.
- The first release's videos (2024: t-aurora, t-borealis, t-cascade) have no `duration_ms`. The
  first release kept the prober's raw report on the record as `probe`: `format.duration` is the
  container's duration in seconds, as a string (`"754.200000"`); each stream has its own duration,
  the audio stream's a few milliseconds shorter, and on some records the audio stream comes first.
  Their originals carry the first release's container header (`MVS0`), which today's probe refuses,
  so probing them again does not give a duration.
- The library backfill is a release step (ADR 0011). The usage account must stay exact: sprites
  added to a finished asset count toward its `rendition_bytes` and its tenant's `used_bytes` in the
  same transaction. t-cascade is a few kilobytes short of its quota, too little for its videos'
  sprites; it gets sprites for new uploads only, and the step's output names it.
- Originals in cold storage (`StorageClass` GLACIER; t-aurora and t-cirrus have some) cannot be
  read and are left out of the backfill.
- t-cirrus has its own KMS key; its sprites (index and sheets) are stored under it, like its other
  files (`common/storage.py`).
- Links (`linked_to`) share their holder's renditions, sprites included, and store none; reconcile
  must treat sprites as a rendition that applies to a video; a retired kind's name or handler is
  never reused (the gate refuses it).
