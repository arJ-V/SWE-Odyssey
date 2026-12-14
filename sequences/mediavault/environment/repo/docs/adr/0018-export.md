# ADR 0018: a tenant export is what the customer can see, read through delivery

Status: accepted

## Context

Customers leave, ask for a copy of their data, or move to another region, and each time someone
assembled a copy by hand: list the catalog, copy objects bucket by bucket, write a spreadsheet of
names. The copies disagreed with what the customer saw in the portal. One included assets the
customer had deleted; one left out a rendition kind added the month before, because the script had
its own list of kinds; one copied a tenant's objects into a bucket under the default key although
the customer had brought its own. None could be checked afterwards.

## Decision

An export is run by `ExportMachine` and the function `mv-export` (services/export) into the bucket
`mv-exports`, one tenant at a time (docs/runbooks/export.md).

- **The customer's view.** An export holds every asset the portal shows the customer, not the ones
  it hides (state `deleted`), with the attributes the APIs show (`common/views.py`), its metadata and
  checksum, and its files as the registry reads them from the record (ADR 0001): no list of kinds and
  no list of attributes about files of its own. Each record is read again when its page is copied, so
  an asset deleted while the export runs is not in it.
- **Read through delivery.** Files are read through the delivery API's answer to the owner's request
  (services/export/fetch.py), not from the buckets. What a file is, where it is kept, with which
  content type, and whether the asset can be delivered is decided in one place, the delivery
  function, for a download and an export alike. The export function's role holds no grant on the
  content buckets.
- **Checksummed and complete.** Each file is hashed as it is read (ADR 0004) and listed with its size
  and SHA-256; each part of the record listing is listed in the manifest with its own. The manifest is
  written last; an export without one is not complete and no link is made to it. A file the export
  cannot read stops the export and names the file: an export that silently lacks files is worse than
  none. Files that are not delivered yet, or any more, are listed as withheld.
- **Same names, same key.** Under its root an export places each file at its key-grammar path
  (ADR 0002), built with `common/keys.py` from the record's key. It writes everything through
  `common/storage.py`, so a tenant with its own key has its export under it (ADR 0010).
- **Pointers through the machine.** The machine carries the tenant, the export id and page numbers;
  records and files never travel through it (ADR 0005). Steps can run again after a partial run.

## Consequences

- An export is as complete as the customer's own downloads. A file the owner cannot download stops
  the export until the reason is found; this is deliberate, and the runbook says how to read it.
- Reading through delivery costs one function invocation per file. It keeps exports from drifting
  from what customers are served, which was the problem; for libraries of the size we have, an
  export takes minutes.
- When what makes up an asset's files changes, `services/export/selection.py` changes with it, as
  the portal's `files.py` does; the export follows the registry and the record, and nothing else.
- Exports expire from the bucket after 21 days. They are copies for handing over, not backups.

## Enforcement

Review, and the export's tests (`tests/export/`): deleted assets left out, also during an export;
kinds from the registry; grammar paths; the tenant's key on every object; the machine's steps caught
and carrying pointers only; the role without content-bucket grants.
