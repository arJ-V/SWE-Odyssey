# Runbook: checkout

Last reviewed: 2026-11

For on-call of `team-commerce` and for anyone changing `stacks/<env>/checkout/`. What the service owns:
`docs/services/checkout.md`. How applies work: `docs/runbooks/apply.md`.

## Rules

1. **Orders are written once.** The API may put and read orders, never update or delete them; a
   refund or a cancellation is a new revision. Do not widen the API's `orders` grant to fix a bug: an
   order that needs correcting gets a correcting revision, with a reason, written by the API.
2. **Receipts are documents a customer was given.** In prod they are versioned and kept for
   `receipts_expire_days`; neither is changed without finance's sign-off in the review. Nobody
   deletes or overwrites a receipt by hand. A receipt with a template error is re-rendered as a new
   version by the renderer; the old version stays.
3. **One role touches the receipts bucket.** `tp-<env>-checkout-receipt-renderer` reads and writes
   it; no other role in any stack is granted it. The support role (`tp-<env>-checkout-support`) reads
   orders and carts, not receipts: support re-sends a receipt through the API. A tool that must read
   receipts directly gets its own read-only role in checkout's stack, and the change is reviewed as a
   grant on the bucket. Whatever changes about how the bucket is encrypted or
   accessed, the renderer must keep both reading and writing every receipt, the old ones included.
4. **Checkout reads pricing; it does not own a price.** The API's `pricing` policy is built from
   pricing's outputs (`module.pricing.outputs.*`); `stack.yaml` lists `<env>/pricing` under `after`.
   Never write a pricing ARN as a literal in checkout's code or settings.
5. **Same environment, always.** Dev checkout quotes from dev pricing. The remote read names
   `${var.env}/pricing`, and `after` names the same stack.
6. **Tables and the bucket are not replaced.** The orders table and the receipts bucket are legal
   records; a plan that replaces either is refused by prod's no-destroy gate, and checkout does not
   ask for waivers on them. Carts may be lost without harm, but replacing the carts table empties
   every open cart: that is an announced maintenance, not a deploy.
7. **Dev first, then prod, one `main.tf`.** Values that differ live in `stack.yaml` settings.
8. **No change during a sales event.** Commerce publishes the freeze calendar; infrastructure changes
   to checkout are not applied in prod inside a freeze, except to fix an incident, and then with the
   plan read by a second person.

## When you are paged

**Checkout fails to quote.** The API reads pricing's prices and promotions tables and pricing's
rule-set parameter. An access error on one of them: plan checkout (`bin/planectl plan
<env>/checkout`). If the plan changes the `pricing` policy, pricing's outputs changed after checkout
was last applied: apply checkout (a change to pricing's stack makes checkout affected, so the normal
deploy does it). If the plan is empty, the grant is what the code says; the problem is in pricing's
data or in the application.

**Receipts fail to render or download.** Check, in this order, the renderer's errors (access denied
on `PutObject` or `GetObject`, or on decrypting an object), the bucket's encryption configuration,
and the renderer's policy as applied:

```sh
bin/planectl tf <env>/checkout -- state show 'module.receipt_renderer.aws_iam_role_policy.this["receipts"]'
bin/planectl tf <env>/checkout -- state show module.receipts.aws_s3_bucket_server_side_encryption_configuration.this
```

A renderer that can write new receipts but cannot read old ones means the old objects are encrypted
with something the role may not use. That is never fixed by re-uploading receipts; it is fixed by
granting the role what the objects need, in code.

**Orders stuck in `placed`.** Payments' confirmation did not arrive. Checkout's infrastructure has no
part in that path beyond the API's `orders` grant; page payments on-call.

**Order events not received by a consumer.** Checkout only publishes. Check the consumer's
subscription in the consumer's stack.

**A plan of checkout shows changes nobody made.** Do not apply. If the change is in the `pricing`
policy, see above; anything else, find the change that caused it first.

## Changes and who approves them

| Change | Approved by | Note |
|---|---|---|
| New table, topic or role | team-commerce | plan both environments in the review |
| Receipts retention shorter, or versioning off | team-commerce and finance | rule 2 |
| Receipts retention longer | team-commerce | |
| Any grant on the receipts bucket | team-commerce and security | rule 3 |
| New read of pricing's outputs | team-commerce; team-pricing if pricing must export it first | rule 4 |
| Orders or receipts replaced | not done | rule 6 |

## Reading the stack

```sh
bin/planectl list | grep checkout                    # dev/checkout and prod/checkout, after pricing
bin/planectl plan prod/checkout                      # first line: the state object it uses
bin/planectl tf prod/checkout -- state list          # everything the stack manages
bin/planectl tf prod/checkout -- output receipts_bucket
```

## Retention, in detail

`receipts_expire_days` is the lifecycle expiry of the receipts bucket (bucket module, `expire_days`).
In a versioned bucket an expiry makes the current version non-current; the bucket module does not
expire non-current versions, so in prod every version of a receipt is kept until someone decides
otherwise in code. That is intended: a receipt the customer saw is never removed by a lifecycle rule
before its retention, and only by a reviewed change after it. The module also aborts incomplete
multipart uploads after 7 days, which the renderer never leaves behind except when it crashes
mid-upload.

## Before you apply checkout in prod

- Not inside a sales freeze (rule 8), unless you are fixing an incident.
- The same change was applied to dev, and dev's order tests (cart, place, pay, receipt download)
  passed after it.
- The plan was read by a second person when it touches the `orders` table, the receipts bucket or a
  grant on either. Finance reads plans that touch receipts' retention or versioning.
- The plan does not change the `pricing` policy unless your change is about it; if it does, find
  pricing's change and make sure it is applied in the same environment first.

## Escalation

| Situation | Who next |
|---|---|
| Orders failing | team-commerce lead, then the incident commander (tier 1) |
| Payments not confirming | payments on-call |
| Wrong prices on orders | team-pricing, with the order's revision 1 (it records what was quoted) |
| Receipts unreadable | team-commerce; security if the cause is a grant or the bucket's encryption |
| Checkout granted another environment's pricing | team-platform, as a state layout incident |

## Dev

Dev checkout quotes from dev pricing and places orders against payments' dev environment. Receipts
in dev expire after 30 days and are not versioned. Test orders are cleared by the test suite; dev's
tables hold no customer's data.

## What this service does not have

- No queue: checkout publishes order events and consumes none in this stack. Payment confirmations
  reach the API from payments' application, not through a queue of checkout's.
- No staging stack (`catalog/services.yaml`).
- No index on orders: lookups by account go through the account's order list, which the API keeps on
  the cart and order items it writes.
