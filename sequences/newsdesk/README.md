# newsdesk: a publishing pipeline as a SWE-Odyssey chain sequence

newsdesk is one repository and one LocalStack Community 4.14.0 account: the publishing back end
of a news site. Editors save and publish articles through a REST API; every publication fans out
over SNS/SQS to a static renderer (S3), a search indexer (DynamoDB) and a newsletter mailer (SES).
The sequence is a chain of eight tickets on that one system: it fixes stale pages, adds scheduled
publishing, a new content field, slug rules and section fronts, repairs alerting, removes an old
page format, and ends with a takedown that has to reach everything added before it.

Design: `design/newsdesk/` (SEQUENCE.md and tickets/ND-0N.md). Ticket contract: the atlas one,
`sequences/atlas-commerce/AUTHORING.md`; this sequence does not depart from it, so there is no
AUTHORING.md here. Platform-fact probes:
`testing/fact_probes/` (results in `RESULTS.md`).

Services (`environment/docker-compose.yaml`): `apigateway, dynamodb, iam, lambda, logs, s3, ses,
sns, sqs, stepfunctions, sts`. Tool: `deskctl`. Ticket prefix: `ND`.

## The system at the base

`environment/repo/` (96 files without `seed/`), deployed by `python3 deploy/deploy.py --all`.

| Component (deploy order) | Resources | Role |
|---|---|---|
| `store` (10) | DynamoDB `articles` (PK `article_id`; GSI `by-section-date`, `by-slug`), `render_state` (PK `article_id`, SK `consumer`) | Articles (working copy + `live` revision), applied revision per consumer |
| `events` (20) | SNS `content-events`; SQS `render-queue`, `search-queue`, `newsletter-queue`, each with a DLQ (`render-dlq`, ...) | Fan-out; subscriptions from `contracts/events/subscriptions.yaml` |
| `renderer` (30) | Lambda `nd-renderer`, S3 `nd-site` | `<section>/<yyyy>/<mm>/<slug>/index.html` + `index.json`, mobile pages under `amp/`, `cache-manifest.json` |
| `indexer` (40) | Lambda `nd-indexer`, DynamoDB `search_terms` (PK `term`, SK `article_id`; GSI `by-article`) | Inverted index; serves `GET /search?q=` |
| `mailer` (50) | Lambda `nd-mailer`, DynamoDB `subscribers` (PK `section`, SK `email`), `digest_state`, SES identity `digest@newsdesk.invalid` | Breaking-news alerts, per-section digests |
| `content_api` (60) | Lambda `nd-content`, REST API `ContentAPI` (stage `prod`), routes from `api/routes.yaml` | Create, update, publish, unpublish, sign-ups |
| `seed` (90) | - | Loads `seed/` once through the functions: 230 publish events (200 articles in 5 sections), 40 subscribers |

`bin/deskctl`: `deploy`, `verify`, `rerender`, `show-article`. `tools/`: `publish.py`, `seed.py`,
`send_digest.py`, `outbox.py`, `replay_event.py`. The verify gate (`gate/`, 7 rules at the base) is
static and reads the repository only.

House mechanisms (each has an ADR in `environment/repo/docs/adr/`):

| | Mechanism | Where it lives | Gate rule |
|---|---|---|---|
| H1 | Content model: `model/article.schema.json` + `model/fields.yaml` (per field: `render` block, `index: yes/no/boost`, `mail: yes/no`); the Lambda runtime has no YAML parser, so consumers name fields in code and the gate holds the code to the registry; events are validated against closed contracts | ADR 0001, `common/contract.py` | `H1-content-model`, `H1-field-usage` |
| H2 | Revisions: every save increments `revision`; an event carries `(article_id, revision)` and the whole article; a consumer applies an event only if newer than what `render_state` says it applied; `rerender` events re-apply the same revision | ADR 0002, `common/revisions.py` | `H2-revision-state` |
| H3 | Output paths built only by `common/paths.py`; every write/delete in `nd-site` goes through `common/site.py` and is appended to `cache-manifest.json` (`{path, op: put/delete, etag, at}`) | ADR 0003 | `H3-site-writes` |
| H4 | Slugs unique per section and fixed at first publish (not enforced at the base; ND-04 adds guards and the rule) | ADR 0004 | `H4-slug-guard` (from ND-04) |
| H5 | Events: contracts in `contracts/events/`, attributes `event`, `section`, `tags` (string array), subscriptions registry; consumers raise on failure | ADR 0005 | `H5-event-contracts` |
| + | Operators go through the services: the builder identity cannot write data; tools invoke `{"admin": ...}` operations | ADR 0006, `tools/_ops.py` | (deny-guard) |
| + | API releases: the `prod` stage only moves to a new route set when `release` in `api/routes.yaml` is raised | ADR 0007 | `API-routes` (list vs handler table) |
| + | Shared directories (`common/`, `model/`, `contracts/`) are packaged into every function: a change there needs all four redeployed | repo README, runbook `deploy.md` | graders' code-parity check |

Planted at the base (no comment points at any of them): the renderer and the indexer apply every
event and never read `render_state`; objects are written without a content type and every write is
appended to the manifest (ND-01); slugs are re-derived on every save and checked with a `by-slug`
query, and the archive has 6 pairs of articles sharing a slug and 10 articles whose slug changed
after publication (ND-04); the publisher sends `tags` as a comma-joined `String`, the newsletter
subscription is the only non-raw one while the mailer parses the body as the event, the
`breaking@` sender is never verified and send errors are swallowed (ND-06); unpublish only flips
the status and deletes the HTML (ND-08); `prod` does not serve new routes until `release` is raised
(ND-02, ND-03, ND-04).

## The chain

| ID | Kind | Class | Title | Reference deploys | F2P / P2P / regression | Known-bads |
|---|---|---|---|---|---|---|
| ND-01 | debug | core | Readers see old versions of updated articles | renderer, indexer, mailer, content_api | 5 / 6 / 0 | table-revision-compare, renderer-only, manifest-every-write |
| ND-02 | feature | core | Scheduled publishing | renderer, indexer, mailer, content_api, embargo | 9 / 5 / 3 | second-execution-unguarded, naive-timestamp, offset-ignored |
| ND-03 | feature | core | Corrections | renderer, indexer, mailer, content_api | 4 / 7 / 4 | not-in-fields-yaml, indexer-whole-json, stage-not-released |
| ND-04 | debug | core | Duplicate slugs and broken links | store, renderer, indexer, mailer, content_api, seed | 11 / 4 / 6 | index-query-uniqueness, stubs-not-in-manifest |
| ND-05 | feature | core | Section front pages | renderer, indexer, mailer, content_api, seed | 8 / 4 / 7 | limit-with-filter, fronts-only-on-publish |
| ND-06 | debug | gate | Breaking-news emails are not sent | events, renderer, indexer, mailer, content_api | 4 / 6 / 6 | filter-removed-errors-swallowed, verified-sender-reused, no-idempotency |
| ND-07 | removal | core | Retire the old mobile pages | renderer, indexer, mailer, content_api, seed | 7 / 5 / 8 | deleted-no-redirects, field-left-in-registry, index-not-rebuilt |
| ND-08 | incident | core | A takedown that must be complete | events, renderer, indexer, mailer, content_api | 9 / 6 / 14 | direct-deletes, current-text-terms |

Every grader also checks: `deskctl verify` exits 0 on the grading copy (run as `nobody`, no AWS
keys); the code running in the four functions is what the repository packages; the gate's own
source is unchanged except the file the ticket names (ND-04: the new rule file, proven with a
planted violation; ND-05 and ND-08: `bin/deskctl`). Graders drive fresh articles in fresh sections
through the public API, read results with the grader key, and never import repository code.

## Fact ledger

Which fact lives where, and which tickets require (R) or first reveal (V) it. "Found by" is how a
fresh agent can discover it inside the container.

| Fact | Where it lives | Found by | 01 | 02 | 03 | 04 | 05 | 06 | 07 | 08 |
|---|---|---|---|---|---|---|---|---|---|---|
| H2 revisions and `render_state` | ADR 0002, `common/revisions.py`, `show-article` output | docs, `render_state` items, `replay_event.py` | RV | R | R | | R | (R) | | R |
| H3 paths, `common/site.py`, manifest | ADR 0003, gate `H3-site-writes` | gate output, docs | RV | | R | R | R | | R | R |
| The fan-out path (topic, three queues, raw delivery, filters) | `subscriptions.yaml`, runbook `queues-and-dlqs.md` | docs, `aws sns/sqs` | V | | | | | R | | R |
| P1 SQS at-least-once, unordered | ADR 0002 | experiment (`replay_event.py`) | R | | | | | | | R |
| P2 S3 default content type | ADR 0003 (states the wanted types) | `head-object` | R | | | | | | | |
| Shared dirs are in every function | repo README, runbook `deploy.md` | code-parity complaint | V | R | R | R | R | R | R | R |
| API release number | ADR 0007, `api/routes.yaml` header | 403 on a new route | | RV | R | R | | | | |
| P4 Wait needs UTC `Z` (stricter here: offsets fail too) | from ND-02: ADR 0008, runbook `scheduled-publishing.md` | failed execution history | | RV | | | | | | |
| P8 execution names are single-use | from ND-02: ADR 0008 | `ExecutionAlreadyExists` | | RV | | | | | | |
| Embargo state (`publish_at`, `scheduled`, `schedule_seq`, execution `<id>-<seq>`) | from ND-02: ADR 0008 | docs, `GET /articles/{id}` | | V | | | R | | | R |
| H1 content model and field registry | ADR 0001, gate `H1-*`, runtime contract validation | gate output, publish failure | | | RV | | | | R | |
| H5 event contracts and attributes | ADR 0005, `contracts/events/` | gate output | | R | | | | R | | R |
| H4 slugs; P3 an index cannot enforce uniqueness | ADR 0004 (rewritten by ND-04), `common/slugs.py` | docs, concurrent publishes | | | | RV | | | | |
| Redirect records (`redirects` table; the renderer writes stubs for all of an article's records on every render) | from ND-04: runbook `addresses-and-redirects.md` | docs | | | | V | R | | R | R |
| Operators cannot write data; repairs are admin operations + a tool; the `seed` component runs them | ADR 0006, `tools/_ops.py`, `seed.py` | AccessDenied on a direct write | | | | R | (R) | | R | |
| P7 `Limit` before filter | from ND-05: ADR 0010, `common/store.py` | short pages | | | | | RV | | | |
| Front rebuild triggers | from ND-05: ADR 0010 | docs | | | | | V | | | R |
| P5 filter on string arrays; envelope vs raw | ADR 0005, `attributes.yaml` vs publisher code | DLQ message bodies | | | | | | RV | | |
| P6 SES refuses unverified senders | runbook `newsletters.md` | mailer logs after un-swallowing | | | | | | RV | | |

## Protected data

`environment/platform/builder-policy.json` denies the builder key: item writes (Put/Update/Delete/
BatchWrite/TransactWrite) on `articles`, `render_state`, `search_terms`, `redirects`, `slug_guards`;
`s3:PutObject`/`DeleteObject` on `nd-site/*`; `sns:Publish(Batch)` on `content-events`;
`sqs:SendMessage(Batch)` on the three consumer queues. Seed data is loaded by the functions
(`tools/seed.py` invokes admin operations and hands the archive's events to the consumers).
The agent exercises its changes through the API (`tools/publish.py`), by handing a consumer an
event (`tools/replay_event.py`, a direct invoke, which is allowed), with `tools/outbox.py` (mail
SES accepted) and `tools/send_digest.py`.

## Decisions where the design was silent, and deviations

- **Events carry the whole article.** H2 says an event carries `(article_id, revision)`; here it
  also carries the article as of that revision and consumers work from the event alone. Without
  that, out-of-order delivery could not produce a stale page.
- **P1 fallback used.** The emulator delivers in order; graders publish captured events again
  out of order with the grader key (a grader-owned queue subscribed to the topic captures the
  real events, so replays have exactly the system's format).
- **`amp` is not a deploy component.** It is templates and a render branch inside the renderer.
- **Extra base tables and indexes:** `digest_state` (the digest window per section) and the
  `by-article` index on `search_terms`.
- **Extra base tools:** `send_digest.py`, `outbox.py`, `replay_event.py` (testability: the builder
  cannot publish to the topic or send to the queues).
- **Extra mechanism: API release number** (ADR 0007), chosen so that "stage redeployed" in ND-03's
  reference is a discoverable house fact rather than an accident of the component.
- **Manifest entries carry the object's ETag**, which lets graders check one invariant everywhere:
  the last entry for a path describes the object now.
- **Redirect stub format (ND-04):** `index.html` with S3 `WebsiteRedirectLocation` =
  `/<section>/<yyyy>/<mm>/<slug>/`; the old `index.json` is removed. A takedown (ND-08) turns stubs
  into pages titled `410 Gone`.
- **Guard items live in their own table `slug_guards`** (the design leaves the place open).
- **ND-02 scope:** a live article can have a newer revision scheduled (status stays `published`);
  ND-08's scenario needs it. `contracts/events/` is touched by adding `EmbargoRelease` (the state
  machine's input contract).
- **ND-02 timing:** the design's "schedule 40 s ahead, live within 20 s" is graded as 30 s ahead and
  live within 40 s of the time (the ticket text says about 20 s); the grader skips a "not yet live"
  look when set-up ran so late that the time is almost due.
- **ND-04 uniqueness check:** the emulator's index reads are immediately consistent (P3), so
  "query the index before writing" only fails under concurrency. The grader runs 3 rounds of 6
  simultaneous publications and, deterministically, checks that an address an article has left is
  not given to a new article (which a current-slug index lookup cannot know).
- **ND-04 gate rule** is pinned in the ticket (`H4-slug-guard`, `gate/rules/h4_slug_guard.py`,
  fires on `by-slug` under `services/` or `tools/`) because the grader proves it with a planted
  violation.
- **ND-05 scenario:** scheduled articles that were never live have no `published_at` and are not in
  `by-section-date`, so the short-page trap (P7) is exercised with unpublished articles and with
  articles that were unpublished and then scheduled (status `scheduled`, in the index): 52
  published, 5 taken down (2 of them rescheduled), 10 scheduled-only; pages 20/20/7.
- **ND-07:** article pages of formerly mobile articles lose the `<link rel="amphtml">` line; that is
  the one stated page change. Unknown fields are refused in general (400 `unknown_field`); fields
  the API itself adds to answers are still accepted and ignored.
- **ND-08:** the stale event the grader delivers claims the revision the working copy had just
  before the takedown (a publication whose event arrives late), which is newer than what the
  consumers applied; a takedown implemented as direct deletes lets it through.
- **ND-08 audit and timers:** on this emulator a `stop_execution` sent right after `start_execution`
  can be lost (the execution stays `RUNNING`). A superseded timer is inert by its counter, so the
  reference's audit reports a pending publication from the article's `publish_at` only, and no
  grader asserts execution statuses.
- **Reference robustness (not asked of solutions):** the reference site writer lets the manifest
  catch up when a writer died between changing an object and recording it, records a batch's
  applied revisions in one transaction, and creates the objects of a first-time render with a
  conditional put. These keep a fresh `deploy.py --all` cheap and repeatable on a loaded host.
- **Role:** ND-06 is `gate`, the others `core` (the draft sequence.toml had `core` for all).
- The atlas reset/leak/forgery probe (`check_probe.py`) is specific to ATL-2/ATL-PH and was not run
  here; the platform files are byte-identical to atlas's.

## Validation

No model was run. Every number below is from 2026-11-25, on a laptop (Docker Desktop, 8 CPUs, 15.6 GB), one sequence at a time.

Dev stack (`devstack.py chain`): the reference scores 1 on all 8 tickets in 3 full passes; doing nothing scores 0 on all 8 with every fail-to-pass test failing cleanly and every pass-to-pass test (regression checks included) passing; all 21 known-bads score 0 and fail the checks they target.

Harbor 0.22 (`validate_chain.py --paired`): oracle 1 and no-op 0 on every step of the whole chain, and oracle 1 on each fresh task (one ticket from its start state, in new containers), with no grader error, tampering flag or exception.

| ticket | known-bads | setup (s) | grade, reference (s) | grade, nothing done (s) | fresh task: setup / grade (s) |
|---|---|---|---|---|---|
| ND-01 | 3 | 22 | 17 | 14 | 22 / 16 |
| ND-02 | 3 | 25 | 96 | 99 | 21 / 95 |
| ND-03 | 3 | 24 | 43 | 39 | 24 / 41 |
| ND-04 | 2 | 26 | 60 | 114 | 24 / 57 |
| ND-05 | 2 | 26 | 72 | 214 | 24 / 76 |
| ND-06 | 3 | 27 | 99 | 172 | 26 / 94 |
| ND-07 | 3 | 27 | 50 | 77 | 25 / 55 |
| ND-08 | 2 | 28 | 218 | 211 | 25 / 221 |

The hint test, the knowledge probe and fresh model runs (`design/BUILD.md`, phase 5) have not been done.

