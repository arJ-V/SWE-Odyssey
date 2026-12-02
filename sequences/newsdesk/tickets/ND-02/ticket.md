# Scheduled publishing

The newsroom wants to file a story and have it go live at a set time: embargoed reports, the
morning edition, a correction that has to land together with a statement. Today "publish" always
means "now".

## What we need

**Publishing with a time.** `POST /articles/{id}/publish` accepts an optional JSON body
`{"publish_at": "<time>"}`.

- A `publish_at` in the future schedules the publication instead of doing it. Until that time
  nothing downstream knows about it: no page, no search hit, no mail, no `ArticlePublished` event.
  At that time the article goes live through the normal pipeline, exactly once (one
  `ArticlePublished` event), and the page is there within about 20 seconds.
- What goes live is the article as it was saved when it was scheduled.
- While it waits, an article that has never been live has `status` `"scheduled"`, and
  `GET /articles/{id}` returns `publish_at`. Once it is live, `status` is `"published"` and
  `publish_at` is gone.
- An article that is already live can get a new revision scheduled the same way. Its `status`
  stays `"published"` and its live page stays as it is until the time comes; then the scheduled
  revision replaces it.
- A `publish_at` in the past publishes at once. No body, or no `publish_at`, publishes at once as
  it does today; if a publication was pending for the article, it is dropped and its old time
  passes without anything happening.

**Changing your mind.** `PATCH /articles/{id}/schedule` with `{"publish_at": "<time>"}` moves a
pending publication to another time, any number of times, earlier or later; the article is
published once, at the time it was last moved to, and not at any of the earlier ones.
`{"publish_at": null}` cancels it: the article is never published by the old schedule, and a
never-published article is a `"draft"` again. When nothing is pending the route answers 409
`{"error": "not_scheduled"}`.

**Times.** `publish_at` is accepted in any ISO-8601 form that carries an offset
(`2026-12-01T06:00:00+09:00`, `...-05:00`, `...Z`). It is stored and returned in UTC with a
trailing `Z`, and it means that instant, whatever offset it was written with. A time without an
offset is refused with 400 `{"error": "invalid_publish_at"}` and schedules nothing.

**Where it lives.** The waiting is done by a Step Functions state machine named `EmbargoMachine`,
deployed by a new component `embargo` (`python3 deploy/deploy.py --component embargo`; it must
also come up with `--all` on a fresh environment).

**As always.** `bin/deskctl verify` passes (neither `gate/` nor `bin/deskctl` changes); the change is in the repository and deployed with
`deploy/deploy.py` (we compare the code running in the four functions with what the repository
packages); publishing, rendering and search for ordinary articles keep working as they do now.
