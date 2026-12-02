# newsdesk build progress

## Status
- Phase 0 (environment copy, compose services, builder policy): done.
- Phase 1 (fact probes P1-P8, RESULTS.md): done. P1 ordering not shown -> fallback (grader replays events out of order).
- Phase 2 (base repo): IN PROGRESS.
- Phase 3 tickets: ND-01 stub only.

## Decisions (also to go into README)
- Event body carries the full article snapshot; consumers render from the event, never from the table.
- Manifest entries {path, op: put|delete, etag, at}; invariant graded: last entry per path reflects the object.
- Redirect stub = index.html with S3 WebsiteRedirectLocation; redirects table (PK path, GSI by-article).
- Guard items in table slug_guards (PK guard = "<section>/<slug>").
- API routes in api/routes.yaml with a `release` number; stage redeployed only when release is bumped.
- Operator tools invoke service admin operations ({"admin": ...} payloads); builder cannot write data directly.
- Graders: tap queue on content-events to capture/replay real events (verifier key).
