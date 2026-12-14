# ADR 0012: Entities, accounts and erasure

Status: accepted (2026-01)

## Context

A customer id is a *profile*. Account owners have ids `c_NNNNNN`. A family plan lets an owner add
member profiles, and each member profile orders, browses and is refunded on its own. The store
computes features per profile (`registry/entities.yaml`): a member's refund rate is the member's,
not the account's.

Some readers want *accounts* instead: the nightly CSV export wrote one row per account with the
plain counts of its members added to the owner's row (ADR 0008), and customer care calls accounts,
not profiles. Each of them found an account the same way, by cutting a member id at its colon. That
was right as long as a member id named the plan the member was on. It no longer is:

- the accounts service mints a member's id from the owner it creates the profile for,
  `<owner>:<n>`, and never changes it;
- since the family-plan release, an owner can hand a member profile to another owner's plan (a
  grown-up child joins a partner's plan; a household splits). The profile moves with its history
  and keeps its id;
- a member can leave a plan and keep the profile as an account of its own, again under the same id.

So the part of an id before the colon is where a profile *started*. The accounts service lands its
membership changes as an event source like the others; until now nothing in the store read them.

Separately, the privacy team's erasure requests ("delete everything you hold about this customer")
were done by hand: delete the customer's keys with a `SCAN` pattern built from the id, delete rows in
DuckDB, and forget the landing area and the nightly files. A pattern built from an owner's id also
matches its members' keys (`c_000123*` matches `c_000123:2`), and an id holding `*`, `?` or `[` (ids
may hold any character, ADR 0003) makes the pattern match other customers' keys and miss its own.

## Decision

### The accounts source

- `accounts` is a landing source (ADR 0005, `featurely/landing.py`), contract
  `docs/contracts/accounts.yaml`, owned by the identity team. Events: `member_added`,
  `member_removed`, `member_moved`. `customer_id` is the member profile, `owner_id` the owner whose
  plan the change names: the plan the profile joins (added, moved) or leaves (removed).
- Ingest takes it like any source: `raw.events` has an `owner_id` column (NULL for every other
  source). `stg.accounts` (`featurely/offline/staging.sql`) is the staging view, without test
  accounts. No feature reads it, and no `known_accounts` relation exists: features stay per profile.

### The directory

`featurely.entities` folds the changes into a directory. `Directory.owner_of(profile)` is the owner
of the account the profile is on:

- after a change, the plan the latest change put it on, or the profile itself once removed;
- with no change at all, the owner its id was minted for (`<owner>:<n>`), or the profile itself.
  Profiles created before the accounts service began landing its events have no change, nor does a
  store without the source (the unit tests' fixtures, a scratch landing area), and most profiles
  never move.

Rules:

- **Known at t.** A directory made at t applies the changes whose batch landed before t and that
  happened before t (ADR 0002). `entities.load(cfg)` is made at the house clock, so a nightly job
  folds by the accounts as the store knew them when it ran.
- **Order.** Changes apply in the order they happened (event time, then event id), never in
  landing order: a batch can land days after the changes it carries. A change delivered twice
  applies once.
- **The service is the source of truth.** A change that does not fit what the directory holds (a
  removal from a plan the profile is not on) is recorded in `Directory.anomalies` and applied: the
  latest word wins.
- **Readers that present accounts fold with the directory**: `Directory.accounts(profiles)` groups
  profiles by account, and an account whose owner has no values of its own is still an account.
  `entities.fold(values, plans, rules)` makes the rows, with a rule the reader names for each ref
  (`sum` for counts and money, `owner` for averages and ratios, `min`, `max`, `any` for flags); there
  is no default rule, because a wrong one is silent. No code outside `featurely/entities/ids.py`
  reads structure into an id; everywhere else ids stay opaque (ADR 0003).
- **Features never fold.** A member's features are its own wherever it moves; training sets and
  serving are per profile. Folding is a presentation of accounts, done by the reader that wants
  them, at the moment it runs.
- The online store holds no accounts. The directory is read from the offline store, read-only and
  briefly; readers run after the offline job (`deploy/schedule.yaml`).

### Erasure

`featurely.entities.erasure` and `tools/erase_customer.py` remove one customer's data, for one
privacy request (`PRIV-NNNN`):

- **One id, exactly.** Erasing an owner leaves its members alone and the other way round: they are
  different people, and the privacy team files one request per person. A membership change of a
  member names its owner (`owner_id`); it is the member's record and stays when the owner is erased.
- **Order: landing, offline, online, files, log.** The landing area goes first, so that nothing
  computed from it can bring the customer back. Ingest takes only batches it has not taken, a
  restatement reads `raw.events`, and a streaming rebuild or a key-format migration replays what
  has landed (ADR 0007).
- **Landing.** Batch files are rewritten without the customer's events, every other line byte for
  byte. This is the one exception to "batches are immutable" (ADR 0005), and it leaves a trace: a
  tombstone line per rewritten batch in the source's `erasures.jsonl`, naming the request, never
  the id. Manifest lines keep the producer's `events` count.
- **Offline.** The customer's `raw.events` rows and its row in every run of every version, retired
  ones included (`snap.*`); each touched run's `meta.runs.rows` follows. Runs are not recomputed:
  everyone else's values in them stand, and so does their definition hash.
- **Online.** By the key encoder's rules only (`featurely/online/keys.py`):
  - the keys the encoder builds for the customer in every view of the entity, for every version
    the registry has;
  - any other key of those views that `SCAN` finds with a pattern from `keys.view_patterns`,
    narrowed by the **glob-escaped** id;
  - every candidate is kept only when `decode_key` attributes it to the customer, exactly.

  A key built for the customer that `decode_key` gives to someone else is reported and left alone.
  A store whose recorded `KEY_FORMAT` differs from the code's is refused: deploy first.
- **Files.** The customer's lines in `exports/`, `scores/`, `reports/`, `labels/` and `train/` (any
  CSV, JSON-lines or Parquet file with a `customer_id` column), every other line kept as it is.
- **Log.** `$FEATURELY_HOME/erasures/log.jsonl`: the request, a salted digest of the id (so that a
  later `--verify` can name the request), when, what was removed, and what remains. Never the id.
- **Verify.** `--verify` surveys every store for the id and exits 1 if anything holds it.

## Consequences

- Account views change the night after a move: the export and customer care's reports fold by the
  accounts as known when they run, and a member's past values move with it. Scores and reports
  written before the move are not rewritten.
- A member id says nothing reliable about the account: code that needs the account asks the
  directory. Code that cuts ids at the colon gets moved and removed members wrong.
- Erasure depends on the encoder and on `decode_key` being exact for every id. A key-layout change
  (a new `KEY_FORMAT`) that lets two ids share a key, or `decode_key` give one id's key to another,
  breaks erasure too: it would take the other customer's data. The golden vectors' probe ids
  (H3-vectors, H3-distinct) are the guard.
- Erasure rewrites files that teams diff night against night (reports) and reproduce (saved
  datasets whose label file held the customer no longer reproduce their content hash; the erasure
  names them, ADR 0010).
- What has not landed cannot be erased: a producer that has not processed the request lands the
  customer's events again. The runbook asks for the producers' confirmation first and a `--verify`
  after the next night.
