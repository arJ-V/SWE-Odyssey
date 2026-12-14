# ADR 0015: The ops board as a service, and the zone directory

Status: accepted (2026-02)

## Context

The zone demand board started as one command, `bin/featctl run ops_board`: a line per zone with its
standing orders today, read through the SDK at the house clock, and the word "busy" at forty. Dispatch
planned the evening from it by running it in a terminal every few minutes, and copied the numbers to
the floor's whiteboard by hand.

That stopped scaling when the floor split into three desks:

- each desk lead wanted their own zones, with their own idea of "busy": a zone with one road in and
  three couriers is busy long before a market square with eight;
- the zone list lived in `board.yaml` as twenty-four ids, with nothing about who runs a zone, how big
  its evening crew is, or which zones can lend each other couriers; that knowledge lived in a
  spreadsheet the North desk kept, and drifted;
- the wall screens wanted a page, and the desks' chat bots wanted JSON, and both were scraping the
  terminal output;
- nobody could say how a zone's evening had gone so far, only where it stood now.

Dispatch's board web page (`ops_board_web`, ADR 0013) reads the counters straight from Redis with
`clients/ts/featread`, for its own reasons (latency, its own deploy). It does not want, and should
not carry, a copy of the zone list.

## Decision

**The board stays a consumer of the store, and grows into a small service in `consumers/ops_board/`.**
It reads one ref, `zone_orders_today@1`, through the SDK (filled values only, ADR 0004), declared in
`registry/consumers.yaml` as before. It writes nothing to the store. It is run by featctl like every
consumer (`bin/featctl run ops_board ...`), never imports featctl, takes "now" from `featurely.clock`
and builds no key.

**`run ops_board [--json]` is unchanged.** One line per zone in text; with `--json`, one line
`{"at", "ref", "zones": {zone: orders today}}`. Scripts and checks read it, and every new view of
the board is a subcommand (`board`, `zones`, `zone`, `desks`, `check`, `page`, `snapshot`, `history`,
`serve`) rather than a change to it.

**The zone directory (`consumers/ops_board/zones.yaml`) is the list of zones.** Desks (name, channel,
default thresholds) and zones (name, desk, opened, evening crew, neighbours, status, thresholds,
note). It replaces `board.yaml`'s zone list; `board.yaml` keeps the board's own settings. Rules:

- The board shows every zone the directory runs today (opened, not retired) **and every other zone
  with counters in the zone view**, the latter marked "not in the directory". The directory adds
  meaning to the board; it never hides a zone the store counts. A zone the order service starts
  sending before dispatch adds it is exactly the one the floor needs to see.
- A paused zone is still on the board and still counted; pausing says the desk is not staffing it.
- Thresholds resolve zone, then desk, then `board.yaml`. "Watch" is a share of "busy" unless set.
- The directory is configuration: how dispatch runs a zone. It names no customer and records nothing
  that happened in a zone; what happened is the online store's to say.
- `bin/featctl run ops_board check` (and `tests/test_ops_board_directory.py`) report its problems:
  unknown desks, neighbours not listed on both sides, a pause without a reason, ids that are not the
  zone entity's (`registry/entities.yaml`). A problem never takes the board down: the board shows a
  banner and carries on.

**The HTTP API and the page (`run ops_board serve`, job `ops-board`).** The standard library's
threading HTTP server, read-only (GET and HEAD), JSON under `/v1/`, one server-rendered HTML page per
board and per zone with no script and no external asset (the floor's screens are kiosks behind a
proxy). Responses carry an ETag and `Cache-Control: max-age=<refresh>`. A board is read from Redis
at most once per `api.cache_seconds` per process; the cache's age is measured with a monotonic timer,
because the house clock is pinned in sandboxes and a cache must still expire there. The board web
page (`ops_board_web`) reads the directory from `/v1/zones` and keeps reading counters itself.

**The board's history.** The service records what the board showed every `history.snapshot_every`
(default 15 minutes) in `$FEATURELY_HOME/ops_board/history/<yyyymmdd>.jsonl`, one file per UTC day,
zone ids and counts only, and keeps `history.history_days` days. It is the board's record of itself,
used for the recent pace and a zone's page; it is never read back into the store, never a source of
truth for a feature, and a sandbox's `deploy --all` starts without it.

**Pace and projection are planning aids, not features.** Day pace (orders per hour since 00:00Z),
recent pace (the change over about `history.recent_window`, from the snapshots) and a projection
(orders so far over the share of a day's orders dispatch expects by now, from `day_curve_percent`)
are computed in `consumers/ops_board/pace.py` from the board's own numbers. They are not served, not
in the registry and not something a model may train on; if a team wants a demand forecast, that is a
feature with a version, a definition and an owner.

## Consequences

- The zone list has one home. Adding a zone is a reviewed change to `zones.yaml`
  (`tools/zone_directory.py diff` shows what it does), not an edit in two places.
- The service is one more long-running process on the batch hosts (`deploy/schedule.yaml`, job
  `ops-board`, owner dispatch-ops). It holds no state that cannot be rebuilt: restart it at will.
- What the board counts is still exactly what `zone_orders_today@1` holds at the house clock. A
  change to that feature (its handler, its slot, ADR 0003's layout) reaches the board through the SDK
  with no change here, and the board's tests read the counters through the real SDK over an online
  store double built with `featurely/online/keys.py`, so they follow the layout wherever it goes.
- The board's `--json` line is an interface: changing it needs the same care as a published slot.
- The service has no authentication: it listens on the batch hosts' internal network only and shows
  zone counts, which every dispatcher may see. Anything that would show a customer does not belong in
  it.

## Alternatives considered

- **Let the board web page own everything.** It would need the zone list too, and the desks' bots
  would scrape HTML. The page's team wanted to stay a thin client of the store; we agreed.
- **Store the directory in the registry (`registry/entities.yaml`).** The registry says what an id is,
  not how dispatch staffs it; dispatch would need a platform review to move a courier.
- **A feature for "busy".** A threshold is a staffing decision that changes weekly; a feature version
  would have to be republished each time (ADR 0001) for no gain.
