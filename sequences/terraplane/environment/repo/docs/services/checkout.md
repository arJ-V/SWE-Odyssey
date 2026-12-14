# Service: checkout

| | |
|---|---|
| Owner | `team-commerce` (catalog: `catalog/services.yaml`) |
| Tier | 1: orders and receipts are money and legal records |
| Environments | dev, prod |
| Stacks | `stacks/dev/checkout/`, `stacks/prod/checkout/` (one `main.tf`, settings in `stack.yaml`) |
| Reads | `<env>/pricing` (prices, promotions, the rule-set parameter), through `modules/remote/v1.0` |
| Read by | nothing in this repository; applications read its outputs at deploy time |
| On-call rules | `docs/runbooks/service-checkout.md` |

Checkout turns a cart into an order and a paid order into a receipt. It quotes every line from
pricing's tables at the moment the customer checks out, records the quote on the order, hands the
payment to payments, and renders the receipt once payments confirms. It owns carts, orders and
receipts; it does not own prices (pricing), money movements (payments) or the customer's account
(identity).

## What the stack owns

| Module call | Module | Resource | Name |
|---|---|---|---|
| `pricing` | `remote/v1.0` | (a read of `<env>/pricing`'s outputs) | n/a |
| `carts` | `table/v2.0` | DynamoDB table, key `cart_id` (S) | `tp-<env>-checkout-carts` |
| `orders` | `table/v2.0` | DynamoDB table, key `order_id` (S) + `revision` (N) | `tp-<env>-checkout-orders` |
| `idempotency` | `table/v2.0` | DynamoDB table, key `idempotency_key` (S) | `tp-<env>-checkout-idempotency` |
| `receipts` | `bucket/v2.0` | S3 bucket with its versioning, encryption, public access block and lifecycle | `tp-<env>-checkout-receipts-<account id>` |
| `order_events` | `topic/v2.1` | SNS topic, classed `confidential` (encrypted) | `tp-<env>-checkout-order-events` |
| `api` | `role/v2.0` | IAM role, policies `orders`, `pricing` | `tp-<env>-checkout-api` |
| `receipt_renderer` | `role/v2.0` | IAM role, policy `receipts` | `tp-<env>-checkout-receipt-renderer` |
| `support` | `role/v2.0` | IAM role, policy `lookup` | `tp-<env>-checkout-support` |

### Data

- **carts**: one item per open cart: lines (`sku`, `quantity`), `currency`, `account_id` when the
  shopper is signed in, `updated_at`. A cart is deleted when it becomes an order; abandoned carts are
  swept by the API after 30 days.
- **orders**: one item per order and revision. Revision 1 is the order as placed: every line with
  the price quoted (amount, `list_id` and `effective_from` from pricing's item), the promotion versions
  applied, taxes, total and the payment reference. A refund or a cancellation writes a new revision; a
  revision is never edited. The API may put and read orders but has no update or delete on the table,
  which is how "never edited" is enforced.
- **idempotency**: one item per order submission attempt, keyed by the idempotency key the client
  sends: the order id it produced and the time. A retried submission (a mobile client on a bad
  connection, a double click) finds the item and returns the same order instead of placing, and
  charging, a second one. The API sweeps items older than 48 hours.
- **receipts**: one PDF and one JSON document per paid order and revision, under
  `receipts/<yyyy>/<mm>/<order id>-<revision>.{pdf,json}`. A receipt is a document the customer was
  given, so it is kept for finance's retention period for such documents (`receipts_expire_days` in
  prod's `stack.yaml`) and, in prod, versioned: a receipt re-rendered after a template fix keeps the
  version the customer downloaded. Contains personal data (name and billing address as printed).

### Data classes

| Store | Class | Why |
|---|---|---|
| `orders`, receipts | confidential | personal and financial: names, addresses, amounts paid; legal records |
| `carts` | confidential | personal (pseudonymous): tied to an account when signed in |
| `order-events` (topic) | confidential | an event names the order, the account and the amounts |
| `idempotency` | internal | keys and order ids only |

### The receipts bucket

The bucket comes from `bucket/v2.0`: private (a public access block on all four settings), default
encryption as the module version sets it, an always-managed lifecycle configuration that aborts
incomplete multipart uploads after 7 days and, with `expire_days` set, expires objects. Only
`tp-<env>-checkout-receipt-renderer` reads or writes it:

- it **writes** a receipt when an order revision is paid or refunded (`s3:PutObject`), and
- it **reads** one back when the customer downloads a receipt again (`s3:GetObject`).

Any change to how the bucket's objects are encrypted has to keep that role able to do both; a role
that can no longer read a receipt it wrote shows up as failed downloads, not as a failed apply.

### The order-events topic

One message per order revision: `placed`, `paid`, `refunded`, `cancelled`, with the order id and
revision, never the lines or the customer. Consumers subscribe their own queues in their own stacks
and read the order with their own grant, if they have one; at present none is granted in this
repository.

## An order, end to end

1. The shopper's cart lives in `carts`; every view of the cart quotes every line from pricing's
   tables (`docs/services/pricing.md`, "How a quote is computed").
2. On "place order" the client sends an idempotency key. The API writes it to `idempotency`
   conditionally (only if absent); if it was present, the API returns the order recorded there and
   stops.
3. The API quotes the cart one last time and writes revision 1 of the order with every priced line,
   the promotion versions applied, the rule-set version used, taxes and total, `state = placed`, and
   records the order id on the idempotency item. It deletes the cart and publishes `placed`.
4. Payments takes the payment (its own service and stack). On confirmation the API writes revision 2,
   `state = paid`, and publishes `paid`.
5. The receipt renderer, started for every `paid` and `refunded` revision, reads the order and writes
   the receipt's PDF and JSON to the receipts bucket.
6. A refund or a cancellation is a later revision written the same way; a refund gets its own
   receipt.

No step updates an earlier revision. An order's history is its revisions, read in order.

## The read of pricing

```hcl
module "pricing" {
  source = "../../../modules/remote/v1.0"
  stack  = "${var.env}/pricing"
}
```

The API role's `pricing` policy is built from three of pricing's outputs: `prices_table_arn`,
`promotions_table_arn` and `rules_parameter_arn`. `stack.yaml` lists `<env>/pricing` under `after`.

Checkout never copies a price into its own tables except onto an order, as the quote the customer
accepted. That is deliberate: a cart shows the current price on every read, and an order shows the
price that was charged. A reader that wants "the price of this order" reads the order; a reader that
wants "the price of this SKU" reads pricing.

## Access

| Role | May | On |
|---|---|---|
| `api` | get, put, update, delete | `carts` |
| `api` | get, query, put | `orders` |
| `api` | get, put, delete | `idempotency` |
| `api` | publish | `order-events` |
| `api` | get, batch get, query | pricing's `prices` and `promotions` (this environment's) |
| `api` | read the parameter | pricing's `rules-version` |
| `receipt_renderer` | get, put objects | `receipts` (every key) |
| `receipt_renderer` | get, query | `orders` |
| `support` | get, query | `orders`, `carts` |

## Settings

| Setting | dev | prod | Read by |
|---|---|---|---|
| `receipts_versioning` | `false` | `true` | `module.receipts` (`versioning`) |
| `receipts_expire_days` | `30` | `3653` | `module.receipts` (`expire_days`) |

Dev keeps receipts a month: they are test documents and nobody downloads them twice. Prod keeps them
ten years, the longest retention any market we sell in asks of a document given to a customer.

## Changing the stack

- **The orders table's key is permanent.** Orders are a legal record; the no-destroy gate refuses the
  replacement a key change would plan in prod (ADR 0003), and there is no waiver for it.
- **Shortening receipts' retention** is a change finance signs off in the review, and is applied dev
  first like any other. Lengthening it needs no sign-off.
- **Turning versioning off in prod** is refused in review, and the gate agrees: with `versioning =
  false` the bucket module drops its versioning resource, a planned delete the no-destroy gate refuses
  without a waiver (ADR 0003).
- **A new reader of receipts** gets its own role with `s3:GetObject` on the bucket, in checkout's
  stack, and goes on the list above. It does not get the renderer's role, and the support role is not
  widened to cover it.
- **A new reader of pricing** is a change to checkout's `main.tf` alone if pricing already exports it.

## Cost and capacity

On-demand tables: `carts` is the busiest (a write per cart change), `orders` and `idempotency` take a
few writes per order. The receipts bucket grows by two small objects per paid or refunded revision and
is kept ten years in prod, which makes it checkout's only cost that only ever grows; a receipt is a
few tens of kilobytes. The topic carries one message per revision.

## History

- Checkout's quote used to call the pricing engine over HTTP; during a pricing deploy, checkouts
  failed. Reading pricing's tables directly (with the engine's rule set) removed that coupling, and is
  why checkout's API role is granted pricing's tables.
- Receipts were e-mailed only, until customers asked to download them again; the bucket and the
  renderer role came with that change.
