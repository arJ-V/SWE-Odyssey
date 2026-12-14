# Runbook: on call

The data on-call owns production's runs for a week: the nightly run, the weekend backfill, the deploys and
the exports they write (docs/runbooks/nightly-runs.md, docs/runbooks/releases.md). It does not own the
vendors, finance's close or the tools that read our files; it owns knowing when one of them is the cause and
telling the right person.

These are rules, not a script. Every incident is different; the rules are what held across the ones we
wrote up (docs/postmortems/).

## What pages, and how urgent it is

| Sign | Severity | Why |
|---|---|---|
| A deploy failed (`bin/dh runs --failed --kind deploy`) | high | nothing in it shipped; exports were not written (ADR 0013: all or nothing) |
| A nightly run failed | high | every table is a day behind; the facts wait for the next run |
| The weekend backfill was refused | medium, high in close week | a refusal changes nothing, but whatever it was meant to pick up is still missing |
| A feed is late (`bin/dh freshness`) | medium | the vendor's day is missing; the marts are a day behind for it |
| A house test fails (`bin/dh build` FAIL lines, `bin/dh audit`) | high for `H5-close` and grain, medium otherwise | a failing test skips everything downstream of it (ADR 0003) |
| A reader says a number is wrong | judged on the number | see "A number looks wrong" below |

Close week (from a month's end until finance signs it: docs/runbooks/month-end-close.md) raises everything
that touches revenue by one level. Board week (the pack is pulled the morning before the board meets:
`exports/board_pack.yml`) does the same for every page of the pack.

## First look

- **Read what production recorded before anything else.** `bin/dh status` gives the last nightly run, the
  last deploy and backfill (and the last one that failed, with its error), each fact's newest drop and the
  landing window; `bin/dh runs --failed` lists every failure. The message a run recorded is the first fact
  of the incident; write it down as it reads.
- **Then the feeds.** `bin/dh freshness` judges each declared feed against the business date (ADR 0014),
  and each fact against its landing. A feed that did not arrive is the vendor's; a fact behind a landing
  that did arrive is ours.
- **Then the tests.** `bin/dh audit` lists the tests holding failing rows; `bin/dh audit <name>` prints them.
  A relation no test writes any more is stale: ignore it.
- **Look on a copy.** Every question about production is asked of production's warehouse read-only
  (`bin/dh sql`, which opens it read-only) or of a copy (`.sandbox/`, docs/runbooks/releases.md). On-call
  never opens production's file for writing.

## Rules while it is happening

- **Do not run what failed again until you know why it failed.** A nightly run that failed on a vendor's
  file fails again on the same file; one that failed on disk space fails again on the same disk
  (docs/postmortems/2026-04-disk-full-nightly.md).
- **A refused backfill is not forced.** The backfill's guard refuses because a vendor's partition now holds
  fewer rows than the fact loaded from it (ADR 0007); `--force` would replace rows only the warehouse holds
  with fewer. Find out from the vendor what happened to that partition (docs/vendors/), and treat any repair
  of stored rows as a release (ADR 0008), rehearsed on a copy, reviewed, and shipped by deploy.
- **Never `--full-refresh` an incremental fact on production**, and never restore one from a rebuild
  (ADR 0007, ADR 0009). A rebuild holds the landing window only.
- **Nothing is fixed by hand in production.** No `duckdb` session on production's file, no edited table.
  A repair is a release step: it runs once, in order, everywhere, and the ledger records it.
- **A missed night is the next night's work.** ADR 0007 has an incremental fact read by arrival, from a
  lookback before the newest drop it holds (`late_window_days`), so a nightly run after a missed one is meant
  to take what arrived in between. Whether it did is checked, not assumed: `bin/dh freshness` after the run.
- **Exports are someone's morning.** Every spec names its owner (`owner:` in `exports/<name>.yml`). When a
  deploy failed, the owners of the files it would have written are told before their day starts that they
  have yesterday's file. When a file went out wrong, they are told what was wrong and which rows.
- **Finance's signed numbers are finance's.** If a closed month looks wrong, the warehouse is not
  where it is fixed: closed months are served from what finance signed (ADR 0005). Tell finance; what changes
  in a closed month shows up as an adjustment in the first open month, and nowhere else.

## A number looks wrong

- Ask which number: the dashboard (an exposure, `models/**/_*__exposures.yml`), the column and the period.
  `bin/dh explain <model>` gives the model's grain, tests and the ADRs that apply; `bin/dh lineage <model>
  --up` gives what it reads.
- Find the definition before the cause. The metric's definition is in docs/metrics/definitions.md and the
  subsystem's rules in its ADR (0010 movements, 0011 receivables, 0012 product, 0013 exports); what each
  column means is in docs/dictionary/. A number that disagrees with another tool's may be right by our
  definition: say which definition differs, and stop there.
- Compare like with like: the same accounts (C1, our own accounts are left out of metrics: C7), the same
  clock (C2, everything is UTC), the same currency and rate (C3), the same business date (C4).
- A difference in a closed month is finance's (above). A difference in an open month is ours to explain
  and, if it is a defect, to fix through the normal change: ducklint, build, deploy.

## Hand-over

At the end of the week, the on-call writes in the team channel, for each incident: what was seen (the run's
message, the feed, the test), what was done, what is still open and who has it. An incident that lost or
changed data a reader used gets a postmortem (docs/postmortems/README.md), whoever is on call when it closes.

## Contacts

| Who | For |
|---|---|
| The vendor's support (docs/vendors/) | a missing, late or changed file |
| Finance data (`finance-data@duckhouse.invalid`) | the close, the board pack, the finance feeds, the receivables files |
| The owner in an export's spec | anything about that file |
| The owner of a dashboard (its exposure's `owner`) | anything about that dashboard |
| Sales operations | the CRM's data (docs/vendors/rookbook.md) |
