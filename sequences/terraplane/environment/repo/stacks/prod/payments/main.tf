module "ctx" {
  source  = "../../../modules/context/v1.0"
  env     = var.env
  service = var.service
}

module "events" {
  source             = "../../../modules/queue/v2.1"
  context            = module.ctx
  purpose            = "events"
  visibility_timeout = var.settings.events_visibility_timeout
  retention_seconds  = var.settings.events_retention_seconds

  dlq = {
    max_receive_count = var.settings.events_max_receive_count
  }
}

module "ledger" {
  source  = "../../../modules/table/v2.0"
  context = module.ctx
  purpose = "ledger"

  hash_key = {
    name = "account_id"
    type = "S"
  }

  range_key = {
    name = "entry_id"
    type = "S"
  }
}

module "statements" {
  source      = "../../../modules/bucket/v2.0"
  context     = module.ctx
  purpose     = "statements"
  versioning  = true
  expire_days = var.settings.statements_expire_days
}

module "worker" {
  source         = "../../../modules/role/v2.0"
  context        = module.ctx
  purpose        = "worker"
  trust_services = ["lambda.amazonaws.com"]

  policies = {
    main = [
      {
        actions   = ["sqs:ReceiveMessage", "sqs:DeleteMessage", "sqs:GetQueueAttributes"]
        resources = [module.events.arn]
      },
      {
        actions   = ["dynamodb:GetItem", "dynamodb:PutItem", "dynamodb:UpdateItem", "dynamodb:Query"]
        resources = [module.ledger.arn]
      },
      {
        actions   = ["s3:GetObject", "s3:PutObject"]
        resources = ["${module.statements.arn}/*"]
      },
    ]
  }
}

output "events_queue_url" {
  value = module.events.url
}

output "ledger_table_arn" {
  value = module.ledger.arn
}

output "statements_bucket" {
  value = module.statements.name
}

output "worker_role_arn" {
  value = module.worker.arn
}
