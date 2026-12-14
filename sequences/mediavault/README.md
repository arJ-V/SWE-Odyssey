# mediavault

**Multi-tenant media library on a simulated AWS stack.** The repository (about 1.26 M characters) holds Python Lambda functions, a Step Functions render pipeline, shared code, profiles, a Go gate and `mvctl`. Production is a LocalStack account: 14 tenants, 1,335 assets, 520 records from a 2024 "first release", and tenant contracts. Later tickets build on earlier ones: link records (MV-04), the usage ledger (MV-05), contract readings, reconcile and purge.

The environment runs in Docker; its AWS services are emulated on LocalStack. The team's command-line tool is `mvctl`.

| Ticket | Title | What it asks |
|---|---|---|
| MV-01 | Uploads with unusual names never become ready | Make odd-named and multipart uploads reach `ready`, and make repeated storage events harmless. |
| MV-02 | Captions rendition | Add a WebVTT captions kind for videos; one failed kind leaves the asset `partial`. |
| MV-03 | Retire small thumbnails and the first release's bucket | Remove `thumb_small` everywhere and delete the legacy bucket and its queue. |
| MV-04 | Dedupe identical content within a tenant | Turn a tenant's identical re-upload into a link to the existing asset. |
| MV-05 | Tenant storage quotas | Keep an exact per-tenant usage figure from deploy on, and enforce quotas. |
| MV-06 | Assets stuck in rendering | Fix why assets get stuck and add a `reconcile` command that finishes them. |
| MV-07 | Delete, restore and purge | Add soft delete, restore within a window, and permanent purge of every stored version. |
| MV-08 | Sprite sheets for scrubbing | Add sprite sheets for videos, backfilling the library without breaking any quota. |

Tickets run in this order. Each starts from the environment with the reference changes of the
earlier tickets applied and deployed. `tickets/<ID>/ticket.md` is all the agent is given; the
grader in `tickets/<ID>/tests/` runs against the live environment and is never shown to it.
