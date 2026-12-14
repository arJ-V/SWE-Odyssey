# ADR 0009: Data retention and privacy

Status: accepted (2026-06)

## Context

Until the summer of 2026 nobody had written down how long anything in the warehouse lives, or what in it
is about a person. Three things made that untenable in the same month:

- Siskin moved us to its standard plan, which keeps 35 days of event files in our landing (ADR 0007). For
  the first time, a vendor's files were no longer the copy of record for some of our history: production's
  warehouse was.
- A customer asked what we hold about its users and for how long. The honest answer took two days and
  three people, because user emails were read in staging, carried into two product tables and copied into
  an ad hoc CSV someone had left in the lake.
- The lake held every file every deploy had ever written, including exports for tools we no longer fed,
  and nobody could say which of them a reader still used.

This ADR states what is kept, where, for how long, and what about people the warehouse may carry.

## Decision

### What is kept, and who keeps it

| What | Where | Kept | Copy of record |
|---|---|---|---|
| Vendors' files | `DH_DROPS_ROOT` (`<vendor>/<feed>/dt=YYYY-MM-DD/`) | Siskin's events: 35 days in the landing. Tallybird, Rookbook and Plover: every file, as delivered | the vendor's files, for what is still in them |
| Finance's close | `DH_CLOSE_ROOT` | every signed file, for good (docs/vendors/finance-close.md) | finance |
| Production's warehouse | `DH_PROD_WAREHOUSE` | tables: rebuilt by every nightly run. Incremental facts: every row, for good. `ops`: every run and every release step, for good | the warehouse, for fact rows older than their landing window |
| Stored test failures | schema `audit` | replaced each time the test runs (ADR 0014) | none: derived |
| Exports | `DH_LAKE_ROOT` | rewritten by every deploy; the change that retires a spec deletes the files it wrote (`dh deploy` replaces files, it never cleans up) | the spec (`exports/<name>.yml`) |
| Working copies | `warehouse/`, `.dh/`, `.lake/`, `.sandbox/` | for the length of a piece of work; git-ignored | none |

- **A fact row that only the warehouse holds is never deleted.** It changes only through a release step
  (ADR 0008), and only to correct it. A cleanup, a re-key or a rebuild that would drop such rows does not
  ship, whatever it fixes (ADR 0007). Rows inside the landing window can be re-derived from files; rows
  outside it cannot, and the warehouse is the only place they exist.
- **The ledgers are kept for good.** `ops.runs` and `ops.releases` are how anyone learns what production
  did and when. Nothing prunes them, and no release step edits them.
- **Derived things are not kept.** Tables, views, `audit` and the lake are rebuilt from what is kept. Nobody
  backs them up, and nothing may treat them as the only copy of anything.
- **Working copies are throwaway.** A copy of production's warehouse in `.sandbox/` is production's data:
  it is made for a rehearsal and deleted when the rehearsal is done (docs/runbooks/cost.md). It never
  leaves the host and is never attached to a ticket or a chat.

### What about people the warehouse may carry

The warehouse is about accounts, not people. A few vendor columns are about people, and each has one
place it may go.

| Column | Vendor | Where it may go |
|---|---|---|
| `user_email` | Siskin | staging only (`stg_siskin__events`), where it marks our staff and Siskin's monitors (`is_staff`, `is_monitor`). No table, mart or export carries it |
| `user_id` | Siskin | the product fact and product analytics (ADR 0012). It is Siskin's pseudonymous id: we never join it to a name or an email |
| `owner_email` | Rookbook | the account history and every model that reports an account's owner (sales, customer health, receivables, the collections worklist). It is a colleague's work address, not a customer's |
| `assignee` | Plover | support's models: the agent holding a ticket. A colleague, as above |
| `name`, `domain`, `country` | Rookbook, Tallybird | the customer company's: company data, which accounts' models carry (`dim_accounts` has the CRM's `domain`; no mart or export reads it) |

- **A new column about a person** is declared in its source with what it is (docs/runbooks/new-vendor-feed.md)
  and goes no further than staging until this table says where it may go. Adding a row to this table is a
  change to this ADR.
- **No export carries a customer's personal data.** Files leave the warehouse for our own tools
  (ADR 0013). A spec that would send `user_email`, or any column this table keeps in staging, does not ship.
- **Our own staff's activity** is flagged, not removed: staging marks it and the metrics leave it out
  (conventions C7, docs/metrics/definitions.md). Product analytics may show it to product engineering,
  flagged as ours.

### Requests to forget a person

- A request from a customer to remove one of its users is a release step (ADR 0008) that replaces the
  user's `user_id` in the stored rows with a placeholder and changes nothing else: the events stay, so every
  count the warehouse ever reported stays as it was. Siskin is asked to do the same in its own files; what
  it does there is its business, and the warehouse's rows are ours.
- Finance's signed files are never changed for such a request. They hold accounts, not people.

## Consequences

- "How long do we keep X" has one answer per row of the first table, and "who is in the warehouse" one per
  row of the second.
- A change that moves a column about a person past staging, or adds one, is reviewed as a change to this
  ADR. ducklint does not check it; review does.
- The retention rule for facts (ADR 0007) is the same rule seen from the other side: the backfill's guard
  refuses to splice a partition that lost rows, because those rows exist nowhere else.
- Costs follow: production's warehouse only grows, by the facts' rows. How big it is and what that costs is
  docs/runbooks/cost.md.
