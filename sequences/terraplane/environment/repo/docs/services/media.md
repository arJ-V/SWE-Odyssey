# Service: media

| | |
|---|---|
| Owner | `team-content` (catalog: `catalog/services.yaml`) |
| Tier | 2: a broken image is visible but costs no money directly |
| Environments | dev, prod |
| Stacks | `stacks/dev/media/`, `stacks/prod/media/` (one `main.tf`, settings in `stack.yaml`) |
| Reads | nothing of another stack |
| Read by | nothing in this repository; the CDN and applications read its outputs at deploy time |
| On-call rules | `docs/runbooks/service-media.md` |

Media stores what merchants upload (product photos, videos, size charts) and makes the renditions
shoppers are served: resized and re-encoded images, video in two bit-rates, a poster frame. Merchants
upload through the merchant portal, which writes originals with a pre-signed URL the portal's own role
signs; the processor turns originals into renditions; the delivery role serves them to the CDN.

## What the stack owns

| Module call | Module | Resource | Name |
|---|---|---|---|
| `assets` | `bucket/v2.0` | S3 bucket with its versioning, encryption, public access block and lifecycle | `tp-<env>-media-assets-<account id>` |
| `asset_index` | `table/v2.0` | DynamoDB table, key `asset_id` (S) | `tp-<env>-media-asset-index` |
| `asset_events` | `topic/v2.1` | SNS topic, classed `internal` | `tp-<env>-media-asset-events` |
| `profiles` | `param/v2.0` | SSM parameter | `/tp/<env>/media/rendition-profiles` |
| `asset_notifications` | `bucket-notification/v1.0` | the assets bucket's notification configuration (to EventBridge) | |
| `processor` | `role/v2.0` | IAM role, policies `assets`, `index` | `tp-<env>-media-processor` |
| `delivery` | `role/v2.0` | IAM role, policy `serve` | `tp-<env>-media-delivery` |
| `trigger` | `role/v2.0` | IAM role, policy `run` | `tp-<env>-media-trigger` |
| `release` | `role/v2.0` | IAM role, policy `profiles` | `tp-<env>-media-release` |

### Data

- **assets** (bucket): two prefixes.
  - `originals/<merchant id>/<asset id>`: exactly what the merchant uploaded. Never modified by media;
    a merchant replacing a photo uploads a new asset.
  - `renditions/<asset id>/<profile>.<ext>`: what the processor made from the original under each
    profile of the current profile set. Always reproducible from the original, so losing a rendition
    is an inconvenience and losing an original is an incident.
  Merchant content, not personal data; a takedown request (copyright, a merchant leaving) removes both
  prefixes of the asset (`docs/runbooks/service-media.md`).
- **asset-index** (table): one item per asset: `merchant_id`, `content_type`, `original_key`,
  `original_sha256`, `bytes`, and a `renditions` map from profile to key, size and state (`pending`,
  `ready`, `failed`). The CDN's origin function looks an asset up here before it reads the bucket.

### Data classes

| Store | Class | Why |
|---|---|---|
| assets bucket | merchant content (public once published) | originals may be unpublished drafts |
| `asset-index` | internal | keys, checksums, states |
| `rendition-profiles` | internal | a name |
| `asset-events` | internal | asset ids and rendition states (the `data-class` tag on the topic) |

### The rendition profile parameter

`/tp/<env>/media/rendition-profiles` names the profile set the processor applies, as built into the
processor's image. Media's release job writes it when an image with a new profile set ships; the
stack creates the parameter and leaves the value alone (`param/v2.0`). A new profile set does not
re-render existing assets by itself: the backfill is a separate job run by team-content.

### The asset-events topic

Published when every rendition of an asset is `ready`, or when one has `failed` three times. The
merchant portal subscribes (outside this repository, through its own queue) to show merchants their
upload state.

## Access

| Role | May | On |
|---|---|---|
| `processor` | get, put, delete objects and object versions | `assets` (every key) |
| `processor` | list objects and versions | `assets` |
| `processor` | get, put, update | `asset-index` |
| `processor` | publish | `asset-events` |
| `processor` | read the parameter | `rendition-profiles` |
| `delivery` | get objects | `assets` (every key) |
| `delivery` | get | `asset-index` |
| `trigger` | start a task of the processor's task definition | `tp-<env>-media-processor` (any revision) |
| `trigger` | pass the processor role to that task | `tp-<env>-media-processor` (the role) |
| `release` | read and write the parameter | `rendition-profiles` |

`release` touches only the parameter, and `trigger` only starts processor tasks: EventBridge assumes it
when the processor's rule matches, and it may pass exactly one role, the processor's (named, never a
pattern: the gate's `IAM-002`). Both of the other roles use the bucket: the processor reads originals and writes renditions, the delivery role
reads both. Whatever changes about how the bucket's objects are encrypted or who may read them, both
roles must keep doing exactly that. The processor runs as an ECS task (`ecs-tasks.amazonaws.com`);
delivery is a Lambda function at the CDN's edge, so it trusts both `lambda.amazonaws.com` and
`edgelambda.amazonaws.com`.

The processor image also runs takedowns (`docs/runbooks/service-media.md`), which is why its delete
grant covers originals and object versions as well as renditions: S3 grants are by key pattern, and
the two prefixes share the bucket. Moving takedowns to a role of their own, and narrowing the
processor's delete to `renditions/*`, is on team-content's list for the next change to the
processor's policy.

## Settings

| Setting | dev | prod | Read by |
|---|---|---|---|
| `assets_versioning` | `false` | `true` | `module.assets` (`versioning`) |
| `assets_expire_days` | `14` | `null` (kept) | `module.assets` (`expire_days`) |

Dev keeps uploads two weeks: dev assets are test fixtures and the merchant portal's dev environment
re-uploads them on demand. Prod keeps every object until it is deleted, and keeps the previous version
of an overwritten or deleted object, so a takedown that removed the wrong asset can be reversed.

## How an upload becomes renditions

Until `bucket-notification/v1.0` existed the merchant portal started the processor after each upload;
it no longer does. The bucket's notification configuration is this stack's (one per bucket): a new
destination for the bucket's events is added to `asset_notifications`, or as another EventBridge rule,
never in the console.

1. The merchant portal writes the original with a pre-signed PUT and records the asset in the index
   (`renditions` all `pending`).
2. The bucket sends the `Object Created` event to EventBridge (`asset_notifications`). The processor's
   rule, part of the processor's deployment outside this repository, matches keys under `originals/`
   and starts a processor task for the asset as the `trigger` role. Writes under `renditions/` match
   no rule, so the processor's own writes start nothing.
3. The processor reads the original, writes one rendition per profile, updates the index entry per
   rendition, and publishes `ready` or `failed` on `asset-events`.
4. The CDN's origin function reads the index and serves `renditions/<asset id>/<profile>.<ext>`
   through the delivery role.

## Profile sets and backfills

A profile set is a named list of renditions (for example a thumbnail, two product-page sizes in two
formats, and for video two bit-rates and a poster frame). A new set ships inside a new processor
image, and media's release job writes its name to the parameter once the image is deployed. New
uploads get the new set at once; existing assets keep the renditions they have until the backfill
re-processes them, in pages of the index, at a rate the processor's cluster can take alongside new
uploads. The backfill overwrites renditions in place (same keys), which in prod's versioned bucket
leaves the previous renditions as non-current versions; the backfill's cleanup step removes
non-current rendition versions after a week, and never touches `originals/`.

## Cost and capacity

Storage is media's cost: originals dominate (videos especially), renditions add roughly a third. Prod
keeps everything; dev expires everything after two weeks. The index takes a write per rendition and a
read per CDN cache miss, so on-demand billing follows the CDN's miss rate, not page views. The topic
carries one message per processed asset.

## Changing the stack

- **The bucket's name is permanent**: renaming a bucket is a new bucket, and the CDN's origin, the
  portal's pre-signed URLs and every rendition key in the index point at this one.
- **Turning prod's versioning off** plans a delete of the bucket's versioning resource, which the
  no-destroy gate refuses (ADR 0003). Takedowns depend on versioning to be reversible.
- **Expiry in prod** is not set and should not be: an expiry would remove originals merchants still
  sell with. Renditions are cheap to remake; a lifecycle rule for them alone needs prefix filters the
  bucket module does not have.
- **A new reader** (search's image similarity job, for example) gets its own role in media's stack
  with `s3:GetObject` on the bucket, and goes on the access list above.

## History

- Images used to be stored in the merchant portal's bucket with renditions made on the fly by the
  CDN function; cold renditions timed out on large originals. Precomputed renditions and the index
  came with media's own service.
- Video was added a year later, with the processor moving from Lambda to ECS tasks for the longer
  encodes.
