- Siskin's `event_id` is a sequence per organization: once several organizations belong to one account,
  their events share ids, and an event is its organization and its id together.
- The warehouse runs nightly: a nightly run must give what a rebuild gives, and never re-reads old drops.
  The directory changes after events are loaded (a workspace can move to another account), so an account
  stored with each event at load goes stale.
- The directory is `siskin/org_directory/dt=YYYY-MM-DD/directory.csv` (`org_id`, `account_number`,
  `workspace`), every day from 2026-10-12; organizations above 900000 are workspaces. Some days' lists come
  incomplete (17, 23 and 31 October each miss one enterprise account's workspaces): an organization belongs
  to the account its latest listing names, not only the latest day's file.
- Organizations the directory never lists are the account their number names (docs/vendors/siskin.md).
- Production's warehouse holds product fact rows from early August (the old nightly key lost the rest); the landing holds five weeks of files
  (`bin/dh status`). Rows older than the window cannot be re-derived, so the account an organization
  belongs to must be applied when the metric is built, over every stored row, not stored in the fact
  (restating stored rows goes stale when a workspace moves; a full refresh loses the history).
- Production's last directory (2026-10-31) is one of the incomplete days.
- Product analytics, and customer health which reads it, takes each event's account from
  `mart_product__events` only (ADR 0012: an organization's activity counts for the account the metric counts
  it for); it must attribute organizations the way the metric does.
