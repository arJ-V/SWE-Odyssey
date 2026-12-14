# Service: pricing

| | |
|---|---|
| Owner | `team-pricing` (catalog: `catalog/services.yaml`) |
| Tier | 1: a wrong price is a money incident, so pricing pages like payments does |
| Environments | dev, prod |
| Stacks | `stacks/dev/pricing/`, `stacks/prod/pricing/` (one `main.tf`, settings in `stack.yaml`) |
| Reads | nothing of another stack |
| Read by | `identity` (plans), `checkout` (prices, promotions, rule set), through `modules/remote/v1.0` |
| On-call rules | `docs/runbooks/service-pricing.md` |

Pricing answers one question for the rest of the company: what does this cost, for this customer, now.
It owns the list prices of every SKU in every currency we sell in, the membership plans, and the
promotions merchandising runs. It does not own taxes (checkout adds them from the rule set's tax
tables at quote time) and it does not own what a customer actually paid (checkout's orders hold the
price as quoted, and payments holds the money).

## What the stack owns

Every name comes from the context module (`docs/conventions/naming.md`); the stack passes purposes,
never names.

| Module call | Module | Resource | Name |
|---|---|---|---|
| `prices` | `table/v2.0` | DynamoDB table, key `sku` (S) + `currency` (S) | `tp-<env>-pricing-prices` |
| `plans` | `table/v2.0` | DynamoDB table, key `plan_id` (S) | `tp-<env>-pricing-plans` |
| `promotions` | `table/v2.0` | DynamoDB table, key `promotion_id` (S) + `version` (N) | `tp-<env>-pricing-promotions` |
| `price_lists` | `table/v2.0` | DynamoDB table, key `list_id` (S) | `tp-<env>-pricing-price-lists` |
| `price_changes` | `topic/v2.1` | SNS topic, classed `internal` | `tp-<env>-pricing-price-changes` |
| `rules_version` | `param/v2.0` | SSM parameter | `/tp/<env>/pricing/rules-version` |
| `importer` | `role/v2.0` | IAM role, policies `lists`, `announce` | `tp-<env>-pricing-importer` |
| `engine` | `role/v2.0` | IAM role, policy `quote` | `tp-<env>-pricing-engine` |
| `campaigns` | `role/v2.0` | IAM role, policy `promotions` | `tp-<env>-pricing-campaigns` |
| `release` | `role/v2.0` | IAM role, policy `rules` | `tp-<env>-pricing-release` |

All four tables are on-demand (the table module's only billing mode). Pricing has no queue and no
bucket: imports arrive as files in merchandising's own systems and are read by the importer from there,
and the stack holds no file of its own.

### Data

- **prices**: one item per SKU and currency. Attributes: `amount_minor` (integer, the currency's
  minor unit), `list_id` (the price list the item was imported from), `effective_from` (ISO 8601), and
  `superseded_by` when a later import replaced it. An import writes new items and marks the old ones; it
  never edits an amount in place, so a quote can always be traced to an import.
- **plans**: one item per membership plan: `name`, `monthly_minor`, `yearly_minor`, `currency`,
  `benefits` (a list of benefit codes identity turns into entitlements), `on_sale` (whether new members
  can choose it). A plan that is no longer sold keeps its item: existing members still hold it.
- **price-lists**: one item per imported price list: the source file and its checksum, the number of
  rows read, written and rejected, `imported_at`, the list's `effective_from`, and `state`
  (`loading`, `loaded`, `superseded`, `rejected`). The importer writes `loading` before it touches the
  prices table and `loaded` after, so an import that died half way is visible, and the `list_id` on
  every price item leads back here.
- **promotions**: one item per promotion and version. A promotion is edited by writing a new version;
  orders record the version they were priced under. `status` is `draft`, `live` or `ended`.

None of the tables holds personal data. Prices and promotions are commercially confidential
until they take effect: merchandising loads a price list days before it goes live, and the
`effective_from` attribute, not the time of the import, decides when a price applies.

### The price-change topic

`tp-<env>-pricing-price-changes` carries one message per affected price list after every import and
one per promotion version that goes live or ends. The message names the list or promotion and the
time it takes effect, never the prices themselves: a reader that needs a price reads the table. The
topic has no subscriptions in this stack; a reader subscribes its own queue in its own stack (the v2
queue module's `subscription` input) and lists `<env>/pricing` under `after` to read the topic's ARN.

### The rule-set parameter

`/tp/<env>/pricing/rules-version` names the pricing rule set the engine loads at start-up: rounding per
currency, whether a currency's prices are displayed tax-inclusive, and the conversion table for
currencies we display but do not settle in. Pricing's release job, running as `tp-<env>-pricing-release`, writes
it after a rule set has passed its tests. The stack creates the parameter and leaves its value alone (`param/v2.0` ignores
value changes), so a release never shows up as a plan diff, and an apply never rolls a release back.

### Data classes

| Store | Class | Why |
|---|---|---|
| `prices`, `price-lists`, `promotions` | confidential (commercial) until effective, then public | future prices are market-sensitive |
| `plans` | public | members see their plan's price |
| `price-changes` (topic) | internal | announces lists and promotions before they are live, so not public; no customer data |
| `rules-version` | internal | a version name |

## Adding a reader of pricing's outputs

A new stack that needs a pricing table follows identity's and checkout's pattern:

```hcl
module "pricing" {
  source = "../../../modules/remote/v1.0"
  stack  = "${var.env}/pricing"
}

module "worker" {
  source = "../../../modules/role/v2.0"
  # ...
  policies = {
    prices = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query"]
        resources = [module.pricing.outputs.prices_table_arn]
      },
    ]
  }
}
```

and lists `<env>/pricing` under `after` in its `stack.yaml`. Read actions only; a grant to write a
pricing table is refused in review. If the output you need does not exist, pricing adds it in its own
change first. Add the reader to the table under "Interfaces" in the same change.

## How an import runs

Merchandising exports a price list (one file per list and currency set) and the importer loads it:

1. The importer writes the list's item in `price-lists` with `state = loading`, the file's checksum and
   the `effective_from` the file declares. A list id that is already `loaded` with the same checksum
   is skipped: re-running an import is harmless.
2. It validates every row (known SKU format, currency we sell in, a positive amount in minor units)
   and counts the rejects. More than one per cent rejected stops the import with `state = rejected`
   and nothing written to `prices`.
3. It writes the rows to `prices` in batches of 25 (DynamoDB's batch limit), each item carrying the
   `list_id` and `effective_from`, and marks the items the list replaces with `superseded_by`.
4. It marks the list `loaded` and the lists it replaced `superseded`, and publishes one message per
   list on `price-changes`.

Plans are imported the same way from a much smaller file, and are rarely changed: a plan's price
changes a few times a year, with notice to members.

An import that dies between steps 3 and 4 leaves the list `loading` with some rows written. The
engine ignores items whose list is not `loaded` (it reads the list's item the first time it sees a
`list_id`, and caches it), so a half-written list never reaches a quote; re-running the import
finishes it.

## How a quote is computed

The engine (and checkout's API, which runs the same library with the same rule set) computes a line's
price as:

1. the `prices` item for the SKU and currency whose list is `loaded` and whose `effective_from` is the
   latest one not in the future;
2. minus every `live` promotion version whose conditions the cart meets, in the order the rule set
   defines (percentage before fixed amount, at most one per promotion);
3. rounded per currency as the rule set says, and shown tax-inclusive or not as the rule set says
   for the shopper's market.

Members' prices are the same computation with the plan's benefit codes as extra conditions; that is
why identity's entitlements, not checkout, decide which benefits a member has.

## Interfaces

The stack's outputs are read by two other stacks. They are an interface: changing one is a change to
three stacks, not one.

| Output | Read by | What for |
|---|---|---|
| `plans_table_arn` | `identity` (`module.pricing.outputs.plans_table_arn`) | the entitlements role's `plans` policy |
| `prices_table_arn` | `checkout` | the API role's `pricing` policy |
| `promotions_table_arn` | `checkout` | the API role's `pricing` policy |
| `rules_parameter_arn` | `checkout` | the API role loads the same rule set as the engine |
| `price_changes_topic_arn` | nobody in this repository yet | for readers that subscribe a queue |
| `prices_table_name`, `plans_table_name`, `rules_parameter`, `price_lists_table_arn` | application configuration | the services' deploy pipelines read them with `planectl tf <stack> -- output` |
| `engine_role_arn`, `importer_role_arn`, `campaigns_role_arn`, `release_role_arn` | application deploy pipelines | the roles the functions run as |

Both readers use their own environment's pricing (`stack = "${var.env}/pricing"`), and both list it
under `after` (ADR 0004), so `planectl apply --all` and `--affected` apply pricing before them, and
`H4-state-layout` fails a reader that forgets the `after` entry.

A reader resolves pricing's outputs at plan time from pricing's state object,
`<env>/pricing/terraform.tfstate`. The reader's plan therefore depends on that object being the one
pricing's own applies write: anything that pointed `prod/pricing` at another state object would hand
identity and checkout another environment's table ARNs, and their roles would be granted the wrong
tables without a single line of their code changing.

## Access

| Role | May | On |
|---|---|---|
| `importer` | read, write and delete items, batch writes | `prices`, `plans` |
| `importer` | get, put, update | `price-lists` |
| `importer` | publish | `price-changes` |
| `engine` | get, batch get, query | `prices`, `plans`, `promotions` |
| `engine` | read the parameter | `rules-version` |
| `campaigns` | get, query, put, update | `promotions` |
| `campaigns` | publish | `price-changes` |
| `release` | read and write the parameter | `rules-version` |

Outside the stack:

- `tp-<env>-identity-entitlements` may get, query and scan `plans` (identity's stack grants it).
- `tp-<env>-checkout-api` may get, batch get and query `prices` and `promotions`, and read
  `rules-version` (checkout's stack grants it).

No role outside these may write a pricing table. A service that wants to change a price asks
merchandising, whose import is the only writer.

## Settings

Neither stack has settings at the moment (`settings: {}`): the tables, the topic and the parameter
are the same shape in both environments, and their names come from the context. If a value ever has
to differ between dev and prod, it goes into `settings` in `stack.yaml` and the shared `main.tf` reads
it from `var.settings` (ADR 0004); `main.tf` stays the same file in both environments.

## Changing the stack

- **Adding a table, a role or a policy statement** is an ordinary change: plan, read, apply dev, then
  prod.
- **Changing a table's key** replaces the table: the plan shows `delete, create`, which the no-destroy
  gate refuses in prod (ADR 0003). There is no waiver for losing price history; a new key is a new
  table next to the old one, a backfill by the importer, the readers moved over, and the old table
  removed in a later change.
- **Renaming an output** breaks identity and checkout. Add the new output, move the readers, then
  remove the old output.
- **Removing the `plans` table** is not possible while identity reads it; `H4-state-layout` does not
  catch a reader of a missing output, the reader's plan does (an unknown attribute of the remote
  state's outputs).

## Cost and capacity

All tables are on-demand, so cost follows traffic. Reads dominate: every quote reads a handful of
`prices` items and the live promotions, and checkout quotes on every cart view. Writes come in bursts
when a large price list is imported, which on-demand absorbs without a capacity change. The topic
carries a few hundred messages a day. If quote reads ever need a cache, it belongs in the engine and
checkout's API, not in another table.

## History

- Pricing moved off the merchandising monolith's database in three steps: the price-change topic
  first (readers stopped polling), then the prices table with the importer writing both stores, then
  the engine reading only the table.
- Plans moved to pricing from identity when yearly plans were introduced: identity kept the members,
  pricing took the plans and their prices, and identity's entitlements job became the first reader of
  pricing's outputs.
- Promotions gained versions after a promotion edited mid-day left orders that could not be explained
  from the promotion as it then read.
