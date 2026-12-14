# ADR 0016: search is an index derived from the catalog, fed by the catalog's stream

Status: accepted

## Context

Customers find assets by name and by what they put in their metadata. The portal's listings
(`GET /assets` on the PortalAPI) filter and sort a tenant's partition of `assets`, which is right
for browsing and wrong for words: DynamoDB cannot look for a word inside an attribute without
reading every item, and a tenant's library is read 1 MB at a time.

A search index has to be kept in step with a catalog that several functions write, by state
changes (`transition()`) and by attribute writes (`set_rendition()`, release steps), with messages
delivered at least once. Two earlier attempts went wrong in instructive ways. An index written by
the functions that change records, next to each write, was forgotten by the next function that
wrote one. An indexer that copied each record into its own item stopped the first time a client
sent a few hundred kilobytes of metadata: the copy, with the index's own attributes, no longer fit
in an item, every retry failed the same way, and nothing behind that record was indexed again.

## Decision

**The index follows the catalog's stream.** The `assets` table has a DynamoDB stream
of keys only (`KEYS_ONLY`); the function `mv-indexer` consumes it (deploy/components/indexer.py,
deploy/components/_assets_stream.py). No writer of the catalog knows the index exists, so a new
writer cannot forget it.

**A change names an asset; the record decides.** For the assets in a batch the indexer reads the
records as they are now (consistent reads) and makes the index agree with them
(services/indexer/indexing.py). The stream carries no images, so a change is a few hundred bytes
however large the record, and a batch of 100 is one invocation. Order, duplicates and retries do
not matter: whatever arrives, the index ends up saying what the record says. A batch is handled a
tenant at a time with batched reads and writes, so that a release step that changes every record
costs the indexer a few calls per hundred records.

**One table, `search_index`, one document per asset** (common/search_index.py), in the tenant's
partition (`doc#<asset>`): what a result shows, and the terms the asset is found by, each with its
weight. A search reads the tenant's documents (at most 20,000) and matches and ranks them in the
function. There are no postings (an item per term and asset): they would let a search read less,
at the price of an item write per term of every asset that changes, and a release step that
touches every record of the library would then write tens of thousands of items into the same
database, in the same minutes, as the step itself. Libraries of today's size are read in a page
or a few. When a tenant's documents no longer are, postings are added beside the documents (the
`entry` prefix leaves room for them) and this decision is revisited.

**Bounded per asset, whatever the record holds** (services/indexer/terms.py). An asset is indexed
under at most 200 terms (`MAX_TERMS`), taken from its file name first, then its metadata values in
key order, then metadata keys, then its types; at most 4096 characters of any one value are read,
and at most 64 metadata entries. What did not fit is left out and the document says `truncated`.
The document copies no metadata. An asset's document is a few kilobytes however large its record
is, so a record DynamoDB accepted is a record the indexer can index.

**What search shows.** Every asset the portal shows: every state but `deleted`
(services/indexer/documents.py, `HIDDEN`). An asset that is deleted leaves the index when its
record changes to `deleted`; one that is restored comes back, rebuilt from its record. A record
that is removed altogether leaves the index on the stream's `REMOVE`. Rendition kinds in a result
and the `has` filter come from the profiles (`profiles.load_all()`) and the record's catalog fields,
never from a list in the indexer (ADR 0001).

**Tenancy.** Every item is in its tenant's partition; a query reads one partition. Operator
actions take one tenant per call.

## Consequences

- The index lags the catalog by the stream's delay, usually a second or two. A client that
  uploads and searches at once may not find its upload yet; the portal's listings read the
  catalog and are current.
- A change to a record that leaves the index's view of it unchanged (sizes, keys, bookkeeping)
  costs its share of two batched reads and writes nothing.
- A search costs a read of the tenant's documents. A tenant with more than 20,000 is answered from
  the first 20,000 with `complete: false`; the `stats` action says whether a tenant is past it.
- The deploy creates the table and attaches the consumer; it never writes the index. An
  environment that has records from before search was deployed has them indexed as each record
  changes, or at once with the `reindex` action, tenant by tenant (docs/runbooks/search.md).
- Records that the stream delivered and the indexer could not handle after its retries are not
  indexed until they change again; the `check` action finds them and `reindex` repairs them.
- The stream was built for two consumers, `mv-indexer` and `mv-edge` (ADR 0017), which is what
  DynamoDB advises a stream's shards to carry. ADR 0019 adds a third, `mv-webhooks`, and says why
  and what it costs; a fourth reads from one of them, or the stream moves to Kinesis. The view type is set once
  (deploy/components/_assets_stream.py) and the deploy stops rather than change it, because a
  changed view type is a new stream that every consumer must move to in the same change.

## Enforcement

Review, and the tests in `tests/indexer/`: caps hold for a record of 300 KB of metadata; the
function names no rendition kind; deleted assets leave and restored ones return; the role reads
the catalog and writes only the index.
