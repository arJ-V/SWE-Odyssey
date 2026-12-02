# PRC-07 · Retire the legacy status attribute and poll endpoint

Sequence: `parcelgrid`. Read `SEQUENCE.md` first.

- Kind: removal
- Class: core
- Builds on: PRC-04, PRC-05, PRC-06
- Requires: H1, H3, H4, P5
- Reveals: nothing new
- Touches: `model/entities.py`, `docs/keys.md`, `enricher`, `projector`, `pg-notifier`, `tracking_api`, `gridctl`

**At the base.** State items carry both `status` and an older `legacy_status` with different
names (`DLVD`, `OFD`). The notifier's templates and the poll endpoint read the old one.

**Request.** Remove `legacy_status` and `GET /parcels/{id}/poll`. The poll endpoint answers 410.
No item in the table carries the old attribute; nothing writes it; every reader uses `status`.
Notices keep their wording. The key documentation and entity definitions no longer mention it.

**Reference change.**
- Readers moved to `status`; dual write removed; entity and docs updated.
- Backfill registered as `gridctl rebuild drop-legacy-status`, paginated.
- API resource returns 410; stage redeployed.

**Checks.**
- After backfill, a full scan finds no `legacy_status`.
- New events produce items without it; notices for all four statuses still correct.
- Poll endpoint 410; route board and tracking unchanged.

**Known-bad.**
- Backfill that reads one page.
- Attribute removed from the writer while the notifier still reads it.
