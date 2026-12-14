# Service: search

| | |
|---|---|
| Owner | `team-discovery` (catalog: `catalog/services.yaml`) |
| Tier | 2: search that is stale for an hour costs conversions, not money already taken |
| Environments | dev, prod |
| Stacks | `stacks/dev/search/`, `stacks/prod/search/` |
| Reads | nothing of another stack |
| Read by | nothing in this repository; the indexers' pipelines read the outputs at deploy time |
| On-call rules | team-discovery's own runbook (outside this repository); this page for the infrastructure |

Search keeps the product catalog's search index current. When merchandising changes a product, the
catalog service enqueues a reindex job; search's indexers rebuild the product's documents and write
them to the search cluster. Every night the indexers snapshot the index to a bucket, so a broken index
can be restored without a full rebuild, which takes most of a day.

The search cluster itself is a managed service outside this repository. This repository owns the queue
the jobs go through and the bucket the snapshots go to.

## What the stack owns

| Module call | Module | Resource |
|---|---|---|
| `reindex` | `queue/v1.2` | SQS queue of reindex jobs, no dead-letter queue |
| `snapshots` | `bucket/v1.4` | S3 bucket of index snapshots, versioned, with an expiry rule |

Both stacks predate the v2 modules (ADR 0007) and the settings convention of ADR 0004: the queue's visibility
timeout and the snapshots' expiry are written in each environment's `main.tf`, which
therefore differs between dev and prod (`bin/planectl env diff dev prod`). The v1 bucket keeps
versioning, encryption and expiry on the bucket resource itself; the v2 bucket module manages them as
separate resources (ADR 0007). Tags come from the context module in both stacks.

### Data

- **reindex**: one message per product or category to rebuild, carrying ids only. Jobs are idempotent:
  a product indexed twice is indexed once. A job the indexer cannot process is retried until the
  queue's retention ends; with no dead-letter queue, on-call watches the age of the oldest job.
- **snapshots**: one snapshot per night, a set of objects under a dated prefix, as the cluster's
  snapshot tooling writes them. Restores read a whole snapshot. Versioning keeps an overwritten snapshot
  object recoverable until the expiry removes it.

### Data classes

| Store | Class | Why |
|---|---|---|
| `reindex` | internal | ids of our own products |
| `snapshots` | internal | the index holds the public catalog plus internal ranking signals |

## Interfaces

| Output | Read by | What for |
|---|---|---|
| `reindex_queue_url` | the indexers' and the catalog service's pipelines | where jobs are sent and received |
| `snapshots_bucket` | the indexers' pipeline | where snapshots are written and restored from |

No stack reads search's outputs.

## Access

Search's stacks create no roles. The indexers' role and the catalog service's permission to send jobs are
made by their own pipelines, outside this repository.

## Changing the stack

- **Moving off the v1 family** is planned with team-platform (ADR 0013). Each move must keep the queue
  and the bucket: a replaced queue loses its jobs, and a replaced bucket fails half way because it is not
  empty (ADR 0003). Prod is protected; dev is not, and dev is applied first.
- **The queue's visibility timeout must stay above the indexer's longest job**, or a slow job is taken by
  a second indexer and indexed twice. That is harmless for correctness and doubles the cluster's load.
- **The expiry decides how far back a restore can go.** Shortening it in prod is reviewed with
  team-discovery's lead.
- **Plans of both stacks are read** before any apply. An unexpected change to the queue or the bucket
  stops the change until it is explained (`docs/runbooks/reviews.md`).

## Cost and capacity

The snapshots dominate: versioned objects, several hundred gigabytes a night in prod, kept until expiry.
The queue carries tens of thousands of jobs a day, in bursts when merchandising imports a catalog.

## History

- The reindex queue replaced a nightly full rebuild; the snapshots made the rebuild an exception.
