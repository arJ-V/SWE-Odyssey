# checkout: carts, orders, and the receipts customers download once an order is paid.
# Service page: docs/services/checkout.md. On-call rules: docs/runbooks/service-checkout.md.
#
# Reads pricing's outputs (the prices and promotions tables and the rule-set parameter) through
# modules/remote/v1.0, so stack.yaml lists "<env>/pricing" under `after`. Checkout quotes from
# pricing's tables directly; it never keeps a copy of a price except on an order, as quoted.

module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

module "pricing" {
  source = "../../../modules/remote/v1.0"
  stack  = "${var.env}/pricing"
}

# --- data ----------------------------------------------------------------------------------------

# Open carts, one item per cart: lines (SKU, quantity), the currency and the account, if signed in.
module "carts" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "carts"

  hash_key = {
    name = "cart_id"
    type = "S"
  }
}

# Orders, one item per order and revision: the priced lines as quoted at the time, the promotion
# versions applied, the payment reference and the state (placed, paid, refunded, cancelled).
module "orders" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "orders"

  hash_key = {
    name = "order_id"
    type = "S"
  }

  range_key = {
    name = "revision"
    type = "N"
  }
}

# Idempotency keys of order submissions: the client sends one key per checkout attempt, and the API
# records the key with the order it created, so a retried submission returns the same order instead of
# charging twice. Items are deleted by the API's sweep after 48 hours.
module "idempotency" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "idempotency"

  hash_key = {
    name = "idempotency_key"
    type = "S"
  }
}

# Receipts (PDF and JSON), one object per paid order and revision under receipts/<yyyy>/<mm>/. Kept
# for the retention in settings (finance's rule for documents a customer was given); versioned in
# environments where settings ask for it, so a re-rendered receipt keeps the one the customer saw.
module "receipts" {
  source      = "../../../modules/bucket/v2.0"
  context     = module.ctx
  purpose     = "receipts"
  versioning  = var.settings.receipts_versioning
  expire_days = var.settings.receipts_expire_days
}

# Order lifecycle events (placed, paid, refunded, cancelled). Subscribers subscribe their own queues. An
# event names the order, the account and the amounts: confidential, so encrypted.
module "order_events" {
  source       = "../../../modules/topic/v2.1"
  context      = module.ctx
  purpose      = "order-events"
  display_name = "Order events"
  data_class   = "confidential"
}

# --- roles ---------------------------------------------------------------------------------------

# The cart and order API. Quotes from pricing's tables (this environment's, through the remote read)
# and loads pricing's rule-set version, so its totals match the engine's.
module "api" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "api"
  trust_services = ["lambda.amazonaws.com"]

  policies = {
    orders = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem"]
        resources = [module.carts.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:PutItem"]
        resources = [module.orders.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:DeleteItem"]
        resources = [module.idempotency.arn]
      },
      {
        actions   = ["sns:Publish"]
        resources = [module.order_events.arn]
      },
    ]
    pricing = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:BatchGetItem", "dynamodb:Query"]
        resources = [module.pricing.outputs.prices_table_arn, module.pricing.outputs.promotions_table_arn]
      },
      {
        actions   = ["ssm:GetParameter"]
        resources = [module.pricing.outputs.rules_parameter_arn]
      },
    ]
  }
}

# Renders a receipt when an order is paid and serves it back when the customer downloads it again.
# The only role that reads or writes the receipts bucket.
module "receipt_renderer" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "receipt-renderer"
  trust_services = ["lambda.amazonaws.com"]

  policies = {
    receipts = [
      {
        actions   = ["s3:GetObject", "s3:PutObject"]
        resources = ["${module.receipts.arn}/*"]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query"]
        resources = [module.orders.arn]
      },
    ]
  }
}

# Customer support's order lookup: reads orders and carts to answer "where is my order" and "what was I
# charged". Reads only, and not receipts: support sends a customer their receipt through the API.
module "support" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "support"
  trust_services = ["lambda.amazonaws.com"]

  policies = {
    lookup = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query"]
        resources = [module.orders.arn, module.carts.arn]
      },
    ]
  }
}

# --- outputs -------------------------------------------------------------------------------------

output "carts_table_arn" {
  value = module.carts.arn
}

output "orders_table_arn" {
  value = module.orders.arn
}

output "receipts_bucket" {
  value = module.receipts.name
}

output "receipts_bucket_arn" {
  value = module.receipts.arn
}

output "order_events_topic_arn" {
  value = module.order_events.arn
}

output "api_role_arn" {
  value = module.api.arn
}

output "receipt_renderer_role_arn" {
  value = module.receipt_renderer.arn
}

output "support_role_arn" {
  value = module.support.arn
}
