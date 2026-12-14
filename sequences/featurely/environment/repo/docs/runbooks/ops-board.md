# Runbook: the ops board

The zone demand board, its zone directory, its API and page, and its history (ADR 0015). Owner:
dispatch-ops (`#dispatch-central` routes to whoever holds the board this week).

## What runs where

| What | Where | How |
|---|---|---|
| The board in a terminal | any workstation or batch host | `bin/featctl run ops_board` (`--json` for scripts) |
| The full board | same | `bin/featctl run ops_board board [--desk D] [--area A] [--level busy]` |
| The API and the page | batch hosts, job `ops-board` (`deploy/schedule.yaml`) | `bin/featctl run ops_board serve` |
| The board's history | `$FEATURELY_HOME/ops_board/history/<yyyymmdd>.jsonl` | written by the service every 15 minutes |
| The zone directory | `consumers/ops_board/zones.yaml` | a reviewed change, like code |
| The board's settings | `consumers/ops_board/board.yaml` | thresholds' defaults, refresh, history, the day curve |

The board reads `zone_orders_today@1` through the SDK at the house clock, and nothing else. Its
numbers are the online store's numbers: if a number on the board is wrong, the store's counters are
wrong, and the place to look is the feature and its runbook (`docs/runbooks/streaming.md`), not this
service. The board does not cache anything across restarts and never writes to the store.

## Starting, stopping, checking the service

```
bin/featctl run ops_board serve                         # 127.0.0.1:8470, snapshots every 15m
bin/featctl run ops_board serve --host 0.0.0.0 --port 8470 --snapshot-every 15m   # as the job runs it
bin/featctl run ops_board serve --no-snapshots          # a second instance, e.g. on a laptop
curl -s localhost:8470/healthz                          # {"ok": true, "online_store": "ok", ...}
```

`serve` runs until interrupted. Stop it with Ctrl-C (or the scheduler's stop); it holds no state that
a restart loses, apart from a snapshot it had not taken yet.

`/healthz` answers 503 with `ok: false` when the board cannot be read; `online_store` says why (the
SDK's own error). If Redis refuses the store's user or stops answering, follow
`docs/runbooks/on-call.md`; the service needs no restart afterwards, it reads again on the next
request.

Run only one instance with snapshots per home: two would both write the history. A second one with
`--no-snapshots` is harmless.

## The API

All GET (HEAD works too), JSON unless the path says otherwise, read-only.

| Path | What |
|---|---|
| `/` | the board page; `?desk=north` for one desk |
| `/zones/<zone>` | a zone's page: its row, its directory entry, its neighbours, today so far |
| `/healthz` | the service's health |
| `/v1/board` | the board: `zones` (as `--json`), `rows`, `desks`, `areas`, `unlisted`; filters `desk`, `area`, `level` |
| `/v1/board.csv` | the rows as CSV, same filters |
| `/v1/zones`, `/v1/zones/<zone>` | the directory; one zone with its row, neighbours and today's snapshots |
| `/v1/desks` | the desks with their totals |
| `/v1/history?day=YYYY-MM-DD&zone=<zone>` | a UTC day's snapshots, or one zone's series |
| `/v1/directory/problems` | what `run ops_board check` reports |

An unknown parameter is a 400 that lists the parameters the path takes; an unknown zone, desk or
area is a 404. Responses carry an ETag: clients that send `If-None-Match` get a 304 when nothing
changed. The board is read from the store at most every `api.cache_seconds` (10 s) per process, so a
wall of screens costs the store one read every ten seconds, not one per screen.

## Reading the board

Each row: the zone, its name, its orders today (standing orders placed since 00:00Z), its level, its
"busy at", day pace, recent pace, projection and evening crew.

- **Levels.** `busy` at the zone's busy_at (its own, else its desk's, else `board.yaml`'s 40);
  `watch` from 75% of that (`watch_share`) unless the zone or desk sets `watch_at`; else `normal`.
- **Not in the directory.** A zone with counters that `zones.yaml` does not list. It is on the board
  on purpose; add it to the directory (below) the same day.
- **Paused, retired.** A paused zone is still counted; a retired zone shows only if it still has
  counters today, which is worth asking the order service about.
- **The day turns at 00:00Z** (18:00 local in winter), as every streaming feature's day does. Pace
  and projection start again then.

## Pace and projection

- *Day pace*: orders today per hour since 00:00Z (blank for the first half hour).
- *Recent pace*: the change in orders today over about the last hour (`history.recent_window`), from
  the board's snapshots. It needs the service to have been running; after a restart it is blank
  until there is a snapshot old enough. It can be negative: a cancellation takes an order off.
- *Trend*: "rising" or "easing" when the recent pace is more than a quarter (at least one order an
  hour) away from the day pace.
- *Projection*: orders so far divided by the share of a day's orders dispatch expects by now
  (`day_curve_percent`, the planning team's estimate from last quarter, rounded). Blank until a
  quarter of the day is expected (`projection_from_share`). It is a planning aid for the evening
  crews: it knows nothing about weather, weekdays or promotions. Do not feed it to a model; a demand
  forecast would be a feature of its own (ADR 0015).

When the planning team updates the curve, change `day_curve_percent` (24 numbers, 00Z first; they
need not sum to 100, the board normalises them) and say in the commit where the numbers came from.

## Changing the zone directory

Every change is a commit to `consumers/ops_board/zones.yaml`, reviewed by the desk that runs the
zone. Before you push:

```
bin/featctl run ops_board check                           # 0 problem(s)
git show HEAD:consumers/ops_board/zones.yaml > /tmp/old.yaml
python3 tools/zone_directory.py diff /tmp/old.yaml        # what your change does
python3 -m pytest -q tests/test_ops_board_directory.py
```

**Add a zone.** Its id is the one the order service sends (`z_<area>_<nn>`, `registry/entities.yaml`).
Give it a name, a desk, the `opened` date dispatch starts running it, the evening crew, and its
neighbours, and add it to each neighbour's list too (the check insists on both sides). A zone with an
`opened` date in the future is not shown until that day unless it already has counters.

**Pause a zone** (roadworks, a closed bridge): `status: paused`, a `note` saying why (the check
refuses a pause without one) and `until`, the last paused day. The day after `until` the board shows
it active again and the check asks you to tidy the entry.

**Move a zone to another desk:** change `desk`. Its thresholds follow the new desk unless it has its
own.

**Retire a zone:** `status: retired` and `retired`, the first day dispatch no longer runs it. Remove
it from its neighbours' lists, or the check reports a retired neighbour. Keep the entry: the history
and old pages still name it.

**Thresholds.** Set `busy_at` on a zone only when its crew or roads make it different from its desk;
otherwise change the desk's. The floor reads "busy" as "lend couriers now".

## Lending couriers

`python3 tools/zone_directory.py lending` lists the groups of zones connected by neighbours: couriers
can be lent along a chain of neighbours within a group. Today all running zones form one group; if a
change splits it, the tool says so and the change probably dropped a neighbour.

## The history

- One file per UTC day, one line per snapshot: `{"at", "ref", "zones": {zone: orders}}`. Zone ids and
  counts only.
- `bin/featctl run ops_board history [--day YYYY-MM-DD] [--zone Z]` reads it;
  `bin/featctl run ops_board snapshot` records one by hand (a second one at the same instant is not
  written).
- The service keeps `history.history_days` (14) days and deletes older files once a day.
- A line that cannot be read (a crash mid-write) is skipped and counted (`unreadable_lines`).
- In a sandbox, `bin/featctl deploy --all` replaces `$FEATURELY_HOME` and with it the history; the
  sandbox's pinned clock means every snapshot is at the same instant, so `snapshot` writes once.

## The page on the floor's screens

The screens open `http://<batch host>:8470/?desk=<desk>` in kiosk mode. The page reloads itself
every `page.refresh_seconds` (30). It needs no script and no external file; if a screen shows an
error page, the service answered (check `/healthz`); if it shows nothing, the service is down
(restart the job).

## When something is off

| Symptom | Look at |
|---|---|
| The page shows a banner about directory problems | `bin/featctl run ops_board check`, fix `zones.yaml` |
| A zone is "not in the directory" | add it (above) |
| `/healthz` is 503 | its `online_store` message; then `docs/runbooks/on-call.md` |
| A number disagrees with what the desk counted | the board shows the store's counters as they are: the feature's runbook (`docs/runbooks/streaming.md`) |
| Recent pace is blank | the service has not been up long enough for a snapshot an hour old |
| The board is slow | the store; the board does two Redis round trips per read (a SCAN of the zone view, one pipelined read) |
