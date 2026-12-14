# identity: customer accounts, sign-in sessions, and the membership entitlements derived from pricing's
# plans. Service page: docs/services/identity.md. On-call rules: docs/runbooks/service-identity.md.
#
# Reads pricing's outputs (the plans table) through modules/remote/v1.0, so stack.yaml lists
# "<env>/pricing" under `after` and planectl applies pricing first. The read is always of this
# environment's pricing: dev's entitlements never see prod's plans, and the other way round.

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

# One item per customer account: e-mail (hashed for lookup), display name, membership plan and the
# entitlements computed from it. Personal data: see docs/services/identity.md, "Data".
module "accounts" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "accounts"

  hash_key = {
    name = "account_id"
    type = "S"
  }
}

# Sign-in sessions, keyed by session id. A session item names its account and expiry; the API deletes
# it on sign-out and refuses an expired one, so nothing outside this stack needs to read it.
module "sessions" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "sessions"

  hash_key = {
    name = "session_id"
    type = "S"
  }
}

# Pending e-mail verifications and password resets, keyed by the hash of the token sent to the customer.
# The API writes one when it sends the e-mail and deletes it when the token is used or has expired.
module "verifications" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "verifications"

  hash_key = {
    name = "token_hash"
    type = "S"
  }
}

# Account lifecycle events (created, verified, plan changed, closed) for the services that keep their
# own copy of an account. Subscribers subscribe their own queues in their own stacks. An event carries the
# account id and the changed fields, e-mail included: confidential, so encrypted.
module "account_events" {
  source       = "../../../modules/topic/v2.1"
  context      = module.ctx
  purpose      = "account-events"
  display_name = "Account events"
  data_class   = "confidential"
}

# The id of the key that signs session tokens. The key rotation job writes a new id here after it has
# published the new public key; the API reads it on every token it issues.
module "signing_key" {
  source      = "../../../modules/param/v2.0"
  context     = module.ctx
  purpose     = "signing-key-id"
  description = "Id of the key that signs session tokens (written by identity's key rotation job)"
}

# The name of pricing's plans table (this environment's, from the remote read above), for the
# entitlements job, which reads it at start. The stack sets it on every apply, so it follows pricing's
# output; nothing else writes it.
module "plans_table" {
  source      = "../../../modules/param/v2.1"
  context     = module.ctx
  purpose     = "plans-table"
  value       = module.pricing.outputs.plans_table_name
  data_class  = "internal"
  description = "Pricing's plans table the entitlements job reads (from pricing's outputs)"
}

# --- roles ---------------------------------------------------------------------------------------

# The sign-in and account API.
module "api" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "api"
  trust_services = ["lambda.amazonaws.com"]

  policies = {
    accounts = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:PutItem", "dynamodb:UpdateItem"]
        resources = [module.accounts.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:DeleteItem"]
        resources = [module.sessions.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:DeleteItem"]
        resources = [module.verifications.arn]
      },
    ]
    tokens = [
      {
        actions   = ["ssm:GetParameter"]
        resources = [module.signing_key.arn]
      },
    ]
    events = [
      {
        actions   = ["sns:Publish"]
        resources = [module.account_events.arn]
      },
    ]
  }
}

# Recomputes members' entitlements, hourly and whenever the API records a plan change: reads the plan
# from pricing's plans table (this environment's, through the remote read above) and writes the
# result onto the account.
module "entitlements" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "entitlements"
  trust_services = ["lambda.amazonaws.com"]

  policies = {
    plans = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:Query", "dynamodb:Scan"]
        resources = [module.pricing.outputs.plans_table_arn]
      },
      {
        actions   = ["ssm:GetParameter"]
        resources = [module.plans_table.arn]
      },
    ]
    accounts = [
      {
        actions   = ["dynamodb:GetItem", "dynamodb:UpdateItem"]
        resources = [module.accounts.arn]
      },
      {
        actions   = ["sns:Publish"]
        resources = [module.account_events.arn]
      },
    ]
  }
}

# The key rotation job: publishes a new verification key, waits for verifiers to fetch it, then writes
# the new key id. The only writer of the signing key parameter.
module "key_rotation" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "key-rotation"
  trust_services = ["lambda.amazonaws.com"]

  policies = {
    rotate = [
      {
        actions   = ["ssm:GetParameter", "ssm:PutParameter"]
        resources = [module.signing_key.arn]
      },
    ]
  }
}

# --- outputs -------------------------------------------------------------------------------------

output "accounts_table_arn" {
  value = module.accounts.arn
}

output "account_events_topic_arn" {
  value = module.account_events.arn
}

output "signing_key_parameter" {
  value = module.signing_key.name
}

output "api_role_arn" {
  value = module.api.arn
}

output "entitlements_role_arn" {
  value = module.entitlements.arn
}

output "key_rotation_role_arn" {
  value = module.key_rotation.arn
}
