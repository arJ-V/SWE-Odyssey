# pricing: list prices, membership plans and promotions, and the feed that announces price changes.
# Service page: docs/services/pricing.md. On-call rules: docs/runbooks/service-pricing.md.
#
# This stack's outputs are an interface. Two stacks read them through modules/remote/v1.0 and list
# "<env>/pricing" under `after` in their stack.yaml:
#
#   identity   plans_table_arn                                  (the entitlements role reads plans)
#   checkout   prices_table_arn, promotions_table_arn,          (the checkout API quotes from them)
#              rules_parameter_arn
#
# Renaming or removing an output breaks their plans the next time they run. Add the new output first,
# move every reader to it, and remove the old one in a later change (docs/runbooks/service-pricing.md).

module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

# --- data ----------------------------------------------------------------------------------------

# One item per SKU and currency: the list price in minor units, the price list it was imported from and
# the time it takes effect. Written only by the importer; read by the engine and by checkout's API.
module "prices" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "prices"

  hash_key = {
    name = "sku"
    type = "S"
  }

  range_key = {
    name = "currency"
    type = "S"
  }
}

# Membership plans (one item per plan): monthly and yearly price, the benefits a member gets, and whether
# the plan is still sold. identity's entitlements job reads it to decide what a member is entitled to.
module "plans" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "plans"

  hash_key = {
    name = "plan_id"
    type = "S"
  }
}

# Promotions, keyed by promotion and the version of its rules: merchandising edits a promotion by writing
# a new version, so an order placed under an older version can still be explained.
module "promotions" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "promotions"

  hash_key = {
    name = "promotion_id"
    type = "S"
  }

  range_key = {
    name = "version"
    type = "N"
  }
}

# One item per imported price list: source file, checksum, row counts, the time it was imported and
# the `effective_from` it carries, and its state (loading, loaded, superseded, rejected). The importer
# writes it before and after every load, so a half-finished import is visible as `loading`.
module "price_lists" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "price-lists"

  hash_key = {
    name = "list_id"
    type = "S"
  }
}

# --- announcements and configuration -------------------------------------------------------------

# Published after every import and every promotion change, one message per affected price list. Readers
# subscribe their own queues in their own stacks; nothing subscribes here. Price lists and promotions
# are announced before they are live on the site: internal, not public.
module "price_changes" {
  source       = "../../../modules/topic/v2.1"
  context      = module.ctx
  purpose      = "price-changes"
  display_name = "Price changes"
  data_class   = "internal"
}

# The version of the pricing rule set (rounding, tax-inclusive display, currency conversion) the engine
# loads at start-up. Written by pricing's release job; the stack only creates the parameter.
module "rules_version" {
  source      = "../../../modules/param/v2.0"
  context     = module.ctx
  purpose     = "rules-version"
  description = "Pricing rule set the engine loads at start-up (written by pricing's release job)"
}

# --- roles ---------------------------------------------------------------------------------------

# Loads price lists and plans from the merchandising export and announces what changed.
module "importer" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "importer"
  trust_services = ["lambda.amazonaws.com"]

  policies = {
    lists = [
      {
        actions = [
          "dynamodb:GetItem",
          "dynamodb:Query",
          "dynamodb:PutItem",
          "dynamodb:UpdateItem",
          "dynamodb:DeleteItem",
          "dynamodb:BatchWriteItem",
        ]
        resources = [module.prices.arn, module.plans.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem"]
        resources = [module.price_lists.arn]
      },
    ]
    announce = [
      {
        actions   = ["sns:Publish"]
        resources = [module.price_changes.arn]
      },
    ]
  }
}

# Quotes prices: list price, the promotions that apply, and the rule set. Reads only.
module "engine" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "engine"
  trust_services = ["lambda.amazonaws.com"]

  policies = {
    quote = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:BatchGetItem", "dynamodb:Query"]
        resources = [module.prices.arn, module.plans.arn, module.promotions.arn]
      },
      {
        actions   = ["ssm:GetParameter"]
        resources = [module.rules_version.arn]
      },
    ]
  }
}

# Merchandising's promotion editor: writes new promotion versions and announces them.
module "campaigns" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "campaigns"
  trust_services = ["lambda.amazonaws.com"]

  policies = {
    promotions = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:PutItem", "dynamodb:UpdateItem"]
        resources = [module.promotions.arn]
      },
      {
        actions   = ["sns:Publish"]
        resources = [module.price_changes.arn]
      },
    ]
  }
}

# Pricing's release job: writes the rule-set version once a rule set has passed its tests. The only
# writer of the parameter; the stack itself never changes its value.
module "release" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "release"
  trust_services = ["codebuild.amazonaws.com"]

  policies = {
    rules = [
      {
        actions   = ["ssm:GetParameter", "ssm:PutParameter"]
        resources = [module.rules_version.arn]
      },
    ]
  }
}

# --- outputs (read by identity and checkout: see the header) -------------------------------------

output "prices_table_name" {
  value = module.prices.name
}

output "prices_table_arn" {
  value = module.prices.arn
}

output "plans_table_name" {
  value = module.plans.name
}

output "plans_table_arn" {
  value = module.plans.arn
}

output "price_lists_table_arn" {
  value = module.price_lists.arn
}

output "promotions_table_arn" {
  value = module.promotions.arn
}

output "price_changes_topic_arn" {
  value = module.price_changes.arn
}

output "rules_parameter" {
  value = module.rules_version.name
}

output "rules_parameter_arn" {
  value = module.rules_version.arn
}

output "engine_role_arn" {
  value = module.engine.arn
}

output "importer_role_arn" {
  value = module.importer.arn
}

output "campaigns_role_arn" {
  value = module.campaigns.arn
}

output "release_role_arn" {
  value = module.release.arn
}
