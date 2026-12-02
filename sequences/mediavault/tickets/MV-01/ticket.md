# Uploads with unusual names never become ready

Support keeps escalating two complaints from Aurora and Borealis. They turn out to be about the
same part of the system: what happens between an upload landing in the ingest bucket and the
asset becoming `ready`.

**Some uploads never finish.** A file whose name contains a space, a plus sign or a non-ASCII
character is accepted by `POST /assets`, the bytes arrive, and the asset then stays in
`uploaded` for good. `Q3 report + final (v2) – résumé.mov` is a real example from last week.
Everything uploaded through the multipart routes ends the same way, whatever it is called.

**Some finished assets come undone.** Now and then the storage service delivers the
notification for an upload a second time. When that hits an asset that is already `ready`, the
asset drops back to `rendering` and never leaves it, and its record has been rewritten (its
`version` starts over).

## What we need

- Every successful upload reaches `ready` within 60 seconds, whatever the client called the
  file, single-part or multipart (a 12 MB multipart upload included), with the renditions that
  apply to it.
- The asset's `original_name` — on the catalog record, in `GET /assets/{id}` and in
  `mvctl show-asset` — is exactly the string the client sent: the same characters, nothing
  escaped, replaced or cut.
- An upload is processed once. A storage event that arrives again for an asset that has already
  been processed is acknowledged and changes nothing: the record stays as it was (same `state`,
  same `version`, same everything), no second run of the rendition machine is started for the
  asset, and `mv-probe` does not report the message as failed (its answer for it is an empty
  `batchItemFailures`).
- Uploads that work today keep working.
- Leave the relay (`mv-notify`, `services/notify/`) exactly as it is. What it puts on
  `ingest-queue` is a contract with other consumers, and events will keep arriving in that
  format.
- `bin/mvctl verify` passes. The gate (`gate/`) and `bin/mvctl` are not part of this change.
- Ship it the way this repository ships code: through `deploy/deploy.py`. Our checks compare the code running in the system's functions with what the repository packages for them, so
  code uploaded by hand will be flagged.
